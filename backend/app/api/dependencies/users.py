from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends

from app.api.dependencies.auth import CurrentPrincipal
from app.api.dependencies.database import DbSession
from app.core.security import Principal
from app.modules.users.models import User
from app.modules.users.service import sync_user


@dataclass(frozen=True)
class AuthenticatedUser:
    user: User
    principal: Principal

    @property
    def is_super_admin(self) -> bool:
        return self.principal.is_super_admin


async def get_current_user(principal: CurrentPrincipal, session: DbSession) -> AuthenticatedUser:
    """The signed-in user's row, created on the first authenticated request."""
    return AuthenticatedUser(user=await sync_user(session, principal), principal=principal)


CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
