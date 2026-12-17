import uuid

from fastapi import APIRouter

from app.api.dependencies.database import DbSession
from app.api.dependencies.users import CurrentUser
from app.api.schemas import ApiModel
from app.core.permissions import OrgRole
from app.modules.organizations.repository import MembershipRepository

router = APIRouter(tags=["me"])


class MembershipOut(ApiModel):
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: OrgRole


class MeResponse(ApiModel):
    id: uuid.UUID
    username: str | None
    email: str | None
    is_super_admin: bool
    memberships: list[MembershipOut]


@router.get("/me", response_model=MeResponse)
async def get_me(current: CurrentUser, session: DbSession) -> MeResponse:
    """The signed-in user and the organizations they belong to (their own data only)."""
    memberships = await MembershipRepository(session).list_for_user(current.user.id)
    return MeResponse(
        id=current.user.id,
        username=current.user.username,
        email=current.user.email,
        is_super_admin=current.is_super_admin,
        memberships=[
            MembershipOut(
                organization_id=m.organization_id,
                organization_name=m.organization_name,
                organization_slug=m.organization_slug,
                role=m.role,
            )
            for m in memberships
        ],
    )
