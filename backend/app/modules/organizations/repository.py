import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import OrgRole
from app.modules.organizations.models import Membership, Organization
from app.modules.users.models import User


@dataclass(frozen=True)
class UserMembership:
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: OrgRole


@dataclass(frozen=True)
class Member:
    membership_id: uuid.UUID
    user_id: uuid.UUID
    username: str | None
    email: str | None
    role: OrgRole


class OrganizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, organization_id: uuid.UUID, *, for_update: bool = False) -> Organization:
        """The organization; with `for_update`, locked until the transaction ends."""
        query = select(Organization).where(Organization.id == organization_id)
        if for_update:
            query = query.with_for_update()
        return (await self._session.scalars(query)).one()

    async def slug_exists(self, slug: str) -> bool:
        return bool(
            await self._session.scalar(select(func.count()).where(Organization.slug == slug))
        )


class MembershipRepository:
    """Every query is constrained by organization_id, except list_for_user, which
    returns only the given user's own memberships."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(self, user_id: uuid.UUID) -> list[UserMembership]:
        """The user's own memberships, ordered by organization name."""
        rows = await self._session.execute(
            select(Organization.id, Organization.name, Organization.slug, Membership.role)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(Membership.user_id == user_id)
            .order_by(Organization.name, Organization.id)
        )
        return [
            UserMembership(
                organization_id=org_id, organization_name=name, organization_slug=slug, role=role
            )
            for org_id, name, slug, role in rows
        ]

    async def get_for_user(
        self, organization_id: uuid.UUID, user_id: uuid.UUID
    ) -> Membership | None:
        return await self._session.scalar(
            select(Membership).where(
                Membership.organization_id == organization_id, Membership.user_id == user_id
            )
        )

    async def get(self, organization_id: uuid.UUID, membership_id: uuid.UUID) -> Membership | None:
        """A membership by id, only if it belongs to this organization."""
        return await self._session.scalar(
            select(Membership).where(
                Membership.organization_id == organization_id, Membership.id == membership_id
            )
        )

    async def count_role(self, organization_id: uuid.UUID, role: OrgRole) -> int:
        return int(
            await self._session.scalar(
                select(func.count()).where(
                    Membership.organization_id == organization_id, Membership.role == role
                )
            )
            or 0
        )

    async def page(
        self, organization_id: uuid.UUID, *, offset: int, limit: int
    ) -> tuple[list[Member], int]:
        """Members ordered by username (then id), and the total count."""
        total = int(
            await self._session.scalar(
                select(func.count()).where(Membership.organization_id == organization_id)
            )
            or 0
        )
        rows = await self._session.execute(
            select(Membership.id, User.id, User.username, User.email, Membership.role)
            .join(User, User.id == Membership.user_id)
            .where(Membership.organization_id == organization_id)
            .order_by(User.username.nulls_last(), Membership.id)
            .offset(offset)
            .limit(limit)
        )
        members = [
            Member(membership_id=m_id, user_id=u_id, username=name, email=email, role=role)
            for m_id, u_id, name, email, role in rows
        ]
        return members, total

    async def member(self, membership: Membership) -> Member:
        user = await self._session.get_one(User, membership.user_id)
        return Member(
            membership_id=membership.id,
            user_id=user.id,
            username=user.username,
            email=user.email,
            role=membership.role,
        )
