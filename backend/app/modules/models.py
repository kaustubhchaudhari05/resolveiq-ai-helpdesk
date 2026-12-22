"""Imports every ORM model so `Base.metadata` is complete (used by Alembic)."""

from app.modules.ai.models import TicketAiAnalysis
from app.modules.audit.models import AuditEvent
from app.modules.incidents.models import Incident
from app.modules.knowledge.models import KnowledgeChunk, KnowledgeDocument
from app.modules.notifications.models import Notification
from app.modules.organizations.models import Membership, Organization
from app.modules.tickets.models import Ticket, TicketComment
from app.modules.users.models import User

__all__ = [
    "AuditEvent",
    "Incident",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "Membership",
    "Notification",
    "Organization",
    "Ticket",
    "TicketAiAnalysis",
    "TicketComment",
    "User",
]
