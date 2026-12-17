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


ROLE_PERMISSIONS: dict[OrgRole, frozenset[Permission]] = {
    OrgRole.ORG_ADMIN: frozenset(Permission),
    OrgRole.SUPPORT_AGENT: frozenset({Permission.ORGANIZATION_READ, Permission.MEMBERSHIP_READ}),
    OrgRole.EMPLOYEE: frozenset({Permission.ORGANIZATION_READ}),
}


def role_has_permission(role: OrgRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
