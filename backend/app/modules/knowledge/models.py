import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.database.columns import (
    StrEnumText,
    created_at_column,
    updated_at_column,
    uuid_primary_key,
)
from app.modules.knowledge.extraction import (
    FILENAME_MAX_LENGTH,
    MAX_FILE_BYTES,
    MAX_PDF_PAGES,
    MAX_TEXT_CHARS,
    TITLE_MAX_LENGTH,
    DocumentType,
)


class DocumentVisibility(StrEnum):
    """Who may read a document (and, later, whose answers may use it)."""

    STAFF = "STAFF"  # ORG_ADMIN and SUPPORT_AGENT
    EVERYONE = "EVERYONE"  # every member of the organization


def _values(enum_type: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_type)


class KnowledgeDocument(Base):
    """An organization's knowledge document: extracted text only, no original file.

    (organization_id, sha256) is unique, so the same file is stored once per
    organization. (id, organization_id) is unique so that chunks can reference a
    document together with its organization.
    """

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("organization_id", "sha256"),
        CheckConstraint(
            f"char_length(btrim(title)) BETWEEN 1 AND {TITLE_MAX_LENGTH}", name="title_length"
        ),
        CheckConstraint(
            f"char_length(btrim(filename)) BETWEEN 1 AND {FILENAME_MAX_LENGTH}",
            name="filename_length",
        ),
        CheckConstraint(f"content_type IN ({_values(DocumentType)})", name="content_type_valid"),
        CheckConstraint(f"visibility IN ({_values(DocumentVisibility)})", name="visibility_valid"),
        CheckConstraint(f"size_bytes BETWEEN 1 AND {MAX_FILE_BYTES}", name="size_bytes_range"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint(
            f"char_count = char_length(text) AND char_count BETWEEN 1 AND {MAX_TEXT_CHARS}",
            name="text_length",
        ),
        CheckConstraint(
            f"(page_count IS NOT NULL) = (content_type = '{DocumentType.PDF.value}') "
            f"AND (page_count IS NULL OR page_count BETWEEN 1 AND {MAX_PDF_PAGES})",
            name="page_count_valid",
        ),
        Index("ix_knowledge_documents_organization_id_created_at", "organization_id", "created_at"),
        Index("ix_knowledge_documents_organization_id_visibility", "organization_id", "visibility"),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[DocumentType] = mapped_column(StrEnumText(DocumentType))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    visibility: Mapped[DocumentVisibility] = mapped_column(StrEnumText(DocumentVisibility))
    text: Mapped[str] = mapped_column(Text)
    char_count: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


def visible_visibilities(can_read_all: bool) -> tuple[DocumentVisibility, ...]:
    """The visibilities a reader may see. Every query for documents (and later for
    their chunks) filters on this, so hidden documents are never even loaded."""
    if can_read_all:
        return tuple(DocumentVisibility)
    return (DocumentVisibility.EVERYONE,)
