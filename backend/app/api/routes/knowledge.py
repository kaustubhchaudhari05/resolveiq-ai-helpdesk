"""Knowledge documents of the organization named by X-Organization-Id.

Staff (`knowledge:manage`) upload, edit, delete and re-index. Every member may
read (`knowledge:read`); without `knowledge:read_all` only EVERYONE documents
exist for them: hidden documents are left out of lists and are 404 when asked for.

After an upload the document is indexed (chunks + embeddings) by a background
job; `indexStatus` shows how far it got. Search ranks the chunks of documents
the caller may read; ask answers from them with citations.
"""

import logging
import time
import uuid
from datetime import datetime
from typing import Annotated, Any

from anyio import to_thread
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import FormData, UploadFile

from app.api.dependencies.ai import DatabaseDep
from app.api.dependencies.database import DbSession
from app.api.dependencies.knowledge import EmbedderDep, IndexDispatcherDep, LlmDep
from app.api.dependencies.realtime import Events, EventsDep
from app.api.dependencies.tenancy import TenantContext, require
from app.api.schemas import ApiModel, UserOut
from app.core.config import Settings
from app.core.errors import AppError
from app.core.permissions import Permission
from app.infrastructure.llm import LlmError, LlmErrorCode
from app.modules.knowledge import answering, indexing, retrieval, service
from app.modules.knowledge.dispatch import IndexDispatcher
from app.modules.knowledge.extraction import (
    MAX_FILE_BYTES,
    TITLE_MAX_LENGTH,
    DocumentType,
    extract_document,
    file_too_large,
)
from app.modules.knowledge.models import (
    DocumentVisibility,
    IndexStatus,
    KnowledgeDocument,
    visible_visibilities,
)
from app.modules.knowledge.repository import KnowledgeDocumentRepository
from app.modules.realtime import domain as realtime
from app.modules.realtime import events as realtime_events
from app.modules.users.repository import UserDirectory, UserRepository

router = APIRouter(tags=["knowledge"])
logger = logging.getLogger("app.knowledge")

# Room for the multipart boundaries and the small form fields around the file.
MAX_UPLOAD_REQUEST_BYTES = MAX_FILE_BYTES + 64 * 1024
FORM_FIELDS = frozenset({"file", "title", "visibility"})

Title = Annotated[str, Field(min_length=1, max_length=TITLE_MAX_LENGTH)]


class UploadFields(ApiModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # Blank means "use the file name".
    title: Annotated[str, Field(max_length=TITLE_MAX_LENGTH)] | None = None
    visibility: DocumentVisibility = DocumentVisibility.STAFF


class UpdateDocumentRequest(ApiModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: Title | None = None
    visibility: DocumentVisibility | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_nulls(cls, data: Any) -> Any:
        # Both fields are required on the document: null cannot mean "clear".
        if isinstance(data, dict):
            for key in ("title", "visibility"):
                if key in data and data[key] is None:
                    raise ValueError(f"{key} must not be null")
        return data


class DocumentSummaryOut(ApiModel):
    id: uuid.UUID
    title: str
    filename: str
    content_type: DocumentType
    size_bytes: int
    char_count: int
    page_count: int | None
    visibility: DocumentVisibility
    uploaded_by: UserOut | None
    created_at: datetime
    updated_at: datetime
    index_status: IndexStatus
    # Set when indexStatus is FAILED, e.g. LLM_UNAVAILABLE or AI_QUEUE_UNAVAILABLE.
    index_error_code: str | None
    # Chunks of the last successful indexing run.
    chunk_count: int

    @classmethod
    def fields(cls, document: KnowledgeDocument, users: UserDirectory) -> dict[str, Any]:
        return {
            "id": document.id,
            "title": document.title,
            "filename": document.filename,
            "content_type": document.content_type,
            "size_bytes": document.size_bytes,
            "char_count": document.char_count,
            "page_count": document.page_count,
            "visibility": document.visibility,
            "uploaded_by": UserOut.maybe(users.get(document.uploaded_by_id)),
            "created_at": document.created_at,
            "updated_at": document.updated_at,
            "index_status": document.index_status,
            "index_error_code": document.index_error_code,
            "chunk_count": document.chunk_count,
        }

    @classmethod
    def of(cls, document: KnowledgeDocument, users: UserDirectory) -> "DocumentSummaryOut":
        return cls(**cls.fields(document, users))


class DocumentOut(DocumentSummaryOut):
    text: str

    @classmethod
    def of(cls, document: KnowledgeDocument, users: UserDirectory) -> "DocumentOut":
        return cls(**cls.fields(document, users), text=document.text)


class DocumentPage(ApiModel):
    items: list[DocumentSummaryOut]
    total: int
    page: int
    page_size: int


def _validation_error(field: str, message: str) -> RequestValidationError:
    return RequestValidationError([{"loc": ("body", field), "msg": message, "type": "value_error"}])


def _check_content_length(request: Request) -> None:
    """Refuse oversized uploads before reading the body (the server enforces the
    declared length, so the body cannot be longer)."""
    declared = request.headers.get("content-length")
    if declared is None:
        raise AppError(411, "LENGTH_REQUIRED", "Uploads need a Content-Length header.")
    try:
        length = int(declared)
    except ValueError:
        raise AppError(400, "BAD_REQUEST", "The Content-Length header is invalid.") from None
    if length > MAX_UPLOAD_REQUEST_BYTES:
        raise file_too_large()


def _upload_fields(form: FormData) -> UploadFields:
    unknown = sorted(set(form.keys()) - FORM_FIELDS)
    if unknown:
        raise _validation_error(unknown[0], "Unknown field.")
    values: dict[str, str] = {}
    for key in ("title", "visibility"):
        value = form.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise _validation_error(key, "Must be a text field.")
        values[key] = value
    try:
        return UploadFields.model_validate(values)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**error, "loc": ("body", *error["loc"])} for error in exc.errors()]
        ) from None


