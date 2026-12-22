"""Organizations, users and memberships against the PostgreSQL test database."""

import asyncio
import uuid
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.errors import ConflictError
from app.core.permissions import OrgRole
from app.core.security import Principal
from app.infrastructure.database import Database
from app.main import create_app
from app.modules.audit.service import AuditContext
from app.modules.organizations.models import Membership, Organization
from app.modules.organizations.repository import MembershipRepository
from app.modules.organizations.service import change_member_role
from app.modules.realtime.bus import InMemoryEventBus
from app.modules.users.models import User
from app.modules.users.service import sync_user
from tests.auth_helpers import make_token, make_validator
from tests.conftest import FakeDependency, RecordingQueue, make_settings
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.integration

ALICE = "11111111-1111-1111-1111-111111111111"
OSCAR = "22222222-2222-2222-2222-222222222222"


def principal(subject: str = ALICE, **overrides: Any) -> Principal:
    values: dict[str, Any] = {
        "subject": subject,
        "username": "alice.admin",
        "email": "alice@example.test",
        "realm_roles": frozenset(),
    }
    values.update(overrides)
    return Principal(**values)


async def add(url: str, *rows: object) -> None:
    database = Database(url)
    try:
        async with database.session() as session:
            for row in rows:
                session.add(row)
                await session.flush()
    finally:
        await database.close()


async def count_users(url: str) -> int:
    database = Database(url)
    try:
        async with database.session() as session:
            return int(await session.scalar(select(func.count()).select_from(User)) or 0)
    finally:
        await database.close()


def test_models_match_migrations(migrated_database_url: str) -> None:
    # Fails if a model changed without a migration (alembic autogenerate finds a diff).
    command.check(alembic_config(migrated_database_url))


# --- constraints ---------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("slug", ["A", "Acme", "-acme", "acme-", "a", "ac me", "a" * 64])
async def test_invalid_slug_is_rejected(migrated_database_url: str, slug: str) -> None:
    with pytest.raises(IntegrityError, match="slug_format"):
        await add(migrated_database_url, Organization(name="Acme", slug=slug))


@pytest.mark.anyio
@pytest.mark.parametrize("name", ["", "   ", "x" * 201])
async def test_invalid_name_is_rejected(migrated_database_url: str, name: str) -> None:
    with pytest.raises(IntegrityError, match="name_length"):
        await add(migrated_database_url, Organization(name=name, slug="acme"))


@pytest.mark.anyio
async def test_slug_is_unique(migrated_database_url: str) -> None:
    await add(migrated_database_url, Organization(name="Acme", slug="acme"))
    with pytest.raises(IntegrityError, match="uq_organizations_slug"):
        await add(migrated_database_url, Organization(name="Acme 2", slug="acme"))


@pytest.mark.anyio
async def test_one_membership_per_user_and_organization(migrated_database_url: str) -> None:
    org = Organization(name="Acme", slug="acme")
    user = User(keycloak_subject=ALICE)
    await add(migrated_database_url, org, user)
    await add(
        migrated_database_url,
        Membership(organization_id=org.id, user_id=user.id, role=OrgRole.EMPLOYEE),
    )

    with pytest.raises(IntegrityError, match="uq_memberships_organization_id_user_id"):
        await add(
            migrated_database_url,
            Membership(organization_id=org.id, user_id=user.id, role=OrgRole.ORG_ADMIN),
        )


@pytest.mark.anyio
async def test_role_must_be_known(migrated_database_url: str) -> None:
    org = Organization(name="Acme", slug="acme")
    user = User(keycloak_subject=ALICE)
    await add(migrated_database_url, org, user)
    database = Database(migrated_database_url)
    try:
        with pytest.raises(IntegrityError, match="role_valid"):
            async with database.session() as session:
                # Raw SQL: the ORM column type would refuse the value before the database.
                await session.execute(
                    text(
                        "INSERT INTO memberships (organization_id, user_id, role) "
                        "VALUES (:org, :user, 'SUPER_ADMIN')"
                    ),
                    {"org": org.id, "user": user.id},
                )
    finally:
        await database.close()


# --- sync_user -----------------------------------------------------------------


@pytest.mark.anyio
async def test_sync_user_creates_then_reuses(migrated_database_url: str) -> None:
    database = Database(migrated_database_url)
    try:
        async with database.session() as session:
            created = await sync_user(session, principal())
        async with database.session() as session:
            again = await sync_user(session, principal())
    finally:
        await database.close()

    assert again.id == created.id
    assert again.updated_at == created.updated_at  # nothing changed, nothing written
    assert (created.username, created.email) == ("alice.admin", "alice@example.test")
    assert await count_users(migrated_database_url) == 1


@pytest.mark.anyio
async def test_sync_user_updates_changed_profile(migrated_database_url: str) -> None:
    database = Database(migrated_database_url)
    try:
        async with database.session() as session:
            created = await sync_user(session, principal())
        async with database.session() as session:
            updated = await sync_user(session, principal(email="alice@new.example.test"))
    finally:
        await database.close()

    assert updated.id == created.id
    assert updated.email == "alice@new.example.test"
    assert updated.updated_at > created.updated_at


