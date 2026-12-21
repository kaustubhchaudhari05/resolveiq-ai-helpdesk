"""Knowledge documents of the organization named by X-Organization-Id.

Staff (`knowledge:manage`) upload, edit and delete. Every member may read
(`knowledge:read`); without `knowledge:read_all` only EVERYONE documents exist
for them: hidden documents are left out of lists and are 404 when asked for.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from anyio import to_thread
from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import FormData, UploadFile

from app.api.dependencies.database import DbSession
from app.api.dependencies.tenancy import TenantContext, require
from app.api.schemas import ApiModel, UserOut
from app.core.errors import AppError
from app.core.permissions import Permission
from app.modules.knowledge import service
from app.modules.knowledge.extraction import (
    MAX_FILE_BYTES,
    TITLE_MAX_LENGTH,
    DocumentType,
    extract_document,
    file_too_large,
)
from app.modules.knowledge.models import (
    DocumentVisibility,
    KnowledgeDocument,
    visible_visibilities,
)
from app.modules.knowledge.repository import KnowledgeDocumentRepository
from app.modules.users.repository import UserDirectory, UserRepository

router = APIRouter(tags=["knowledge"])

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
) -> DocumentOut:
    """Multipart upload of one .txt, .md or .pdf file (at most 10 MB). The text is
    extracted now; the original file is not kept. Visibility defaults to STAFF.

    The form is parsed here, after the permission check, with tight limits.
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
    return DocumentOut.of(document, await _users(session, document))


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
) -> DocumentOut:
    document = await service.update_document(
        session,
        tenant.audit,
        tenant.organization_id,
        document_id,
        title=body.title,
        visibility=body.visibility,
    )
    return DocumentOut.of(document, await _users(session, document))


@router.delete("/knowledge/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    tenant: Annotated[TenantContext, Depends(require(Permission.KNOWLEDGE_MANAGE))],
    session: DbSession,
) -> Response:
    await service.delete_document(session, tenant.audit, tenant.organization_id, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
