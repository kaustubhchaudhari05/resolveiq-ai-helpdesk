import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.database.columns import (
    created_at_column,
    updated_at_column,
    uuid_primary_key,
)


class User(Base):
    """A person known to the application. Identity lives in Keycloak; this row links
    the Keycloak subject to application data. Not tenant-owned: memberships are."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "char_length(keycloak_subject) BETWEEN 1 AND 255", name="keycloak_subject_length"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    keycloak_subject: Mapped[str] = mapped_column(Text, unique=True)
    username: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()
