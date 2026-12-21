from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.audit.schemas import AuditAction, AuditLogResponse
from app.modules.audit.service import list_audit_logs
from app.shared.security.business import require_admin

# Read-only on purpose: the log has no create, update or delete endpoint.
# Owners and admins only; employees and viewers get 403.
router = APIRouter(
    prefix="/businesses/{business_id}/audit-logs",
    tags=["Audit log"],
    dependencies=[Depends(require_admin)],
)


@router.get("", response_model=list[AuditLogResponse])
def list_logs(
    business_id: UUID,
    response: Response,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=100),
    date_from: date | None = None,
    date_to: date | None = None,
    actor_user_id: UUID | None = None,
    action: AuditAction | None = None,
    entity_type: str | None = Query(None, max_length=50),
    entity_id: UUID | None = None,
    db: Session = Depends(get_db),
):
    items, total = list_audit_logs(
        db, business_id, page=page, size=size, date_from=date_from, date_to=date_to,
        actor_user_id=actor_user_id, action=action, entity_type=entity_type, entity_id=entity_id,
    )
    response.headers["X-Total-Count"] = str(total)
    return items