async def _queue_index(
    dispatcher: IndexDispatcher, events: Events, document: KnowledgeDocument, request_id: str | None
) -> bool:
    """Queue indexing (row already committed), then tell listeners the state:
    PENDING, or FAILED when it could not be queued."""
    queued = await dispatcher.dispatch(document.index_job_id, request_id=request_id)
    await events.publish_now(
        realtime_events.knowledge_document_changed(
            document.organization_id,
            document.id,
            index_status=(IndexStatus.PENDING if queued else IndexStatus.FAILED).value,
            visible_to_everyone=document.visibility is DocumentVisibility.EVERYONE,
        )
    )
    return queued


async def _users(session: AsyncSession, *documents: KnowledgeDocument) -> UserDirectory:
    return await UserRepository(session).directory(d.uploaded_by_id for d in documents)


@router.post(
    "/knowledge/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {
                            "file": {"type": "string", "format": "binary"},
                            "title": {"type": "string", "maxLength": TITLE_MAX_LENGTH},
                            "visibility": {
                                "type": "string",
                                "enum": [v.value for v in DocumentVisibility],
                                "default": DocumentVisibility.STAFF.value,
                            },
                        },
                    }
                }
            },
        }
    },
)
async def upload_document(
    request: Request,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_MANAGE))],
    session: DbSession,
    dispatcher: IndexDispatcherDep,
    background: BackgroundTasks,
    events: EventsDep,
) -> DocumentOut:
    """Multipart upload of one .txt, .md or .pdf file (at most 10 MB). The text is
    extracted now; the original file is not kept. Visibility defaults to STAFF.

    The form is parsed here, after the permission check, with tight limits.
    Indexing is queued after the commit (as a background task, after the
    response); if queuing fails the document is kept with indexStatus FAILED.
    """
    _check_content_length(request)
    async with request.form(max_files=1, max_fields=2, max_part_size=4096) as form:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise _validation_error("file", "A file is required.")
        fields = _upload_fields(form)
        data = await upload.read(MAX_FILE_BYTES + 1)
        filename = upload.filename or ""
    if len(data) > MAX_FILE_BYTES:
        raise file_too_large()
    # PDF parsing is CPU-bound: keep it off the event loop.
    extracted = await to_thread.run_sync(extract_document, filename, data)
    document = await service.upload_document(
        session,
        tenant.audit,
        tenant.organization_id,
        extracted,
        title=fields.title or None,
        visibility=fields.visibility,
    )
    out = DocumentOut.of(document, await _users(session, document))
    background.add_task(_queue_index, dispatcher, events, document, tenant.request_id)
    return out


