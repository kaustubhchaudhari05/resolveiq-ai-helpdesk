import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import OrgRole
from app.modules.organizations.models import Membership, Organization


@dataclass(frozen=True)
class UserMembership:
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: OrgRole


class MembershipRepository:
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
