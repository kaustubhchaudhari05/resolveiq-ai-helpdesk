"""Base for API request/response schemas: camelCase JSON, snake_case Python."""

import uuid

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.modules.users.repository import UserSummary


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class UserOut(ApiModel):
    id: uuid.UUID
    username: str | None
    email: str | None

    @classmethod
    def of(cls, user: UserSummary) -> "UserOut":
        return cls(id=user.id, username=user.username, email=user.email)

    @classmethod
    def maybe(cls, user: UserSummary | None) -> "UserOut | None":
        return None if user is None else cls.of(user)
