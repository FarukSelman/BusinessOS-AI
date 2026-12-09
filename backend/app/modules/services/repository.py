from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base_repository import BaseRepository
from app.modules.services.models import Service
from app.shared.enums.service import ServiceStatus
from app.shared.utils.search import count_rows, text_search


class ServiceRepository(
    BaseRepository[Service]
):

    def __init__(
        self,
        db: Session,
    ):
        super().__init__(
            db=db,
            model=Service,
        )

    def list_by_business(
        self,
        business_id: UUID,
        page: int = 1,
        size: int = 50,
        search: str | None = None,
    ) -> list[Service]:

        rows, _ = self.list_page_by_business(
            business_id,
            page=page,
            size=size,
            search=search,
        )
        return rows

    def list_page_by_business(
        self,
        business_id: UUID,
        page: int = 1,
        size: int = 50,
        search: str | None = None,
        status: ServiceStatus | None = None,
        include_deleted: bool = False,
    ) -> tuple[list[Service], int]:
        """
        One page plus the total before paging (X-Total-Count).
        include_deleted is for name lookups only (old appointments keep
        pointing at a deleted service); pickers must leave it off.
        """

        statement = select(self.model).where(
            self.model.business_id == business_id,
        )
        if not include_deleted:
            statement = statement.where(self.model.is_deleted.is_(False))
        if status is not None:
            statement = statement.where(self.model.status == status)
        condition = text_search(search, self.model.name, self.model.category)
        if condition is not None:
            statement = statement.where(condition)
        total = count_rows(self.db, statement)
        statement = (
            statement
            .order_by(
                self.model.name.asc(),
                # Same names must not swap places between pages.
                self.model.id.asc(),
            )
            .offset(
                (page - 1) * size,
            )
            .limit(size)
        )
        return list(self.db.scalars(statement).all()), total

    def get_by_business(
        self,
        business_id: UUID,
        service_id: UUID,
    ) -> Service | None:

        statement = (
            select(self.model)
            .where(
                self.model.id == service_id,
                self.model.business_id == business_id,
                self.model.is_deleted.is_(False),
            )
        )

        return self.db.scalar(statement)

    def list_active_by_business(
        self,
        business_id: UUID,
    ) -> list[Service]:

        statement = (
            select(self.model)
            .where(
                self.model.business_id == business_id,
                self.model.status == ServiceStatus.ACTIVE,
                self.model.is_deleted.is_(False),
            )
            .order_by(
                self.model.name.asc(),
            )
        )

        return list(
            self.db.scalars(statement).all()
        )

    def list_by_category(
        self,
        business_id: UUID,
        category: str,
    ) -> list[Service]:

        statement = (
            select(self.model)
            .where(
                self.model.business_id == business_id,
                self.model.category == category,
                self.model.is_deleted.is_(False),
            )
        )

        return list(
            self.db.scalars(statement).all()
        )

    def search_by_name(
        self,
        business_id: UUID,
        query: str,
    ) -> list[Service]:

        condition = text_search(query, self.model.name)
        if condition is None:
            return []
        statement = (
            select(self.model)
            .where(
                self.model.business_id == business_id,
                condition,
                self.model.is_deleted.is_(False),
            )
        )

        return list(
            self.db.scalars(statement).all()
        )
