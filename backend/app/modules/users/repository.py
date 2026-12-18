import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


@dataclass(frozen=True)
class UserSummary:
    id: uuid.UUID
    username: str | None
    email: str | None


@dataclass
class UserDirectory:
    """Users referenced by other records (tickets, comments, audit events)."""

    users: dict[uuid.UUID, UserSummary] = field(default_factory=dict)

    def get(self, user_id: uuid.UUID | None) -> UserSummary | None:
        return None if user_id is None else self.users.get(user_id)

    def require(self, user_id: uuid.UUID) -> UserSummary:
        return self.users[user_id]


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

    async def directory(self, user_ids: Iterable[uuid.UUID | None]) -> UserDirectory:
        """The given users, looked up in one query."""
        ids = {user_id for user_id in user_ids if user_id is not None}
        if not ids:
            return UserDirectory()
        rows = await self._session.execute(
            select(User.id, User.username, User.email).where(User.id.in_(ids))
        )
        return UserDirectory(
            {
                user_id: UserSummary(id=user_id, username=username, email=email)
                for user_id, username, email in rows
            }
        )
