"""
audit_logs: append-only record of who changed what in a business, and when.

Not a BaseModel: no updated_at and no is_deleted, rows are never changed.
No foreign keys on business_id / actor_user_id on purpose: deleting a business
or a user must not be blocked by (or cascade into) its trail.

The database refuses UPDATE and TRUNCATE always, and DELETE unless the
transaction has set app.audit_purge = 'on' (only the retention task and the demo
seed reset do). The trigger is created both by the migration and, for
create_all (tests), by the after_create DDL below.
"""
import uuid
from datetime import datetime

from sqlalchemy import DDL, BigInteger, CheckConstraint, DateTime, Identity, Index, String, event, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.models.base import Base

SOURCES = ("api", "ai_agent", "system", "celery", "public")
ACTIONS = (
    "create", "update", "delete", "restore",
    "approve", "reject",
    "login_success", "login_failure", "access_denied",
    "purge",
)
SECURITY_ACTIONS = ("login_success", "login_failure", "access_denied")
LOGIN_ACTIONS = ("login_success", "login_failure")


def _in(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    business_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    changes: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    meta: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_prefix: Mapped[str | None] = mapped_column(String(45), nullable=True)
    client: Mapped[str | None] = mapped_column(String(60), nullable=True)
    subject_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        CheckConstraint(_in("source", SOURCES), name="ck_audit_logs_source"),
        CheckConstraint(_in("action", ACTIONS), name="ck_audit_logs_action"),
        Index("ix_audit_logs_business_time", "business_id", "occurred_at"),
        Index("ix_audit_logs_business_entity", "business_id", "entity_type", "entity_id"),
        Index("ix_audit_logs_business_actor_time", "business_id", "actor_user_id", "occurred_at"),
        Index("ix_audit_logs_actor_time", "actor_user_id", "occurred_at"),
    )


# No '%' in these statements: DDL() and psycopg2 would both treat it as a placeholder.
GUARD_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION audit_logs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND coalesce(current_setting('app.audit_purge', true), '') = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION USING
        ERRCODE = 'insufficient_privilege',
        MESSAGE = 'audit_logs is append-only: ' || TG_OP || ' refused';
END
$$
"""
ROW_TRIGGER_SQL = (
    "CREATE TRIGGER audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION audit_logs_guard()"
)
TRUNCATE_TRIGGER_SQL = (
    "CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs "
    "FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_guard()"
)

for _sql in (GUARD_FUNCTION_SQL, ROW_TRIGGER_SQL, TRUNCATE_TRIGGER_SQL):
    event.listen(AuditLog.__table__, "after_create", DDL(_sql).execute_if(dialect="postgresql"))
