"""Roles and permissions.

Permissions are named by resource and action. Code checks permissions, not role
names, so changing what a role may do means changing only ROLE_PERMISSIONS.
Organization roles come from the membership row; SUPER_ADMIN comes from Keycloak.
"""

from enum import StrEnum


class OrgRole(StrEnum):
    ORG_ADMIN = "ORG_ADMIN"
    SUPPORT_AGENT = "SUPPORT_AGENT"
    EMPLOYEE = "EMPLOYEE"


class Permission(StrEnum):
    ORGANIZATION_READ = "organization:read"
    ORGANIZATION_UPDATE = "organization:update"
    MEMBERSHIP_READ = "membership:read"
    MEMBERSHIP_MANAGE = "membership:manage"
    TICKET_CREATE = "ticket:create"
    # See every ticket of the organization (others see only their own).
    TICKET_READ_ALL = "ticket:read_all"
    # Edit any ticket's fields, assign it and change its status as staff.
    TICKET_MANAGE = "ticket:manage"
    # Write and read internal (staff-only) comments.
    COMMENT_INTERNAL = "comment:internal"
    # Read the organization's audit log.
    AUDIT_READ = "audit:read"
    # Read AI analyses of tickets (suggestions for support staff).
    AI_READ = "ai:read"
    # Ask for a new AI analysis of a ticket.
    AI_REQUEST = "ai:request"
    # Apply an AI analysis's suggestions to the ticket (audited).
    AI_APPLY = "ai:apply"
    # Read knowledge documents visible to everyone in the organization.
    KNOWLEDGE_READ = "knowledge:read"
    # Also read staff-only knowledge documents.
    KNOWLEDGE_READ_ALL = "knowledge:read_all"
    # Upload, edit and delete knowledge documents (audited).
    KNOWLEDGE_MANAGE = "knowledge:manage"
    # Read incidents (staff; requesters see only the note on their ticket).
    INCIDENT_READ = "incident:read"
    # Create and change incidents and link tickets to them (audited).
    INCIDENT_MANAGE = "incident:manage"


ROLE_PERMISSIONS: dict[OrgRole, frozenset[Permission]] = {
    OrgRole.ORG_ADMIN: frozenset(Permission),
    OrgRole.SUPPORT_AGENT: frozenset(
        {
            Permission.ORGANIZATION_READ,
            Permission.MEMBERSHIP_READ,
            Permission.TICKET_CREATE,
            Permission.TICKET_READ_ALL,
            Permission.TICKET_MANAGE,
            Permission.COMMENT_INTERNAL,
            Permission.AI_READ,
            Permission.AI_REQUEST,
            Permission.AI_APPLY,
            Permission.KNOWLEDGE_READ,
            Permission.KNOWLEDGE_READ_ALL,
            Permission.KNOWLEDGE_MANAGE,
            Permission.INCIDENT_READ,
            Permission.INCIDENT_MANAGE,
        }
    ),
    OrgRole.EMPLOYEE: frozenset(
        {Permission.ORGANIZATION_READ, Permission.TICKET_CREATE, Permission.KNOWLEDGE_READ}
    ),
}


def role_has_permission(role: OrgRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
