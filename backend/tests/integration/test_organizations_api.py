"""Organization endpoints, tenant scoping and cross-tenant isolation (test database).

Setup per test: super creates Acme (admin alice) and Globex (admin oscar);
alice adds sam (SUPPORT_AGENT) and emma (EMPLOYEE) to Acme.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from app.main import create_app
from tests.auth_helpers import make_token, make_validator
from tests.conftest import FakeDependency, make_settings

pytestmark = pytest.mark.integration

USERS = {
    "super": "00000000-0000-0000-0000-00000000000a",
    "alice": "00000000-0000-0000-0000-000000000001",
    "sam": "00000000-0000-0000-0000-000000000002",
    "emma": "00000000-0000-0000-0000-000000000003",
    "oscar": "00000000-0000-0000-0000-000000000004",
    "nobody": "00000000-0000-0000-0000-000000000005",
}


def token_headers(name: str) -> dict[str, str]:
    roles = ["SUPER_ADMIN"] if name == "super" else []
    token = make_token(
        sub=USERS[name],
        preferred_username=name,
        email=f"{name}@example.test",
        realm_access={"roles": roles},
    )
    return {"Authorization": f"Bearer {token}"}


@dataclass
class Api:
    client: TestClient
    acme: str
    globex: str

    def call(
        self, method: str, path: str, user: str, org: str | None = None, **kwargs: Any
    ) -> Response:
        headers = token_headers(user)
        if org is not None:
            headers["X-Organization-Id"] = org
        return cast(
            Response, self.client.request(method, f"/api/v1{path}", headers=headers, **kwargs)
        )

    def members(self, user: str, org: str) -> dict[str, dict[str, Any]]:
        response = self.call("GET", "/organization/members", user, org)
        assert response.status_code == 200, response.text
        return {m["username"]: m for m in response.json()["items"]}


@pytest.fixture
def api(migrated_database_url: str) -> Iterator[Api]:
    app = create_app(
        make_settings(database_url=migrated_database_url),
        redis=FakeDependency(),
        token_validator=make_validator(),
    )
    with TestClient(app) as client:
        api = Api(client, "", "")
        for name in USERS:  # users exist after their first request
            assert api.call("GET", "/me", name).status_code == 200
        for name, slug, admin in (("Acme", "acme", "alice"), ("Globex", "globex", "oscar")):
            response = api.call(
                "POST",
                "/organizations",
                "super",
                json={"name": name, "slug": slug, "adminEmail": f"{admin}@example.test"},
            )
            assert response.status_code == 201, response.text
            setattr(api, slug, response.json()["id"])
        for name, role in (("sam", "SUPPORT_AGENT"), ("emma", "EMPLOYEE")):
            response = api.call(
                "POST",
                "/organization/members",
                "alice",
                api.acme,
                json={"email": f"{name}@example.test", "role": role},
            )
            assert response.status_code == 201, response.text
        yield api


def error_code(response: Response) -> str:
    return str(response.json()["error"]["code"])


# --- creating organizations ----------------------------------------------------


def test_created_organization_and_first_admin(api: Api) -> None:
    org = api.call("GET", "/organization", "alice", api.acme).json()
    assert {k: org[k] for k in ("id", "name", "slug")} == {
        "id": api.acme,
        "name": "Acme",
        "slug": "acme",
    }
    assert set(org) == {"id", "name", "slug", "createdAt", "updatedAt"}

    memberships = api.call("GET", "/me", "alice").json()["memberships"]
    assert [(m["organizationSlug"], m["role"]) for m in memberships] == [("acme", "ORG_ADMIN")]


@pytest.mark.parametrize("user", ["alice", "emma", "nobody"])
def test_only_super_admin_creates_organizations(api: Api, user: str) -> None:
    response = api.call(
        "POST",
        "/organizations",
        user,
        json={"name": "Mine", "slug": "mine", "adminEmail": f"{user}@example.test"},
    )
    assert response.status_code == 403


def test_slug_must_be_unique(api: Api) -> None:
    response = api.call(
        "POST",
        "/organizations",
        "super",
        json={"name": "Acme 2", "slug": "ACME", "adminEmail": "alice@example.test"},
    )
    assert (response.status_code, error_code(response)) == (409, "SLUG_TAKEN")


def test_admin_email_must_belong_to_a_known_user(api: Api) -> None:
    response = api.call(
        "POST",
        "/organizations",
        "super",
        json={"name": "New", "slug": "new", "adminEmail": "stranger@example.test"},
    )
    assert (response.status_code, error_code(response)) == (404, "USER_NOT_FOUND")


def test_admin_email_is_case_insensitive(api: Api) -> None:
    response = api.call(
        "POST",
        "/organizations",
        "super",
        json={"name": "New", "slug": "new", "adminEmail": " Emma@Example.TEST "},
    )
    assert response.status_code == 201


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "slug": "ok", "adminEmail": "alice@example.test"},
        {"name": "x" * 201, "slug": "ok", "adminEmail": "alice@example.test"},
        {"name": "Ok", "slug": "-bad", "adminEmail": "alice@example.test"},
        {"name": "Ok", "slug": "has space", "adminEmail": "alice@example.test"},
        {"name": "Ok", "slug": "ok", "adminEmail": "not-an-email"},
        {"name": "Ok", "slug": "ok", "adminEmail": "alice@example.test", "id": "x"},
        {"name": "Ok", "slug": "ok"},
    ],
)
def test_create_validation(api: Api, body: dict[str, str]) -> None:
    response = api.call("POST", "/organizations", "super", json=body)
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


# --- tenant header -------------------------------------------------------------


def test_authentication_comes_before_the_header(api: Api) -> None:
    response = api.client.get("/api/v1/organization")
    assert response.status_code == 401


def test_header_is_required(api: Api) -> None:
    response = api.call("GET", "/organization", "alice")
    assert (response.status_code, error_code(response)) == (400, "ORGANIZATION_REQUIRED")


@pytest.mark.parametrize("value", ["acme", "123", "  ", "' OR 1=1 --"])
def test_header_must_be_a_uuid(api: Api, value: str) -> None:
    response = api.call("GET", "/organization", "alice", value)
    assert response.status_code == 400
    assert error_code(response) in {"INVALID_ORGANIZATION_ID", "ORGANIZATION_REQUIRED"}


def test_unknown_organization_looks_like_any_other_forbidden_one(api: Api) -> None:
    unknown = api.call("GET", "/organization", "alice", "11111111-2222-3333-4444-555555555555")
    other = api.call("GET", "/organization", "alice", api.globex)

    assert unknown.status_code == other.status_code == 403
    assert unknown.json()["error"] == other.json()["error"]


def test_super_admin_needs_a_membership(api: Api) -> None:
    response = api.call("GET", "/organization", "super", api.acme)
    assert response.status_code == 403


# --- cross-tenant isolation ----------------------------------------------------

TENANT_ENDPOINTS = [
    ("GET", "/organization", None),
    ("PATCH", "/organization", {"name": "Taken over"}),
    ("GET", "/organization/members", None),
    ("POST", "/organization/members", {"email": "alice@example.test", "role": "ORG_ADMIN"}),
]


@pytest.mark.parametrize(("method", "path", "body"), TENANT_ENDPOINTS)
def test_member_of_acme_cannot_use_globex(
    api: Api, method: str, path: str, body: dict[str, str] | None
) -> None:
    response = api.call(method, path, "alice", api.globex, json=body)

    assert response.status_code == 403
    globex = api.call("GET", "/organization", "oscar", api.globex).json()
    assert globex["name"] == "Globex"
    assert set(api.members("oscar", api.globex)) == {"oscar"}


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_membership_ids_of_another_tenant_are_not_found(api: Api, method: str) -> None:
    oscar_membership = api.members("oscar", api.globex)["oscar"]["membershipId"]
    body = {"role": "EMPLOYEE"} if method == "PATCH" else None

    response = api.call(
        method, f"/organization/members/{oscar_membership}", "alice", api.acme, json=body
    )

    assert response.status_code == 404
    assert api.members("oscar", api.globex)["oscar"]["role"] == "ORG_ADMIN"


def test_members_lists_only_this_organization(api: Api) -> None:
    assert set(api.members("alice", api.acme)) == {"alice", "emma", "sam"}
    assert set(api.members("oscar", api.globex)) == {"oscar"}


# --- permissions by role -------------------------------------------------------


@pytest.mark.parametrize(
    ("user", "method", "path", "body", "allowed"),
    [
        ("emma", "GET", "/organization", None, True),
        ("emma", "PATCH", "/organization", {"name": "X"}, False),
        ("emma", "GET", "/organization/members", None, False),
        ("sam", "GET", "/organization/members", None, True),
        ("sam", "PATCH", "/organization", {"name": "X"}, False),
        ("sam", "POST", "/organization/members", {"email": "x@y.z", "role": "EMPLOYEE"}, False),
        ("alice", "PATCH", "/organization", {"name": "Acme Ltd"}, True),
    ],
)
def test_role_permissions(
    api: Api, user: str, method: str, path: str, body: dict[str, str] | None, allowed: bool
) -> None:
    response = api.call(method, path, user, api.acme, json=body)
    if allowed:
        assert response.status_code == 200, response.text
    else:
        assert (response.status_code, error_code(response)) == (403, "FORBIDDEN")


def test_rename_organization(api: Api) -> None:
    before = api.call("GET", "/organization", "alice", api.acme).json()
    response = api.call("PATCH", "/organization", "alice", api.acme, json={"name": " Acme Ltd "})

    assert response.status_code == 200
    assert response.json()["name"] == "Acme Ltd"
    assert response.json()["slug"] == "acme"
    assert response.json()["updatedAt"] > before["updatedAt"]


# --- members -------------------------------------------------------------------


def test_member_pages(api: Api) -> None:
    first = api.call("GET", "/organization/members?pageSize=2", "alice", api.acme).json()
    second = api.call("GET", "/organization/members?page=2&pageSize=2", "alice", api.acme).json()

    assert (first["total"], first["page"], first["pageSize"]) == (3, 1, 2)
    assert [m["username"] for m in first["items"]] == ["alice", "emma"]
    assert [m["username"] for m in second["items"]] == ["sam"]
    assert set(first["items"][0]) == {"membershipId", "userId", "username", "email", "role"}


@pytest.mark.parametrize("query", ["page=0", "pageSize=0", "pageSize=101", "page=x"])
def test_member_page_validation(api: Api, query: str) -> None:
    response = api.call("GET", f"/organization/members?{query}", "alice", api.acme)
    assert response.status_code == 422


def test_add_member_twice_conflicts(api: Api) -> None:
    response = api.call(
        "POST",
        "/organization/members",
        "alice",
        api.acme,
        json={"email": "SAM@example.test", "role": "EMPLOYEE"},
    )
    assert (response.status_code, error_code(response)) == (409, "ALREADY_MEMBER")


def test_add_unknown_member(api: Api) -> None:
    response = api.call(
        "POST",
        "/organization/members",
        "alice",
        api.acme,
        json={"email": "stranger@example.test", "role": "EMPLOYEE"},
    )
    assert (response.status_code, error_code(response)) == (404, "USER_NOT_FOUND")


def test_added_member_sees_the_organization(api: Api) -> None:
    response = api.call(
        "POST",
        "/organization/members",
        "oscar",
        api.globex,
        json={"email": "emma@example.test", "role": "SUPPORT_AGENT"},
    )
    assert response.status_code == 201
    assert response.json()["role"] == "SUPPORT_AGENT"

    slugs = [m["organizationSlug"] for m in api.call("GET", "/me", "emma").json()["memberships"]]
    assert slugs == ["acme", "globex"]
    # Emma's role in Acme is unaffected by her role in Globex.
    assert api.call("GET", "/organization/members", "emma", api.acme).status_code == 403
    assert api.call("GET", "/organization/members", "emma", api.globex).status_code == 200


def test_change_role(api: Api) -> None:
    sam = api.members("alice", api.acme)["sam"]["membershipId"]

    response = api.call(
        "PATCH", f"/organization/members/{sam}", "alice", api.acme, json={"role": "ORG_ADMIN"}
    )

    assert response.status_code == 200
    assert response.json()["role"] == "ORG_ADMIN"
    # Sam can now manage members.
    assert api.call("GET", "/organization", "sam", api.acme).status_code == 200
    assert (
        api.call("PATCH", "/organization", "sam", api.acme, json={"name": "By Sam"}).status_code
        == 200
    )


def test_remove_member(api: Api) -> None:
    emma = api.members("alice", api.acme)["emma"]["membershipId"]

    assert api.call("DELETE", f"/organization/members/{emma}", "alice", api.acme).status_code == 204
    assert api.call("GET", "/organization", "emma", api.acme).status_code == 403
    again = api.call("DELETE", f"/organization/members/{emma}", "alice", api.acme)
    assert again.status_code == 404


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_last_org_admin_cannot_leave(api: Api, method: str) -> None:
    alice = api.members("alice", api.acme)["alice"]["membershipId"]
    body = {"role": "EMPLOYEE"} if method == "PATCH" else None

    response = api.call(method, f"/organization/members/{alice}", "alice", api.acme, json=body)

    assert (response.status_code, error_code(response)) == (409, "LAST_ORG_ADMIN")
    assert api.members("alice", api.acme)["alice"]["role"] == "ORG_ADMIN"


def test_admin_can_step_down_when_another_admin_exists(api: Api) -> None:
    members = api.members("alice", api.acme)
    api.call(
        "PATCH",
        f"/organization/members/{members['sam']['membershipId']}",
        "alice",
        api.acme,
        json={"role": "ORG_ADMIN"},
    )

    response = api.call(
        "PATCH",
        f"/organization/members/{members['alice']['membershipId']}",
        "alice",
        api.acme,
        json={"role": "EMPLOYEE"},
    )

    assert response.status_code == 200
    assert api.call("GET", "/organization/members", "alice", api.acme).status_code == 403


def test_invalid_role_and_membership_id(api: Api) -> None:
    sam = api.members("alice", api.acme)["sam"]["membershipId"]
    bad_role = api.call(
        "PATCH", f"/organization/members/{sam}", "alice", api.acme, json={"role": "SUPER_ADMIN"}
    )
    bad_id = api.call(
        "PATCH", "/organization/members/not-a-uuid", "alice", api.acme, json={"role": "EMPLOYEE"}
    )

    assert bad_role.status_code == 422
    assert bad_id.status_code == 422
