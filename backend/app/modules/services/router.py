from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.db.unit_of_work import UnitOfWork

from app.modules.services.repository import ServiceRepository
from app.modules.services.schemas import (
    ServiceCreate,
    ServiceResponse,
    ServiceUpdate,
)
from app.modules.services.service import ServiceService
from app.shared.enums.service import ServiceStatus

from app.modules.user.models import User

from app.shared.security.dependencies import get_current_user
from app.shared.security.business import require_admin, require_business_member


router = APIRouter(
    prefix="/businesses/{business_id}/services",
    tags=["Services"],
    dependencies=[Depends(require_business_member)],
)


# --------------------------------------------------
# Dependency
# --------------------------------------------------

def get_service(
    db: Session = Depends(get_db),
) -> ServiceService:

    repository = ServiceRepository(
        db,
    )

    uow = UnitOfWork(
        db,
    )

    return ServiceService(
        repository=repository,
        uow=uow,
    )


# --------------------------------------------------
# CREATE
# --------------------------------------------------

@router.post(
    "",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create service",
    dependencies=[Depends(require_admin)],
)
def create_service(
    business_id: UUID,

    data: ServiceCreate,

    service: ServiceService = Depends(
        get_service,
    ),

    current_user: User = Depends(
        get_current_user,
    ),
):

    return service.create(
        business_id,
        data=data,
    )


# --------------------------------------------------
# LIST
# --------------------------------------------------

@router.get(
    "",
    response_model=list[ServiceResponse],
    summary="List services",
)
def list_services(
    business_id: UUID,
    response: Response,

    page: int = 1,
    size: int = 50,
    # Turkish-insensitive match on name and category
    search: str | None = None,
    # Optional ACTIVE / INACTIVE filter; omitted = both (as before)
    status_filter: ServiceStatus | None = Query(None, alias="status"),
    # Also deleted services, flagged with is_deleted: only for naming the
    # service of old appointments, never for pickers.
    include_deleted: bool = False,

    service: ServiceService = Depends(
        get_service,
    ),

    current_user: User = Depends(
        get_current_user,
    ),
):

    rows, total = service.list_page(
        business_id,
        page=page,
        size=size,
        search=search,
        status=status_filter,
        include_deleted=include_deleted,
    )
    response.headers["X-Total-Count"] = str(total)
    return rows


# --------------------------------------------------
# GET
# --------------------------------------------------

@router.get(
    "/{service_id}",
    response_model=ServiceResponse,
    summary="Get service",
)
def get_service_detail(
    business_id: UUID,
    service_id: UUID,

    service: ServiceService = Depends(
        get_service,
    ),

    current_user: User = Depends(
        get_current_user,
    ),
):

    return service.get(
        business_id,
        service_id,
    )


# --------------------------------------------------
# UPDATE
# --------------------------------------------------

@router.patch(
    "/{service_id}",
    response_model=ServiceResponse,
    summary="Update service",
    dependencies=[Depends(require_admin)],
)
def update_service(
    business_id: UUID,
    service_id: UUID,

    data: ServiceUpdate,

    service: ServiceService = Depends(
        get_service,
    ),

    current_user: User = Depends(
        get_current_user,
    ),
):

    return service.update(
        business_id,
        service_id,
        data=data,
    )


# --------------------------------------------------
# DELETE
# --------------------------------------------------

@router.delete(
    "/{service_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete service",
    dependencies=[Depends(require_admin)],
)
def delete_service(
    business_id: UUID,
    service_id: UUID,

    service: ServiceService = Depends(
        get_service,
    ),

    current_user: User = Depends(
        get_current_user,
    ),
) -> Response:

    service.delete(
        business_id,
        service_id,
    )

    return Response(
        status_code=status.HTTP_204_NO_CONTENT,
    )
