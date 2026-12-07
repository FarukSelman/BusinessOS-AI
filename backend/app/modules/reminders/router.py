from fastapi import APIRouter, Depends, status, Query
from sqlalchemy.orm import Session
from uuid import UUID
from typing import List, Optional, Dict
from app.db.session import get_db
from app.db.unit_of_work import UnitOfWork
from app.modules.user.models import User
from app.shared.security.dependencies import get_current_user
from app.modules.reminders.repository import ReminderConfigRepository, ReminderLogRepository
from app.modules.reminders.service import ReminderService
from app.modules.business.models import Business
from app.modules.reminders.schemas import ReminderConfigCreate, ReminderConfigUpdate, ReminderConfigResponse, ReminderLogResponse, TestReminderResponse, WhatsAppStatusResponse
from app.core.config import settings
from app.core.exceptions import ForbiddenException
from app.modules.membership.models import Membership
from app.modules.reminders.whatsapp import TEMPLATE_BODY, whatsapp_live
from app.shared.enums.membership import MembershipRole
from app.shared.security.business import get_business_membership
from app.shared.security.rate_limit import limiter
from app.shared.utils.phone import mask_phone
from app.shared.security.business import require_admin, require_business_member

router = APIRouter(prefix="/businesses/{business_id}/reminders", tags=["Reminders"], dependencies=[Depends(require_business_member)])

def get_service(db: Session = Depends(get_db)) -> ReminderService:
    config_repo = ReminderConfigRepository(db)
    log_repo = ReminderLogRepository(db)
    uow = UnitOfWork(db)
    return ReminderService(config_repository=config_repo, log_repository=log_repo, uow=uow)

@router.post("/configs", response_model=ReminderConfigResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def create_config(
    business_id: UUID, 
    data: ReminderConfigCreate, 
    service: ReminderService = Depends(get_service), 
    current_user: User = Depends(get_current_user)
):
    return service.create_config(business_id=business_id, data=data)

@router.get("/configs", response_model=List[ReminderConfigResponse])
def list_configs(
    business_id: UUID, 
    page: int = Query(1, ge=1), 
    size: int = Query(20, ge=1, le=100),
    service: ReminderService = Depends(get_service), 
    current_user: User = Depends(get_current_user)
):
    return service.list_configs(business_id=business_id, page=page, size=size)

@router.patch("/configs/{config_id}", response_model=ReminderConfigResponse, dependencies=[Depends(require_admin)])
def update_config(
    business_id: UUID, 
    config_id: UUID, 
    data: ReminderConfigUpdate,
    service: ReminderService = Depends(get_service), 
    current_user: User = Depends(get_current_user)
):
    return service.update_config(business_id=business_id, config_id=config_id, data=data)

@router.delete("/configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
def delete_config(
    business_id: UUID, 
    config_id: UUID, 
    service: ReminderService = Depends(get_service), 
    current_user: User = Depends(get_current_user)
):
    service.delete_config(business_id=business_id, config_id=config_id)

ADMIN_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)
TEST_TOO_MANY = "Çok fazla test gönderimi yapıldı. Lütfen birkaç dakika sonra tekrar deneyin."


@router.get("/logs", response_model=List[ReminderLogResponse])
def list_logs(
    business_id: UUID,
    appointment_id: Optional[UUID] = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1),
    service: ReminderService = Depends(get_service),
    current_user: User = Depends(get_current_user),
    membership: Membership = Depends(get_business_membership),
):
    rows = service.list_logs(business_id=business_id, appointment_id=appointment_id, page=page, size=size)
    admin = membership.role in ADMIN_ROLES
    for row in rows:
        # The number is only ever shown masked, and with the preview only to owner/admin.
        row["recipient_phone"] = mask_phone(row.get("recipient_phone")) if admin else None
        if not admin:
            row["rendered_preview"] = None
    return rows


@router.get("/whatsapp", response_model=WhatsAppStatusResponse)
def whatsapp_status(business_id: UUID):
    """Live or simulation, from settings only (the page warns when no account is connected)."""
    live = whatsapp_live()
    return WhatsAppStatusResponse(
        mode="live" if live else "simulation",
        template_name=settings.WHATSAPP_TEMPLATE_NAME,
        template_language=settings.WHATSAPP_TEMPLATE_LANGUAGE,
        template_body=TEMPLATE_BODY,
        message=None if live else (
            "WhatsApp hesabı bağlı değil: hatırlatmalar gönderilmez, yalnızca ne gönderileceği kaydedilir (simülasyon)."
        ),
    )


def reminder_test_rate_limit(business_id: UUID, membership: Membership = Depends(get_business_membership)) -> None:
    limit, window = settings.REMINDER_TEST_LIMIT, settings.REMINDER_TEST_WINDOW_SECONDS
    if limit > 0 and not limiter.hit("reminder-test", f"{business_id}:{membership.user_id}", limit, window):
        from fastapi import HTTPException
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TEST_TOO_MANY, headers={"Retry-After": str(window)})

@router.post("/send-test/{config_id}", response_model=TestReminderResponse,
             dependencies=[Depends(require_admin), Depends(reminder_test_rate_limit)])
def send_test_reminder(
    business_id: UUID,
    config_id: UUID,
    phone: Optional[str] = Query(None, max_length=30, description="WhatsApp test: the number to send to"),
    db: Session = Depends(get_db),
    service: ReminderService = Depends(get_service), 
    current_user: User = Depends(get_current_user)
):
    """E-mail: to the logged-in user's own address. WhatsApp: to `phone`, or a preview in simulation."""
    business = db.get(Business, business_id)
    return service.send_test_reminder(
        business_id=business_id,
        config_id=config_id,
        to_email=current_user.email,
        business_name=business.name if business else "İşletme",
        to_phone=phone,
    )
