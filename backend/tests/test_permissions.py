import pytest

from app.core.permissions import ROLE_PERMISSIONS, OrgRole, Permission, role_has_permission

# The agreed matrix, spelled out so any change to it is deliberate.
EXPECTED = {
    OrgRole.ORG_ADMIN: {
        Permission.ORGANIZATION_READ,
        Permission.ORGANIZATION_UPDATE,
        Permission.MEMBERSHIP_READ,
        Permission.MEMBERSHIP_MANAGE,
        Permission.TICKET_CREATE,
        Permission.TICKET_READ_ALL,
        Permission.TICKET_MANAGE,
        Permission.COMMENT_INTERNAL,
        Permission.AUDIT_READ,
        Permission.AI_READ,
        Permission.AI_REQUEST,
        Permission.AI_APPLY,
        Permission.KNOWLEDGE_READ,
        Permission.KNOWLEDGE_READ_ALL,
        Permission.KNOWLEDGE_MANAGE,
        Permission.INCIDENT_READ,
        Permission.INCIDENT_MANAGE,
    },
    OrgRole.SUPPORT_AGENT: {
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
    },
    OrgRole.EMPLOYEE: {
        Permission.ORGANIZATION_READ,
        Permission.TICKET_CREATE,
        Permission.KNOWLEDGE_READ,
    },
}


def test_every_role_has_an_entry() -> None:
    assert set(ROLE_PERMISSIONS) == set(OrgRole)


@pytest.mark.parametrize("role", list(OrgRole))
@pytest.mark.parametrize("permission", list(Permission))
def test_permission_matrix(role: OrgRole, permission: Permission) -> None:
    assert role_has_permission(role, permission) == (permission in EXPECTED[role])
