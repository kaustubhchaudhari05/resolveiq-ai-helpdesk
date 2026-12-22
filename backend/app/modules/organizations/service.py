"""Organization and membership use cases. Routes check permissions first; these
functions enforce the business rules and always work inside one organization."""

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.permissions import OrgRole
from app.modules.audit.models import AuditAction, AuditTargetType
from app.modules.audit.service import AuditContext, change, record
from app.modules.organizations.models import Membership, Organization
from app.modules.organizations.repository import (
    Member,
    MembershipRepository,
    OrganizationRepository,
)
from app.modules.users.models import User
from app.modules.users.repository import UserRepository


def _slug_taken() -> ConflictError:
    return ConflictError("SLUG_TAKEN", "An organization with this slug already exists.")


async def _user_by_email(session: AsyncSession, email: str) -> User:
    users = await UserRepository(session).find_by_email(email)
    if not users:
        raise NotFoundError("No user with this email has signed in yet.", code="USER_NOT_FOUND")
    if len(users) > 1:
        raise ConflictError("AMBIGUOUS_EMAIL", "More than one user has this email.")
    return users[0]


async def create_organization(
    session: AsyncSession, audit: AuditContext, *, name: str, slug: str, admin_email: str
) -> Organization:
    """Create an organization and make the user with `admin_email` its first ORG_ADMIN."""
    admin = await _user_by_email(session, admin_email)
    organizations = OrganizationRepository(session)
    if await organizations.slug_exists(slug):
        raise _slug_taken()
    organization = Organization(name=name, slug=slug)
    try:
        # Savepoint: a concurrent insert of the same slug fails here, not at commit.
        async with session.begin_nested():
            session.add(organization)
            await session.flush()
    except IntegrityError:
        raise _slug_taken() from None
    membership = Membership(
        organization_id=organization.id, user_id=admin.id, role=OrgRole.ORG_ADMIN
    )
    session.add(membership)
    await session.flush()
    record(
        session,
        audit,
        organization_id=organization.id,
        action=AuditAction.ORGANIZATION_CREATED,
        target_type=AuditTargetType.ORGANIZATION,
        target_id=organization.id,
        changes={"name": name, "slug": slug},
    )
    _record_membership(
        session, audit, membership, AuditAction.MEMBERSHIP_ADDED, {"role": OrgRole.ORG_ADMIN.value}
    )
    await session.flush()
    await session.refresh(organization)
    return organization


def _record_membership(
    session: AsyncSession,
    audit: AuditContext,
    membership: Membership,
    action: AuditAction,
    changes: dict[str, object],
) -> None:
    record(
        session,
        audit,
        organization_id=membership.organization_id,
        action=action,
        target_type=AuditTargetType.MEMBERSHIP,
        target_id=membership.id,
        changes={"userId": str(membership.user_id), **changes},
    )


async def rename_organization(
    session: AsyncSession, audit: AuditContext, organization_id: uuid.UUID, name: str
) -> Organization:
    organization = await OrganizationRepository(session).get(organization_id)
    if organization.name != name:
        record(
            session,
            audit,
            organization_id=organization_id,
            action=AuditAction.ORGANIZATION_RENAMED,
            target_type=AuditTargetType.ORGANIZATION,
            target_id=organization_id,
            changes={"name": change(organization.name, name)},
        )
        organization.name = name
        await session.flush()
        await session.refresh(organization)
    return organization


async def add_member(
    session: AsyncSession,
    audit: AuditContext,
    organization_id: uuid.UUID,
    *,
    email: str,
    role: OrgRole,
) -> Member:
    user = await _user_by_email(session, email)
    memberships = MembershipRepository(session)
    if await memberships.get_for_user(organization_id, user.id) is not None:
        raise ConflictError("ALREADY_MEMBER", "This user is already a member.")
    membership = Membership(organization_id=organization_id, user_id=user.id, role=role)
    try:
        async with session.begin_nested():
            session.add(membership)
            await session.flush()
    except IntegrityError:
        raise ConflictError("ALREADY_MEMBER", "This user is already a member.") from None
    _record_membership(
        session, audit, membership, AuditAction.MEMBERSHIP_ADDED, {"role": role.value}
    )
    await session.flush()
    return await memberships.member(membership)


async def _membership_or_404(
    session: AsyncSession, organization_id: uuid.UUID, membership_id: uuid.UUID
) -> Membership:
    # Looked up within the organization: another tenant's id is simply "not found".
    membership = await MembershipRepository(session).get(organization_id, membership_id)
    if membership is None:
        raise NotFoundError("Member not found.")
    return membership


async def _ensure_not_last_admin(
    session: AsyncSession, organization_id: uuid.UUID, membership: Membership
) -> None:
    if membership.role is not OrgRole.ORG_ADMIN:
        return
    # Serialise admin changes in this organization so two requests cannot each
    # remove "one of two" admins at the same time.
    await OrganizationRepository(session).get(organization_id, for_update=True)
    if await MembershipRepository(session).count_role(organization_id, OrgRole.ORG_ADMIN) <= 1:
        raise ConflictError("LAST_ORG_ADMIN", "An organization must keep at least one ORG_ADMIN.")


async def change_member_role(
    session: AsyncSession,
    audit: AuditContext,
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    role: OrgRole,
) -> Member:
    membership = await _membership_or_404(session, organization_id, membership_id)
    if membership.role is not role:
        await _ensure_not_last_admin(session, organization_id, membership)
        _record_membership(
            session,
            audit,
            membership,
            AuditAction.MEMBERSHIP_ROLE_CHANGED,
            {"role": change(membership.role.value, role.value)},
        )
        membership.role = role
        await session.flush()
    return await MembershipRepository(session).member(membership)


async def remove_member(
    session: AsyncSession, audit: AuditContext, organization_id: uuid.UUID, membership_id: uuid.UUID
) -> uuid.UUID:
    """Remove the membership; returns the removed user's id."""
    membership = await _membership_or_404(session, organization_id, membership_id)
    await _ensure_not_last_admin(session, organization_id, membership)
    _record_membership(
        session, audit, membership, AuditAction.MEMBERSHIP_REMOVED, {"role": membership.role.value}
    )
    await session.delete(membership)
    await session.flush()
    return membership.user_id
