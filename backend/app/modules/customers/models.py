from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, String, Text, ForeignKey, Index, false
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.enums.customer import CustomerStatus
from app.shared.models.base import BaseModel

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.business.models import Business


class Customer(BaseModel):
    """
    Customer entity.

    Represents a customer of a business in the BusinessOS AI platform.
    """

    __tablename__ = "customers"

    business_id: Mapped[PG_UUID] = mapped_column(
        ForeignKey(
            "businesses.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    phone: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    status: Mapped[CustomerStatus] = mapped_column(
        Enum(
            CustomerStatus,
            name="customer_status",
        ),
        default=CustomerStatus.ACTIVE,
        nullable=False,
    )

    # WhatsApp reminders need the customer's explicit opt-in (Meta policy, KVKK).
    # Everyone starts without it; who changed it and when is kept.
    whatsapp_opt_in: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    whatsapp_opt_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # BOOKING_FORM (the customer ticked the box) or STAFF (recorded by a user)
    whatsapp_opt_in_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    whatsapp_opt_in_by: Mapped[PG_UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    whatsapp_opt_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    whatsapp_opt_out_by: Mapped[PG_UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        # Paged lists filter by business and sort by this column.
        Index("ix_customers_business_created", "business_id", "created_at"),
    )
