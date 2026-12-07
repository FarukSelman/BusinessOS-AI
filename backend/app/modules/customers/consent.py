"""
WhatsApp opt-in of a customer (Meta policy and KVKK need explicit consent).

Owners/admins record it for consent given in person or on paper (source
STAFF); the public booking form records a ticked box (source BOOKING_FORM).
Who changed it and when is kept for both opting in and opting out.
"""
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundException
from app.modules.customers.models import Customer
from app.modules.user.models import User

SOURCE_STAFF = "STAFF"
SOURCE_BOOKING_FORM = "BOOKING_FORM"


class WhatsAppConsentUpdate(BaseModel):
    opt_in: bool


class WhatsAppConsentResponse(BaseModel):
    opt_in: bool
    opt_in_at: datetime | None = None
    opt_in_source: str | None = None
    opt_in_by_name: str | None = None
    opt_out_at: datetime | None = None
    opt_out_by_name: str | None = None


def _customer(db: Session, business_id: UUID, customer_id: UUID) -> Customer:
    customer = db.get(Customer, customer_id)
    if customer is None or customer.business_id != business_id or customer.is_deleted:
        raise NotFoundException("Müşteri bulunamadı.")
    return customer


def _name(db: Session, user_id) -> str | None:
    if user_id is None:
        return None
    user = db.get(User, user_id)
    return f"{user.first_name} {user.last_name}".strip() if user else None


def consent_view(db: Session, customer: Customer) -> WhatsAppConsentResponse:
    return WhatsAppConsentResponse(
        opt_in=customer.whatsapp_opt_in,
        opt_in_at=customer.whatsapp_opt_in_at,
        opt_in_source=customer.whatsapp_opt_in_source,
        opt_in_by_name=_name(db, customer.whatsapp_opt_in_by),
        opt_out_at=customer.whatsapp_opt_out_at,
        opt_out_by_name=_name(db, customer.whatsapp_opt_out_by),
    )


def get_consent(db: Session, business_id: UUID, customer_id: UUID) -> WhatsAppConsentResponse:
    return consent_view(db, _customer(db, business_id, customer_id))


def set_consent(db: Session, business_id: UUID, customer_id: UUID, opt_in: bool, user_id: UUID) -> WhatsAppConsentResponse:
    customer = _customer(db, business_id, customer_id)
    now = datetime.now(UTC)
    if opt_in:
        customer.whatsapp_opt_in = True
        customer.whatsapp_opt_in_at = now
        customer.whatsapp_opt_in_source = SOURCE_STAFF
        customer.whatsapp_opt_in_by = user_id
    else:
        customer.whatsapp_opt_in = False
        customer.whatsapp_opt_out_at = now
        customer.whatsapp_opt_out_by = user_id
    db.commit()
    db.refresh(customer)
    return consent_view(db, customer)


def record_booking_opt_in(customer: Customer) -> None:
    """The customer ticked the box on the public booking form (caller commits)."""
    customer.whatsapp_opt_in = True
    customer.whatsapp_opt_in_at = datetime.now(UTC)
    customer.whatsapp_opt_in_source = SOURCE_BOOKING_FORM
    customer.whatsapp_opt_in_by = None
