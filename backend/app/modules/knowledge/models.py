import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.database.columns import (
    StrEnumText,
    created_at_column,
    updated_at_column,
    uuid_primary_key,
)
from app.infrastructure.database.vector import Vector
from app.modules.knowledge.chunking import CHUNK_MAX_CHARS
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


class IndexStatus(StrEnum):
    """Where a document is in chunking and embedding (see indexing.py)."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    READY = "READY"
    FAILED = "FAILED"


class IndexErrorCode(StrEnum):
    """Stored when indexing fails; embedding failures store their LLM_* code."""

    QUEUE_UNAVAILABLE = "AI_QUEUE_UNAVAILABLE"
    ABANDONED = "INDEX_ABANDONED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


EMBEDDING_MODEL_MAX_LENGTH = 200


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
        CheckConstraint(f"index_status IN ({_values(IndexStatus)})", name="index_status_valid"),
        CheckConstraint(
            "index_error_code IS NULL OR char_length(index_error_code) BETWEEN 1 AND 64",
            name="index_error_code_length",
        ),
        CheckConstraint(
            "(index_status = 'FAILED') = (index_error_code IS NOT NULL)",
            name="index_failed_has_code",
        ),
        CheckConstraint(
            f"index_model IS NULL OR char_length(index_model) "
            f"BETWEEN 1 AND {EMBEDDING_MODEL_MAX_LENGTH}",
            name="index_model_length",
        ),
        CheckConstraint("chunk_count >= 0", name="chunk_count_range"),
        Index("ix_knowledge_documents_organization_id_created_at", "organization_id", "created_at"),
        Index("ix_knowledge_documents_organization_id_visibility", "organization_id", "visibility"),
        # The worker finds its document by the job id it was given.
        Index("uq_knowledge_documents_index_job_id", "index_job_id", unique=True),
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
    # Indexing (chunks + embeddings), done by a background job. Each request for
    # indexing gets a new index_job_id; only the job holding it may write results.
    index_status: Mapped[IndexStatus] = mapped_column(
        StrEnumText(IndexStatus), server_default=IndexStatus.PENDING.value
    )
    index_job_id: Mapped[uuid.UUID] = mapped_column(
        default=uuid.uuid4, server_default=sql_text("gen_random_uuid()")
    )
    index_error_code: Mapped[str | None] = mapped_column(Text)
    # The embedding model of the current or last indexing run.
    index_model: Mapped[str | None] = mapped_column(Text)
    chunk_count: Mapped[int] = mapped_column(Integer, server_default="0")
    index_requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    index_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def visible_visibilities(can_read_all: bool) -> tuple[DocumentVisibility, ...]:
    """The visibilities a reader may see. Every query for documents (and later for
    their chunks) filters on this, so hidden documents are never even loaded."""
    if can_read_all:
        return tuple(DocumentVisibility)
    return (DocumentVisibility.EVERYONE,)


class KnowledgeChunk(Base):
    """A piece of a document's text with its embedding. The composite foreign key
    makes the chunk's organization equal its document's, and deleting the
    document deletes its chunks. Who may read a chunk is decided by its document
    (joined in every query), so visibility lives in one place."""

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["knowledge_documents.id", "knowledge_documents.organization_id"],
            name="fk_knowledge_chunks_document_id_knowledge_documents",
            ondelete="CASCADE",
        ),
        UniqueConstraint("document_id", "chunk_index"),
        CheckConstraint("chunk_index >= 0", name="chunk_index_range"),
        CheckConstraint(f"char_length(text) BETWEEN 1 AND {CHUNK_MAX_CHARS}", name="text_length"),
        CheckConstraint(
            "char_start >= 0 AND char_end - char_start = char_length(text)",
            name="char_range_valid",
        ),
        CheckConstraint(
            f"char_length(embedding_model) BETWEEN 1 AND {EMBEDDING_MODEL_MAX_LENGTH}",
            name="embedding_model_length",
        ),
        # Retrieval: one organization, vectors of the configured model.
        Index(
            "ix_knowledge_chunks_organization_id_embedding_model",
            "organization_id",
            "embedding_model",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column()
    document_id: Mapped[uuid.UUID] = mapped_column()
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    embedding: Mapped[tuple[float, ...]] = mapped_column(Vector())
    embedding_model: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()
