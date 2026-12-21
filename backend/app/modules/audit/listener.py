"""
Automatic audit rows from ORM flushes.

One after_flush listener on every Session: for each new, changed or deleted
object of an audited table it builds a row (diff with old -> new values,
masked per policy) and inserts all rows with a Core INSERT on the session's own
connection. Same connection = same transaction: if the business transaction
is rolled back, its audit rows disappear with it; if the audit insert fails,
the flush fails and the business change is rolled back too (fail-closed).

Why after_flush: ids of new rows are assigned, and new/dirty/deleted plus the
attribute history still describe this flush.

Not seen here (documented limits): Core / text() statements (reminder
delivery, seed reset, eval cleanup), reads, side effects outside the database.
"""
import enum
import uuid
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import event, insert, inspect
from sqlalchemy.orm import Session

from app.modules.audit import context
from app.modules.audit.masking import mask_email, mask_phone
from app.modules.audit.models import AuditLog
from app.modules.audit.policy import ALWAYS_EXCLUDED, SECRET_NAME, AuditPolicy, policy_for

CHANGED = {"changed": True}
_MISSING = object()


def to_json(value):
    """Plain JSON value for a column value."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, enum.Enum):
        return to_json(value.value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_json(v) for v in value]
    if isinstance(value, (bytes, bytearray, memoryview)):
        return None
    return str(value)


def _skip(policy: AuditPolicy, key: str) -> bool:
    return key in ALWAYS_EXCLUDED or key in policy.exclude or bool(SECRET_NAME.search(key))


def _shown(policy: AuditPolicy, key: str, value):
    if key in policy.phone:
        return mask_phone(value)
    if key in policy.email:
        return mask_email(value)
    return to_json(value)


def field_change(policy: AuditPolicy, key: str, old=_MISSING, new=_MISSING) -> dict:
    """{"old": .., "new": ..} with masking; free text only says that it changed."""
    if key in policy.redact:
        return dict(CHANGED)
    change = {}
    if old is not _MISSING:
        change["old"] = _shown(policy, key, old)
    if new is not _MISSING:
        change["new"] = _shown(policy, key, new)
    return change


def _as_uuid(value):
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _values(state) -> dict:
    """Loaded column values only (never triggers a lazy load inside the flush)."""
    return {attr.key: state.dict[attr.key] for attr in state.mapper.column_attrs if attr.key in state.dict}


def build_row(obj, kind: str, ctx) -> dict | None:
    table = getattr(obj, "__tablename__", None)
    policy = policy_for(table) if table else None
    if policy is None:
        return None

    state = inspect(obj)
    values = _values(state)
    changes: dict = {}
    action = {"insert": "create", "delete": "delete"}.get(kind, "update")

    if kind == "insert":
        for key, value in values.items():
            if value is not None and not _skip(policy, key):
                changes[key] = field_change(policy, key, new=value)
        changes.pop("is_deleted", None)
    elif kind == "delete":
        for key, value in values.items():
            if value is not None and not _skip(policy, key) and key != "is_deleted":
                changes[key] = field_change(policy, key, old=value)
    else:
        changed_keys = []
        for attr in state.mapper.column_attrs:
            key = attr.key
            history = state.attrs[key].history
            if not history.has_changes():
                continue
            new = history.added[0] if history.added else None
            old = history.deleted[0] if history.deleted else _MISSING
            if old is not _MISSING and old == new:
                continue
            changed_keys.append(key)
            if key == "is_deleted":
                action = "delete" if new else "restore"
                continue
            for field_name, mapping in policy.status_actions.items():
                if key == field_name and to_json(new) in mapping:
                    action = mapping[to_json(new)]
            if not _skip(policy, key):
                changes[key] = field_change(policy, key, old=old, new=new)
        if not changed_keys or set(changed_keys) <= (policy.quiet | ALWAYS_EXCLUDED):
            return None
        if action == "update" and not changes:
            return None  # only excluded fields changed (e.g. a token)

    table_name = state.mapper.local_table.name
    business_id = obj.id if table_name == "businesses" else values.get("business_id")
    business_id = _as_uuid(business_id) or (ctx.business_id if ctx else None)

    source = (ctx.source if ctx else None) or "system"
    if kind == "insert" and policy.insert_source and source in ("api", "system"):
        source = policy.insert_source

    actor = ctx.actor_user_id if ctx else None
    role = ctx.actor_role if (ctx and actor is not None) else None
    if actor is None and policy.actor_field:
        actor = _as_uuid(values.get(policy.actor_field))

    meta = dict(ctx.meta) if (ctx and ctx.meta) else None
    return {
        "business_id": business_id,
        "actor_user_id": actor,
        "actor_role": role,
        "source": source,
        "action": action,
        "entity_type": policy.entity_type,
        "entity_id": _as_uuid(values.get("id") or getattr(obj, "id", None)),
        "changes": changes or None,
        "meta": meta,
        "request_id": ctx.request_id if ctx else None,
        "ip_prefix": ctx.ip_prefix if ctx else None,
        "client": ctx.client if ctx else None,
    }


@event.listens_for(Session, "after_flush")
def _record_flush(session: Session, flush_context) -> None:
    if context.is_disabled():
        return
    ctx = context.current()
    rows = []
    for kind, objects in (("insert", session.new), ("update", session.dirty), ("delete", session.deleted)):
        for obj in list(objects):
            if kind == "update" and obj in session.deleted:
                continue
            row = build_row(obj, kind, ctx)
            if row is not None:
                rows.append(row)
    if rows:
        session.connection().execute(insert(AuditLog.__table__), rows)
