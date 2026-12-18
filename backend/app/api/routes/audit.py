"""The organization's audit log (organization from X-Organization-Id)."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.api.dependencies.database import DbSession
from app.api.dependencies.tenancy import TenantContext, require
from app.api.schemas import ApiModel, UserOut
from app.core.permissions import Permission
from app.modules.audit import queries
from app.modules.audit.models import AuditAction, AuditEvent, AuditTargetType
from app.modules.users.repository import UserDirectory

router = APIRouter(tags=["audit"])


class AuditEventOut(ApiModel):
    id: uuid.UUID
    action: AuditAction
    actor: UserOut | None
    target_type: AuditTargetType
    target_id: uuid.UUID
    changes: dict[str, Any]
    request_id: str | None
    created_at: datetime

    @classmethod
    def of(cls, event: AuditEvent, users: UserDirectory) -> "AuditEventOut":
        return cls(
            id=event.id,
            action=event.action,
            actor=UserOut.maybe(users.get(event.actor_id)),
            target_type=event.target_type,
            target_id=event.target_id,
            changes=event.changes,
            request_id=event.request_id,
            created_at=event.created_at,
        )


class AuditEventPage(ApiModel):
    items: list[AuditEventOut]
    total: int
    page: int
    page_size: int


@router.get("/organization/audit-events", response_model=AuditEventPage)
async def list_audit_events(
    tenant: Annotated[TenantContext, Depends(require(Permission.AUDIT_READ))],
    session: DbSession,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
    target_type: Annotated[AuditTargetType | None, Query(alias="targetType")] = None,
    target_id: Annotated[uuid.UUID | None, Query(alias="targetId")] = None,
) -> AuditEventPage:
    """Newest first."""
    result = await queries.organization_log(
        session,
        tenant.organization_id,
        target_type=target_type,
        target_id=target_id,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return AuditEventPage(
        items=[AuditEventOut.of(e, result.users) for e in result.events],
        total=result.total,
        page=page,
        page_size=page_size,
    )
