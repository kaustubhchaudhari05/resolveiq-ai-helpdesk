"""Reading audit events. Every query is constrained by organization_id."""

import uuid
from collections.abc import Sequence

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditAction, AuditEvent, AuditTargetType


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def page(
        self,
        organization_id: uuid.UUID,
        *,
        target_type: AuditTargetType | None = None,
        target_id: uuid.UUID | None = None,
        actions: Sequence[AuditAction] = (),
        newest_first: bool = True,
        offset: int,
        limit: int,
    ) -> tuple[list[AuditEvent], int]:
        conditions: list[ColumnElement[bool]] = [AuditEvent.organization_id == organization_id]
        if target_type is not None:
            conditions.append(AuditEvent.target_type == target_type)
        if target_id is not None:
            conditions.append(AuditEvent.target_id == target_id)
        if actions:
            conditions.append(AuditEvent.action.in_(actions))
        total = int(
            await self._session.scalar(
                select(func.count()).select_from(AuditEvent).where(*conditions)
            )
            or 0
        )
        order = (
            (AuditEvent.created_at.desc(), AuditEvent.id.desc())
            if newest_first
            else (AuditEvent.created_at.asc(), AuditEvent.id.asc())
        )
        events = await self._session.scalars(
            select(AuditEvent).where(*conditions).order_by(*order).offset(offset).limit(limit)
        )
        return list(events), total
