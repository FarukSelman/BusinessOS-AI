"""faz15_whatsapp_reminders

WhatsApp reminder channel, customer opt-in and WhatsApp details on reminder logs.

Every existing customer starts WITHOUT WhatsApp opt-in (server default false);
nobody is opted in in bulk. Downgrade drops the columns but leaves the
WHATSAPP value in the reminderchannel enum (PostgreSQL cannot drop an enum
value); it is unused afterwards.

Revision ID: f2a3b4c5d6e8
Revises: e1f2a3b4c5d7
Create Date: 2026-12-07 12:00:00.000000

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'f2a3b4c5d6e8'
down_revision = 'e1f2a3b4c5d7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE cannot run inside a transaction block on older PostgreSQL versions.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE reminderchannel ADD VALUE IF NOT EXISTS 'WHATSAPP'")

    op.add_column('customers', sa.Column('whatsapp_opt_in', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('customers', sa.Column('whatsapp_opt_in_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('customers', sa.Column('whatsapp_opt_in_source', sa.String(length=20), nullable=True))
    op.add_column('customers', sa.Column('whatsapp_opt_in_by', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('customers', sa.Column('whatsapp_opt_out_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('customers', sa.Column('whatsapp_opt_out_by', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key('fk_customers_whatsapp_opt_in_by_users', 'customers', 'users',
                          ['whatsapp_opt_in_by'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('fk_customers_whatsapp_opt_out_by_users', 'customers', 'users',
                          ['whatsapp_opt_out_by'], ['id'], ondelete='SET NULL')

    op.add_column('reminder_logs', sa.Column('recipient_phone', sa.Text(), nullable=True))
    op.add_column('reminder_logs', sa.Column('is_simulated', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('reminder_logs', sa.Column('rendered_preview', sa.Text(), nullable=True))
    op.add_column('reminder_logs', sa.Column('provider_message_id', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('reminder_logs', 'provider_message_id')
    op.drop_column('reminder_logs', 'rendered_preview')
    op.drop_column('reminder_logs', 'is_simulated')
    op.drop_column('reminder_logs', 'recipient_phone')

    op.drop_constraint('fk_customers_whatsapp_opt_out_by_users', 'customers', type_='foreignkey')
    op.drop_constraint('fk_customers_whatsapp_opt_in_by_users', 'customers', type_='foreignkey')
    op.drop_column('customers', 'whatsapp_opt_out_by')
    op.drop_column('customers', 'whatsapp_opt_out_at')
    op.drop_column('customers', 'whatsapp_opt_in_by')
    op.drop_column('customers', 'whatsapp_opt_in_source')
    op.drop_column('customers', 'whatsapp_opt_in_at')
    op.drop_column('customers', 'whatsapp_opt_in')
