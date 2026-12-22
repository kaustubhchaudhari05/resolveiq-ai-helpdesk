"""Knowledge document use cases. Routes check permissions first; these functions
enforce the business rules, always inside one organization, and audit changes
(metadata only: a document's text never goes into the audit log)."""

import uuid
from collections.abc import Sequence
from typing import NamedTuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.modules.audit.models import AuditAction, AuditTargetType
from app.modules.audit.service import AuditContext, change, record
from app.modules.knowledge.extraction import ExtractedDocument
from app.modules.knowledge.models import DocumentVisibility, KnowledgeDocument
from app.modules.knowledge.repository import KnowledgeDocumentRepository

ALL_VISIBILITIES = tuple(DocumentVisibility)


class UpdatedDocument(NamedTuple):
    document: KnowledgeDocument
    previous_visibility: DocumentVisibility


def _not_found() -> NotFoundError:
    return NotFoundError("Knowledge document not found.", code="KNOWLEDGE_DOCUMENT_NOT_FOUND")


def _duplicate(existing: KnowledgeDocument) -> ConflictError:
    error = ConflictError(
        "DOCUMENT_DUPLICATE", "This file has already been uploaded to the knowledge base."
    )
    # Only staff upload, and staff can see every document of the organization.
    error.details = {"documentId": str(existing.id)}
    return error


def _record(
    session: AsyncSession,
    audit: AuditContext,
    document: KnowledgeDocument,
    action: AuditAction,
    changes: dict[str, object],
) -> None:
    record(
        session,
        audit,
        organization_id=document.organization_id,
        action=action,
        target_type=AuditTargetType.KNOWLEDGE_DOCUMENT,
        target_id=document.id,
        changes=changes,
    )


async def upload_document(
    session: AsyncSession,
    audit: AuditContext,
    organization_id: uuid.UUID,
    extracted: ExtractedDocument,
    *,
    title: str | None,
    visibility: DocumentVisibility,
) -> KnowledgeDocument:
    """Store an extracted document. 409 DOCUMENT_DUPLICATE if the organization
    already has a file with the same SHA-256."""
    documents = KnowledgeDocumentRepository(session)
    existing = await documents.find_by_sha256(organization_id, extracted.sha256)
    if existing is not None:
        raise _duplicate(existing)
    document = KnowledgeDocument(
        organization_id=organization_id,
        title=title or extracted.default_title,
        filename=extracted.filename,
        content_type=extracted.content_type,
        size_bytes=extracted.size_bytes,
        sha256=extracted.sha256,
        visibility=visibility,
        text=extracted.text,
        char_count=len(extracted.text),
        page_count=extracted.page_count,
        uploaded_by_id=audit.actor_id,
    )
    try:
        # Savepoint: a concurrent upload of the same file fails here, not at commit.
        async with session.begin_nested():
            session.add(document)
            await session.flush()
    except IntegrityError:
        existing = await documents.find_by_sha256(organization_id, extracted.sha256)
        if existing is None:
            raise
        raise _duplicate(existing) from None
    _record(
        session,
        audit,
        document,
        AuditAction.KNOWLEDGE_DOCUMENT_UPLOADED,
        {
            "title": document.title,
            "filename": document.filename,
            "contentType": document.content_type.value,
            "sizeBytes": document.size_bytes,
            "sha256": document.sha256,
            "visibility": document.visibility.value,
        },
    )
    await session.flush()
    await session.refresh(document)
    return document


async def get_document(
    session: AsyncSession,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    visibilities: Sequence[DocumentVisibility],
) -> KnowledgeDocument:
    """404 if the document does not exist, belongs to another organization or is
    hidden from the reader: the three cases look the same."""
    document = await KnowledgeDocumentRepository(session).get(
        organization_id, document_id, visibilities
    )
    if document is None:
        raise _not_found()
    return document


async def update_document(
    session: AsyncSession,
    audit: AuditContext,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    title: str | None = None,
    visibility: DocumentVisibility | None = None,
) -> UpdatedDocument:
    """Change the title and/or visibility; audited only if something changed."""
    document = await KnowledgeDocumentRepository(session).get(
        organization_id, document_id, ALL_VISIBILITIES, for_update=True
    )
    if document is None:
        raise _not_found()
    previous_visibility = document.visibility
    changes: dict[str, object] = {}
    if title is not None and title != document.title:
        changes["title"] = change(document.title, title)
        document.title = title
    if visibility is not None and visibility is not document.visibility:
        changes["visibility"] = change(document.visibility.value, visibility.value)
        document.visibility = visibility
    if changes:
        _record(session, audit, document, AuditAction.KNOWLEDGE_DOCUMENT_UPDATED, changes)
        await session.flush()
        await session.refresh(document)
    return UpdatedDocument(document, previous_visibility)


async def delete_document(
    session: AsyncSession,
    audit: AuditContext,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
) -> KnowledgeDocument:
    """Delete the document (chunks cascade); returns the deleted object, whose
    loaded attributes stay readable until the transaction ends."""
    document = await KnowledgeDocumentRepository(session).get(
        organization_id, document_id, ALL_VISIBILITIES, for_update=True
    )
    if document is None:
        raise _not_found()
    _record(
        session,
        audit,
        document,
        AuditAction.KNOWLEDGE_DOCUMENT_DELETED,
        {
            "title": document.title,
            "filename": document.filename,
            "sha256": document.sha256,
            "visibility": document.visibility.value,
        },
    )
    await session.delete(document)
    await session.flush()
    return document