@router.get("/knowledge/documents", response_model=DocumentPage)
async def list_documents(
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_READ))],
    session: DbSession,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> DocumentPage:
    """Newest first, without the text."""
    documents, total = await KnowledgeDocumentRepository(session).page(
        tenant.organization_id,
        visible_visibilities(tenant.can(Permission.KNOWLEDGE_READ_ALL)),
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    users = await _users(session, *documents)
    return DocumentPage(
        items=[DocumentSummaryOut.of(d, users) for d in documents],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/knowledge/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_READ))],
    session: DbSession,
) -> DocumentOut:
    document = await service.get_document(
        session,
        tenant.organization_id,
        document_id,
        visible_visibilities(tenant.can(Permission.KNOWLEDGE_READ_ALL)),
    )
    return DocumentOut.of(document, await _users(session, document))


@router.patch("/knowledge/documents/{document_id}", response_model=DocumentOut)
async def update_document(
    document_id: uuid.UUID,
    body: UpdateDocumentRequest,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_MANAGE))],
    session: DbSession,
    events: EventsDep,
) -> DocumentOut:
    document, previous_visibility = await service.update_document(
        session,
        tenant.audit,
        tenant.organization_id,
        document_id,
        title=body.title,
        visibility=body.visibility,
    )
    events.publish(
        realtime.document_changed(
            document,
            was_visible_to_everyone=previous_visibility is DocumentVisibility.EVERYONE,
        )
    )
    return DocumentOut.of(document, await _users(session, document))


@router.delete("/knowledge/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_MANAGE))],
    session: DbSession,
    events: EventsDep,
) -> Response:
    document = await service.delete_document(
        session, tenant.audit, tenant.organization_id, document_id
    )
    events.publish(realtime.document_changed(document, deleted=True))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/knowledge/documents/{document_id}/reindex",
    response_model=DocumentSummaryOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reindex_document(
    document_id: uuid.UUID,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_MANAGE))],
    database: DatabaseDep,
    dispatcher: IndexDispatcherDep,
    events: EventsDep,
) -> DocumentSummaryOut:
    """Chunk and embed the document again (after a failure or a change of
    embedding model); poll GET for indexStatus. 409 INDEX_IN_PROGRESS while a
    recent run is pending or running. Not audited (like requesting an AI
    analysis): it changes no content."""
    async with database.session() as session:
        document = await indexing.request_index(session, tenant.organization_id, document_id)
        out = DocumentSummaryOut.of(document, await _users(session, document))
    if not await _queue_index(dispatcher, events, document, tenant.request_id):
        raise AppError(
            503, "AI_QUEUE_UNAVAILABLE", "Indexing is unavailable right now. Try again later."
        )
    return out


class SearchRequest(ApiModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: Annotated[str, Field(min_length=1, max_length=retrieval.MAX_QUERY_CHARS)]
    limit: Annotated[int, Field(ge=1, le=retrieval.MAX_LIMIT)] = retrieval.DEFAULT_LIMIT


class SearchHitOut(ApiModel):
    document_id: uuid.UUID
    document_title: str
    chunk_index: int
    char_start: int
    char_end: int
    text: str
    score: float


class SearchResultOut(ApiModel):
    items: list[SearchHitOut]


@router.post("/knowledge/search", response_model=SearchResultOut)
async def search_knowledge(
    body: SearchRequest,
    request: Request,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_READ))],
    session: DbSession,
    embedder: EmbedderDep,
) -> SearchResultOut:
    """The chunks most similar to the question, best first, from documents the
    caller may read (employees: EVERYONE documents only) and only those at least
    AI_RETRIEVAL_MIN_SCORE similar; an empty list means nothing relevant. POST
    keeps the question out of URLs. Not audited; logs never contain the text."""
    settings: Settings = request.app.state.settings
    try:
        chunks = await retrieval.retrieve(
            session,
            embedder,
            tenant.organization_id,
            visible_visibilities(tenant.can(Permission.KNOWLEDGE_READ_ALL)),
            body.query,
            limit=body.limit,
            min_score=settings.ai_retrieval_min_score,
            request_id=tenant.request_id,
        )
    except LlmError as error:
        logger.warning(
            "knowledge search failed",
            extra={"errorCode": error.code.value, "requestId": tenant.request_id},
        )
        raise AppError(
            503, "AI_UNAVAILABLE", "Knowledge search is unavailable right now. Try again later."
        ) from None
    return SearchResultOut(
        items=[
            SearchHitOut(
                document_id=c.document_id,
                document_title=c.document_title,
                chunk_index=c.chunk_index,
                char_start=c.char_start,
                char_end=c.char_end,
                text=c.text,
                score=round(c.score, 4),
            )
            for c in chunks
        ]
    )


