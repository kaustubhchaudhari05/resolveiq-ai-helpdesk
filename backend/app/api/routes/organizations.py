"""Organization and membership endpoints.

POST /organizations is a platform action (SUPER_ADMIN). Everything under
/organization acts on the organization named by the X-Organization-Id header.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import ConfigDict, Field, field_validator

from app.api.dependencies.database import DbSession
from app.api.dependencies.realtime import EventsDep
from app.api.dependencies.tenancy import TenantContext, require
from app.api.dependencies.users import CurrentUser
from app.api.schemas import ApiModel
from app.core.errors import ForbiddenError
from app.core.permissions import OrgRole, Permission
from app.modules.audit.service import AuditContext
from app.modules.organizations import service
from app.modules.organizations.models import Organization
from app.modules.organizations.repository import (
    Member,
    MembershipRepository,
    OrganizationRepository,
)
from app.modules.realtime import events as realtime

router = APIRouter(tags=["organizations"])

SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]{0,61}[a-z0-9]$"


class RequestModel(ApiModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Name = Annotated[str, Field(min_length=1, max_length=200)]
Email = Annotated[str, Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")]


class CreateOrganizationRequest(RequestModel):
    name: Name
    slug: str = Field(pattern=SLUG_PATTERN)
    admin_email: Email

    @field_validator("slug", mode="before")
    @classmethod
    def _lower_slug(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class UpdateOrganizationRequest(RequestModel):
    name: Name


class AddMemberRequest(RequestModel):
    email: Email
    role: OrgRole


class UpdateMemberRequest(RequestModel):
    role: OrgRole


class OrganizationOut(ApiModel):
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, organization: Organization) -> "OrganizationOut":
        return cls(
            id=organization.id,
            name=organization.name,
            slug=organization.slug,
            created_at=organization.created_at,
            updated_at=organization.updated_at,
        )


class MemberOut(ApiModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    username: str | None
    email: str | None
    role: OrgRole

    @classmethod
    def of(cls, member: Member) -> "MemberOut":
        return cls(
            membership_id=member.membership_id,
            user_id=member.user_id,
            username=member.username,
            email=member.email,
            role=member.role,
        )


class MemberPage(ApiModel):
    items: list[MemberOut]
    total: int
    page: int
    page_size: int


@router.post("/organizations", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: CreateOrganizationRequest, request: Request, current: CurrentUser, session: DbSession
) -> OrganizationOut:
    """SUPER_ADMIN only. The user with `adminEmail` becomes the first ORG_ADMIN."""
    if not current.is_super_admin:
        raise ForbiddenError()
    audit = AuditContext(
        actor_id=current.user.id, request_id=getattr(request.state, "request_id", None)
    )
    organization = await service.create_organization(
        session, audit, name=body.name, slug=body.slug, admin_email=body.admin_email
    )
    return OrganizationOut.of(organization)


@router.get("/organization", response_model=OrganizationOut)
async def get_organization(
    tenant: Annotated[TenantContext, Depends(require(Permission.ORGANIZATION_READ))],
    session: DbSession,
) -> OrganizationOut:
    return OrganizationOut.of(await OrganizationRepository(session).get(tenant.organization_id))


@router.patch("/organization", response_model=OrganizationOut)
async def update_organization(
    body: UpdateOrganizationRequest,
    tenant: Annotated[TenantContext, Depends(require(Permission.ORGANIZATION_UPDATE))],
    session: DbSession,
) -> OrganizationOut:
    organization = await service.rename_organization(
        session, tenant.audit, tenant.organization_id, body.name
    )
    return OrganizationOut.of(organization)


@router.get("/organization/members", response_model=MemberPage)
async def list_members(
    tenant: Annotated[TenantContext, Depends(require(Permission.MEMBERSHIP_READ))],
    session: DbSession,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> MemberPage:
    members, total = await MembershipRepository(session).page(
        tenant.organization_id, offset=(page - 1) * page_size, limit=page_size
    )
    return MemberPage(
        items=[MemberOut.of(m) for m in members], total=total, page=page, page_size=page_size
    )


@router.post("/organization/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    body: AddMemberRequest,
    tenant: Annotated[TenantContext, Depends(require(Permission.MEMBERSHIP_MANAGE))],
    session: DbSession,
    events: EventsDep,
) -> MemberOut:
    member = await service.add_member(
        session, tenant.audit, tenant.organization_id, email=body.email, role=body.role
    )
    events.publish(realtime.membership_changed(tenant.organization_id, member.user_id))
    return MemberOut.of(member)


@router.patch("/organization/members/{membership_id}", response_model=MemberOut)
async def update_member(
    membership_id: uuid.UUID,
    body: UpdateMemberRequest,
    tenant: Annotated[TenantContext, Depends(require(Permission.MEMBERSHIP_MANAGE))],
    session: DbSession,
    events: EventsDep,
) -> MemberOut:
    member = await service.change_member_role(
        session, tenant.audit, tenant.organization_id, membership_id, body.role
    )
    # The user's open sockets re-read their role (staff events start or stop).
    events.publish(realtime.membership_changed(tenant.organization_id, member.user_id))
    return MemberOut.of(member)


@router.delete("/organization/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    membership_id: uuid.UUID,
    tenant: Annotated[TenantContext, Depends(require(Permission.MEMBERSHIP_MANAGE))],
    session: DbSession,
    events: EventsDep,
) -> Response:
    user_id = await service.remove_member(
        session, tenant.audit, tenant.organization_id, membership_id
    )
    # Closes the removed user's sockets for this organization (4403).
    events.publish(realtime.membership_changed(tenant.organization_id, user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
