"""Read side of the audit log (there is no write, update or delete API)."""
from datetime import date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import tz
from app.modules.audit.models import LOGIN_ACTIONS, AuditLog
from app.modules.membership.models import Membership
from app.modules.user.models import User


def _local_day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tz())


def business_scope(business_id: UUID):
    """
    Rows of this business, plus sign-in events (they have no business) of its
    current members. Failed sign-ins for unknown e-mails belong to no business
    and are not shown here.
    """
    members = select(Membership.user_id).where(
        Membership.business_id == business_id, Membership.is_deleted.is_(False),
    )
    return or_(
        AuditLog.business_id == business_id,
        and_(
            AuditLog.business_id.is_(None),
            AuditLog.action.in_(LOGIN_ACTIONS),
            AuditLog.actor_user_id.in_(members),
        ),
    )


def list_audit_logs(
    db: Session,
    business_id: UUID,
    *,
    page: int,
    size: int,
    date_from: date | None = None,
    date_to: date | None = None,
    actor_user_id: UUID | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: UUID | None = None,
) -> tuple[list[dict], int]:
    conditions = [business_scope(business_id)]
    if date_from:
        conditions.append(AuditLog.occurred_at >= _local_day_start(date_from))
    if date_to:  # inclusive, in the business' day (APP_TIMEZONE)
        conditions.append(AuditLog.occurred_at < _local_day_start(date_to + timedelta(days=1)))
    if actor_user_id:
        conditions.append(AuditLog.actor_user_id == actor_user_id)
    if action:
        conditions.append(AuditLog.action == action)
    if entity_type:
        conditions.append(AuditLog.entity_type == entity_type)
    if entity_id:
        conditions.append(AuditLog.entity_id == entity_id)

    total = db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0
    name = func.nullif(func.trim(func.concat(User.first_name, " ", User.last_name)), "")
    rows = db.execute(
        select(AuditLog, name.label("actor_name"))
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(*conditions)
        .order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    items = []
    for log, actor_name in rows:
        item = {c.key: getattr(log, c.key) for c in AuditLog.__table__.columns if c.key != "subject_hash"}
        item["actor_name"] = actor_name
        items.append(item)
    return items, total
