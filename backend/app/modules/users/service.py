from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import Principal
from app.modules.users.models import User
from app.modules.users.repository import UserRepository


async def sync_user(session: AsyncSession, principal: Principal) -> User:
    """The user row for a validated token: created on first sign-in, and its username
    and email updated only when Keycloak's values differ (no write otherwise)."""
    users = UserRepository(session)
    user = await users.get_by_subject(principal.subject)
    if user is None:
        await users.insert_if_absent(
            keycloak_subject=principal.subject,
            username=principal.username,
            email=principal.email,
        )
        user = await users.get_by_subject(principal.subject)
        if user is None:  # pragma: no cover - the row exists after the insert
            raise RuntimeError("user row missing after insert")
        return user
    if user.username != principal.username or user.email != principal.email:
        user.username = principal.username
        user.email = principal.email
        await session.flush()
        # updated_at is set by the database; load it now, while the session is open.
        await session.refresh(user, ["updated_at"])
    return user
