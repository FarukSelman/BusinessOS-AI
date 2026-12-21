"""faz16: audit_logs (append-only audit log, KVKK)

Revision ID: a0b1c2d3e4f5
Revises: f2a3b4c5d6e8
Create Date: 2026-12-21

Who changed what in a business, and when. Rows are never updated: a trigger
refuses UPDATE and TRUNCATE always, and DELETE unless the transaction has set
app.audit_purge = 'on' (retention task, demo seed reset).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# Frozen copies (not imported from app code, so this migration never changes later).
SOURCES = ('api', 'ai_agent', 'system', 'celery', 'public')
ACTIONS = ('create', 'update', 'delete', 'restore', 'approve', 'reject', 'login_success', 'login_failure', 'access_denied', 'purge')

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
    'CREATE TRIGGER audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs FOR '
    'EACH ROW EXECUTE FUNCTION audit_logs_guard()'
)
TRUNCATE_TRIGGER_SQL = (
    'CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs FOR '
    'EACH STATEMENT EXECUTE FUNCTION audit_logs_guard()'
)

revision = "a0b1c2d3e4f5"
down_revision = "f2a3b4c5d6e8"
branch_labels = None
depends_on = None


def _in(column, values):
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_role", sa.String(20), nullable=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=True),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("changes", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("meta", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("ip_prefix", sa.String(45), nullable=True),
        sa.Column("client", sa.String(60), nullable=True),
        sa.Column("subject_hash", sa.String(64), nullable=True),
        sa.CheckConstraint(_in("source", SOURCES), name="ck_audit_logs_source"),
        sa.CheckConstraint(_in("action", ACTIONS), name="ck_audit_logs_action"),
    )
    op.create_index("ix_audit_logs_business_time", "audit_logs", ["business_id", "occurred_at"])
    op.create_index("ix_audit_logs_business_entity", "audit_logs", ["business_id", "entity_type", "entity_id"])
    op.create_index("ix_audit_logs_business_actor_time", "audit_logs", ["business_id", "actor_user_id", "occurred_at"])
    op.create_index("ix_audit_logs_actor_time", "audit_logs", ["actor_user_id", "occurred_at"])

    op.execute(GUARD_FUNCTION_SQL)
    op.execute(ROW_TRIGGER_SQL)
    op.execute(TRUNCATE_TRIGGER_SQL)


def downgrade() -> None:
    # DROP TABLE is not stopped by the row / TRUNCATE triggers; they go with the table.
    op.drop_table("audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_guard()")
