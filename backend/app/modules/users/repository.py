from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_subject(self, keycloak_subject: str) -> User | None:
        return await self._session.scalar(
            select(User).where(User.keycloak_subject == keycloak_subject)
        )

    async def find_by_email(self, email: str) -> list[User]:
        """Users with this email, compared case-insensitively."""
        result = await self._session.scalars(
            select(User).where(func.lower(User.email) == email.strip().lower()).limit(2)
        )
        return list(result)

    async def insert_if_absent(
        self, *, keycloak_subject: str, username: str | None, email: str | None
    ) -> None:
        """Insert a user; does nothing if a concurrent request already created it."""
        await self._session.execute(
            insert(User)
            .values(keycloak_subject=keycloak_subject, username=username, email=email)
            .on_conflict_do_nothing(index_elements=[User.keycloak_subject])
        )
