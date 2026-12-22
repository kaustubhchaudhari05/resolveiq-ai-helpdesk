"""The caller's notifications in the organization from X-Organization-Id."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status

from app.api.dependencies.database import DbSession
from app.api.dependencies.tenancy import Tenant, TenantContext
from app.api.schemas import ApiModel, UserOut
from app.core.permissions import Permission
from app.modules.notifications import service
from app.modules.notifications.models import NotificationKind
from app.modules.users.repository import UserDirectory, UserRepository

router = APIRouter(tags=["notifications"])

PageNumber = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(alias="pageSize", ge=1, le=100)]


class NotificationOut(ApiModel):
    id: uuid.UUID
    kind: NotificationKind
    ticket_number: int
    ticket_title: str
    actor: UserOut | None
    data: dict[str, Any]
    read_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, row: service.NotificationRow, users: UserDirectory) -> "NotificationOut":
        notification = row.notification
        return cls(
            id=notification.id,
            kind=notification.kind,
            ticket_number=row.ticket_number,
            ticket_title=row.ticket_title,
            actor=UserOut.maybe(users.get(notification.actor_id)),
            data=notification.data,
            read_at=notification.read_at,
            created_at=notification.created_at,
        )


class NotificationPage(ApiModel):
    items: list[NotificationOut]
    total: int
    unread_count: int
    page: int
    page_size: int


def reader_of(tenant: TenantContext) -> service.Reader:
    return service.Reader(
        organization_id=tenant.organization_id,
        user_id=tenant.current.user.id,
        can_read_all=tenant.can(Permission.TICKET_READ_ALL),
        can_read_internal=tenant.can(Permission.COMMENT_INTERNAL),
    )


@router.get("/notifications", response_model=NotificationPage)
async def list_notifications(
    tenant: Tenant,
    session: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    unread: bool = False,
) -> NotificationPage:
    """Newest first; `unread=true` lists only unread ones. `unreadCount` is
    always the number of unread notifications."""
    result = await service.list_notifications(
        session,
        reader_of(tenant),
        unread_only=unread,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    users = await UserRepository(session).directory(
        row.notification.actor_id for row in result.items
    )
    return NotificationPage(
        items=[NotificationOut.of(row, users) for row in result.items],
        total=result.total,
        unread_count=result.unread_count,
        page=page,
        page_size=page_size,
    )


@router.post("/notifications/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(tenant: Tenant, session: DbSession) -> Response:
    await service.mark_all_read(session, reader_of(tenant))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/notifications/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(notification_id: uuid.UUID, tenant: Tenant, session: DbSession) -> Response:
    await service.mark_read(session, reader_of(tenant), notification_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
