from collections.abc import AsyncIterator
from typing import Annotated, cast

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import Database


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One transaction per request: committed if the route succeeds, rolled back if it
    raises."""
    database = cast(Database, request.app.state.database)
    async with database.session() as session:
        yield session


# scope="function": commit before the response is sent, so a failed commit is an error
# response rather than a success the client already received.
DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