def ai_failure(error: LlmError, message: str, request_id: str | None) -> AppError:
    """A stable error for a provider failure; the provider's message is only
    reflected in the log as its code."""
    logger.warning(message, extra={"errorCode": error.code.value, "requestId": request_id})
    if error.code is LlmErrorCode.TIMEOUT:
        return AppError(504, "AI_TIMEOUT", "The AI assistant took too long. Try again later.")
    return AppError(503, "AI_UNAVAILABLE", "The AI assistant is unavailable right now.")


class AskRequest(ApiModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: Annotated[str, Field(min_length=1, max_length=retrieval.MAX_QUERY_CHARS)]


class CitationOut(ApiModel):
    """A numbered source of an AI answer or recommendation."""

    number: int
    document_id: uuid.UUID
    document_title: str
    chunk_index: int
    char_start: int
    char_end: int
    # The retrieved chunk text, verbatim (a fact from the document, not AI text).
    excerpt: str

    @classmethod
    def of(cls, citation: answering.Citation) -> "CitationOut":
        chunk = citation.chunk
        return cls(
            number=citation.number,
            document_id=chunk.document_id,
            document_title=chunk.document_title,
            chunk_index=chunk.chunk_index,
            char_start=chunk.char_start,
            char_end=chunk.char_end,
            excerpt=chunk.text,
        )


class AskResponse(ApiModel):
    status: answering.AnswerStatus
    answer: str
    # True only for model-written text (ANSWERED); fixed answers are false.
    ai_generated: bool
    provider: str | None
    model: str | None
    citations: list[CitationOut]


@router.post("/knowledge/ask", response_model=AskResponse)
async def ask_knowledge(
    body: AskRequest,
    request: Request,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_READ))],
    session: DbSession,
    embedder: EmbedderDep,
    llm: LlmDep,
) -> AskResponse:
    """Answer from the knowledge base the caller may read, with numbered citations
    that each map to a retrieved chunk. NOT_FOUND (nothing relevant, no LLM call)
    and NOT_SUPPORTED (sources do not answer it) return fixed text. Synchronous;
    the question and answer are not stored, audited or logged."""
    settings: Settings = request.app.state.settings
    started = time.perf_counter()
    try:
        chunks = await retrieval.retrieve(
            session,
            embedder,
            tenant.organization_id,
            visible_visibilities(tenant.can(Permission.KNOWLEDGE_READ_ALL)),
            body.question,
            min_score=settings.ai_retrieval_min_score,
            request_id=tenant.request_id,
        )
    except LlmError as error:
        raise ai_failure(error, "knowledge answer failed", tenant.request_id) from None
    # End the transaction (and free the connection) before the slow model call;
    # nothing below touches the database.
    await session.commit()
    try:
        result = await answering.answer_question(
            llm, body.question, chunks, request_id=tenant.request_id
        )
    except LlmError as error:
        raise ai_failure(error, "knowledge answer failed", tenant.request_id) from None
    logger.info(
        "knowledge answer completed",
        extra={
            "organizationId": str(tenant.organization_id),
            "status": result.status.value,
            "questionChars": len(body.question),
            "sources": len(chunks),
            "citations": len(result.citations),
            "model": result.model,
            "durationMs": round((time.perf_counter() - started) * 1000),
            "requestId": tenant.request_id,
        },
    )
    return AskResponse(
        status=result.status,
        answer=result.text,
        ai_generated=result.ai_generated,
        provider=result.provider,
        model=result.model,
        citations=[CitationOut.of(c) for c in result.citations],
    )
