from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

AuditAction = Literal[
    "create", "update", "delete", "restore", "approve", "reject",
    "login_success", "login_failure", "access_denied",
]


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_user_id: UUID | None
    actor_name: str | None = None
    actor_role: str | None
    source: str
    action: str
    entity_type: str | None
    entity_id: UUID | None
    changes: dict | None
    meta: dict | None
    request_id: str | None
    ip_prefix: str | None
    client: str | None
