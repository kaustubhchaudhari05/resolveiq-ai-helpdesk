import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.modules.knowledge.models import DocumentVisibility, KnowledgeDocument


class KnowledgeDocumentRepository:
    """Every query is constrained by organization_id and, for reads, by the
    visibilities the reader may see."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self,
        organization_id: uuid.UUID,
        document_id: uuid.UUID,
        visibilities: Sequence[DocumentVisibility],
        *,
        for_update: bool = False,
    ) -> KnowledgeDocument | None:
        query = select(KnowledgeDocument).where(
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.visibility.in_(visibilities),
        )
        if for_update:
            query = query.with_for_update()
        return await self._session.scalar(query)

    async def find_by_sha256(
        self, organization_id: uuid.UUID, sha256: str
    ) -> KnowledgeDocument | None:
        return await self._session.scalar(
            select(KnowledgeDocument)
            .options(defer(KnowledgeDocument.text, raiseload=True))
            .where(
                KnowledgeDocument.organization_id == organization_id,
                KnowledgeDocument.sha256 == sha256,
            )
        )

    async def page(
        self,
        organization_id: uuid.UUID,
        visibilities: Sequence[DocumentVisibility],
        *,
        offset: int,
        limit: int,
    ) -> tuple[list[KnowledgeDocument], int]:
        """Newest first; the text is not loaded."""
        conditions = (
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.visibility.in_(visibilities),
        )
        total = await self._session.scalar(select(func.count()).where(*conditions)) or 0
        documents = await self._session.scalars(
            select(KnowledgeDocument)
            .options(defer(KnowledgeDocument.text, raiseload=True))
            .where(*conditions)
            .order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id)
            .offset(offset)
            .limit(limit)
        )
        return list(documents), total
