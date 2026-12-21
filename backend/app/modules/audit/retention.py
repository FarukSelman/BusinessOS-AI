"""
Retention (KVKK art. 4: kept only as long as needed for its purpose).

- Data changes:        AUDIT_RETENTION_DAYS            (default 365)
- Security events
  (sign-in, 403):      AUDIT_SECURITY_RETENTION_DAYS   (default 180)

Both defaults are proposals; the final periods are to be confirmed with legal
counsel ("hukukçu görüşüyle netleşecek").

purge_expired() is run daily by Celery beat (audit.purge_expired). It deletes
in batches, each batch in its own transaction that sets app.audit_purge = 'on'
(the only way past the append-only trigger), and leaves one "purge" row with
the counts, so the deletion itself is on record.
"""
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.audit import context
from app.modules.audit.models import SECURITY_ACTIONS, AuditLog

BATCH_SIZE = 5000
T = AuditLog.__table__


def allow_purge(db: Session) -> None:
    """Lets the current transaction delete audit rows (the trigger checks this setting)."""
    db.execute(text("SELECT set_config('app.audit_purge', 'on', true)"))


def _delete_batches(db: Session, condition) -> int:
    total = 0
    while True:
        allow_purge(db)
        ids = select(T.c.id).where(condition).order_by(T.c.id).limit(BATCH_SIZE).scalar_subquery()
        deleted = db.execute(delete(T).where(T.c.id.in_(ids))).rowcount or 0
        db.commit()
        total += deleted
        if deleted < BATCH_SIZE:
            return total


def purge_expired(db: Session, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    general_cutoff = now - timedelta(days=settings.AUDIT_RETENTION_DAYS)
    security_cutoff = now - timedelta(days=settings.AUDIT_SECURITY_RETENTION_DAYS)

    general = _delete_batches(db, (T.c.occurred_at < general_cutoff) & T.c.action.not_in(SECURITY_ACTIONS))
    security = _delete_batches(db, (T.c.occurred_at < security_cutoff) & T.c.action.in_(SECURITY_ACTIONS))

    result = {
        "deleted_general": general,
        "deleted_security": security,
        "retention_days": settings.AUDIT_RETENTION_DAYS,
        "security_retention_days": settings.AUDIT_SECURITY_RETENTION_DAYS,
    }
    if general or security:
        ctx = context.current()
        db.execute(insert(T).values(
            source=(ctx.source if ctx else None) or "system",
            action="purge",
            entity_type="audit_log",
            meta=result,
        ))
        db.commit()
    return result