@pytest.mark.anyio
async def test_concurrent_first_requests_create_one_user(migrated_database_url: str) -> None:
    database = Database(migrated_database_url)

    async def first_request() -> uuid.UUID:
        async with database.session() as session:
            return (await sync_user(session, principal())).id

    try:
        ids = await asyncio.gather(*(first_request() for _ in range(5)))
    finally:
        await database.close()

    assert len(set(ids)) == 1
    assert await count_users(migrated_database_url) == 1


# --- GET /api/v1/me ------------------------------------------------------------


def make_client(url: str) -> TestClient:
    app = create_app(
        make_settings(database_url=url),
        redis=FakeDependency(),
        token_validator=make_validator(),
        analysis_queue=RecordingQueue(),
        index_queue=RecordingQueue(),
        event_bus=InMemoryEventBus(),
    )
    return TestClient(app)


def auth(subject: str, **claims: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(sub=subject, **claims)}"}


def test_me_creates_user_on_first_request(migrated_database_url: str) -> None:
    with make_client(migrated_database_url) as client:
        first = client.get("/api/v1/me", headers=auth(ALICE))
        second = client.get("/api/v1/me", headers=auth(ALICE))

    assert first.status_code == 200
    body = first.json()
    assert set(body) == {"id", "username", "email", "isSuperAdmin", "memberships"}
    assert body["username"] == "alice.admin"
    assert body["email"] == "alice.admin@example.test"
    assert body["isSuperAdmin"] is False
    assert body["memberships"] == []
    assert second.json()["id"] == body["id"]
    assert asyncio.run(count_users(migrated_database_url)) == 1


def test_me_lists_only_own_memberships(migrated_database_url: str) -> None:
    acme = Organization(name="Acme", slug="acme")
    beta = Organization(name="Beta Corp", slug="beta-corp")
    globex = Organization(name="Globex", slug="globex")
    alice = User(keycloak_subject=ALICE, username="alice.admin")
    oscar = User(keycloak_subject=OSCAR, username="oscar.other")
    asyncio.run(add(migrated_database_url, acme, beta, globex, alice, oscar))
    asyncio.run(
        add(
            migrated_database_url,
            Membership(organization_id=globex.id, user_id=alice.id, role=OrgRole.EMPLOYEE),
            Membership(organization_id=acme.id, user_id=alice.id, role=OrgRole.ORG_ADMIN),
            Membership(organization_id=beta.id, user_id=oscar.id, role=OrgRole.SUPPORT_AGENT),
        )
    )

    with make_client(migrated_database_url) as client:
        alice_me = client.get("/api/v1/me", headers=auth(ALICE)).json()
        oscar_me = client.get("/api/v1/me", headers=auth(OSCAR, preferred_username="oscar")).json()

    assert alice_me["id"] == str(alice.id)
    assert alice_me["memberships"] == [
        {
            "organizationId": str(acme.id),
            "organizationName": "Acme",
            "organizationSlug": "acme",
            "role": "ORG_ADMIN",
        },
        {
            "organizationId": str(globex.id),
            "organizationName": "Globex",
            "organizationSlug": "globex",
            "role": "EMPLOYEE",
        },
    ]
    assert [m["organizationSlug"] for m in oscar_me["memberships"]] == ["beta-corp"]
    assert oscar_me["username"] == "oscar"  # synced from the token


def test_me_reports_super_admin_from_token(migrated_database_url: str) -> None:
    with make_client(migrated_database_url) as client:
        body = client.get(
            "/api/v1/me", headers=auth(ALICE, realm_access={"roles": ["SUPER_ADMIN"]})
        ).json()

    assert body["isSuperAdmin"] is True


@pytest.mark.anyio
async def test_two_admins_cannot_both_step_down_at_once(migrated_database_url: str) -> None:
    org = Organization(name="Acme", slug="acme")
    alice = User(keycloak_subject=ALICE)
    oscar = User(keycloak_subject=OSCAR)
    await add(migrated_database_url, org, alice, oscar)
    first = Membership(organization_id=org.id, user_id=alice.id, role=OrgRole.ORG_ADMIN)
    second = Membership(organization_id=org.id, user_id=oscar.id, role=OrgRole.ORG_ADMIN)
    await add(migrated_database_url, first, second)
    database = Database(migrated_database_url)

    async def step_down(membership_id: uuid.UUID) -> str:
        try:
            async with database.session() as session:
                await change_member_role(
                    session,
                    AuditContext(actor_id=alice.id),
                    org.id,
                    membership_id,
                    OrgRole.EMPLOYEE,
                )
        except ConflictError as error:
            return error.code
        return "ok"

    try:
        outcomes = await asyncio.gather(step_down(first.id), step_down(second.id))
        async with database.session() as session:
            admins = await MembershipRepository(session).count_role(org.id, OrgRole.ORG_ADMIN)
    finally:
        await database.close()

    assert sorted(outcomes) == ["LAST_ORG_ADMIN", "ok"]
    assert admins == 1
