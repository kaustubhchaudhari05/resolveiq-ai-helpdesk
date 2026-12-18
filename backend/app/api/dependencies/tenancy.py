"""Tenant scoping: the organization of a request comes from the X-Organization-Id
header and is trusted only after the caller's membership has been checked."""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.api.dependencies.database import DbSession
from app.api.dependencies.users import AuthenticatedUser, CurrentUser
from app.core.errors import BadRequestError, ForbiddenError
from app.core.permissions import OrgRole, Permission, role_has_permission
from app.modules.audit.service import AuditContext
from app.modules.organizations.repository import MembershipRepository

ORGANIZATION_HEADER = "X-Organization-Id"

logger = logging.getLogger("app.auth")


@dataclass(frozen=True)
class TenantContext:
    organization_id: uuid.UUID
    current: AuthenticatedUser
    role: OrgRole
    request_id: str | None = None

    @property
    def audit(self) -> AuditContext:
        return AuditContext(actor_id=self.current.user.id, request_id=self.request_id)

    def can(self, permission: Permission) -> bool:
        return role_has_permission(self.role, permission)


async def get_tenant(request: Request, current: CurrentUser, session: DbSession) -> TenantContext:
    """400 if the header is missing or not a UUID; 403 if the caller is not a member.

    A nonexistent organization is also 403, so ids of other tenants reveal nothing.
    SUPER_ADMIN gets no exception: tenant data needs a membership.
    """
    raw = request.headers.get(ORGANIZATION_HEADER)
    if raw is None or not raw.strip():
        raise BadRequestError(
            "ORGANIZATION_REQUIRED", f"The {ORGANIZATION_HEADER} header is required."
        )
    try:
        organization_id = uuid.UUID(raw.strip())
    except ValueError:
        raise BadRequestError(
            "INVALID_ORGANIZATION_ID", f"The {ORGANIZATION_HEADER} header must be a UUID."
        ) from None

    membership = await MembershipRepository(session).get_for_user(organization_id, current.user.id)
    if membership is None:
        logger.info(
            "organization access denied",
            extra={
                "requestId": getattr(request.state, "request_id", None),
                "organizationId": str(organization_id),
                "userId": str(current.user.id),
            },
        )
        raise ForbiddenError("You are not a member of this organization.")
    request.state.organization_id = organization_id
    return TenantContext(
        organization_id=organization_id,
        current=current,
        role=membership.role,
        request_id=getattr(request.state, "request_id", None),
    )


Tenant = Annotated[TenantContext, Depends(get_tenant)]


def require(permission: Permission) -> Callable[[TenantContext], Awaitable[TenantContext]]:
    """Dependency: the tenant context, if the caller's role grants `permission`."""

    async def check(tenant: Tenant) -> TenantContext:
        if not tenant.can(permission):
            raise ForbiddenError()
        return tenant

    return check
