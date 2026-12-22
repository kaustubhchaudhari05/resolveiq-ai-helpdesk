"""Ticket and comment tables: constraints, defaults and cascades in PostgreSQL."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.database import Database
from app.modules.organizations.models import Organization
from app.modules.tickets.enums import TicketCategory, TicketPriority, TicketStatus
from app.modules.tickets.models import Ticket, TicketComment
from app.modules.users.models import User

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


class World:
    """Two organizations and two users, committed."""

    def __init__(self) -> None:
        self.acme = Organization(name="Acme", slug="acme")
        self.globex = Organization(name="Globex", slug="globex")
        self.alice = User(keycloak_subject=str(uuid.uuid4()), username="alice")
        self.sam = User(keycloak_subject=str(uuid.uuid4()), username="sam")


async def add(url: str, *rows: object) -> None:
    database = Database(url)
    try:
        async with database.session() as session:
            for row in rows:
                session.add(row)
                await session.flush()
    finally:
        await database.close()


async def execute(url: str, sql: str, **params: Any) -> None:
    # Raw SQL: the ORM column types would refuse invalid values before the database.
    database = Database(url)
    try:
        async with database.session() as session:
            await session.execute(text(sql), params)
    finally:
        await database.close()


@pytest.fixture
async def world(migrated_database_url: str) -> World:
    world = World()
    await add(migrated_database_url, world.acme, world.globex, world.alice, world.sam)
    return world


def ticket(world: World, number: int = 1, **overrides: Any) -> Ticket:
    values: dict[str, Any] = {
        "organization_id": world.acme.id,
        "number": number,
        "requester_id": world.alice.id,
        "title": "Laptop does not start",
        "description": "Black screen after the update.",
        "first_response_due_at": datetime.now(UTC),
        "resolution_due_at": datetime.now(UTC),
    }
    values.update(overrides)
    return Ticket(**values)


def comment(world: World, ticket_row: Ticket, **overrides: Any) -> TicketComment:
    values: dict[str, Any] = {
        "organization_id": ticket_row.organization_id,
        "ticket_id": ticket_row.id,
        "author_id": world.sam.id,
        "body": "Looking into it.",
    }
    values.update(overrides)
    return TicketComment(**values)


async def load(url: str, model: type[Any], row_id: uuid.UUID) -> Any:
    database = Database(url)
    try:
        async with database.session() as session:
            return await session.scalar(select(model).where(model.id == row_id))
    finally:
        await database.close()


# --- defaults ------------------------------------------------------------------


async def test_server_defaults(migrated_database_url: str, world: World) -> None:
    ticket_id = uuid.uuid4()
    await execute(
        migrated_database_url,
        "INSERT INTO tickets (id, organization_id, number, requester_id, title, description, "
        "first_response_due_at, resolution_due_at) "
        "VALUES (:id, :org, 1, :requester, 'Title', 'Description', now(), now())",
        id=ticket_id,
        org=world.acme.id,
        requester=world.alice.id,
    )
    await execute(
        migrated_database_url,
        "INSERT INTO ticket_comments (organization_id, ticket_id, author_id, body) "
        "VALUES (:org, :ticket, :author, 'Hi')",
        org=world.acme.id,
        ticket=ticket_id,
        author=world.sam.id,
    )

    row = await load(migrated_database_url, Ticket, ticket_id)
    assert row.priority is TicketPriority.MEDIUM
    assert row.status is TicketStatus.OPEN
    assert row.category is None
    assert row.assignee_id is None
    assert row.resolved_at is None
    assert row.closed_at is None
    assert row.created_at.tzinfo is not None

    database = Database(migrated_database_url)
    try:
        async with database.session() as session:
            note = await session.scalar(select(TicketComment))
            assert note is not None
            assert note.is_internal is False
    finally:
        await database.close()


async def test_every_enum_value_is_accepted(migrated_database_url: str, world: World) -> None:
    values: list[dict[str, Any]] = [
        *({"status": status} for status in TicketStatus),
        *({"priority": priority} for priority in TicketPriority),
        *({"category": category} for category in TicketCategory),
    ]
    rows = [ticket(world, number, **value) for number, value in enumerate(values, start=1)]
    await add(migrated_database_url, *rows)


# --- numbering -----------------------------------------------------------------


async def test_number_is_unique_per_organization(migrated_database_url: str, world: World) -> None:
    await add(
        migrated_database_url,
        ticket(world, 1),
        ticket(world, 1, organization_id=world.globex.id),
    )
    with pytest.raises(IntegrityError, match="uq_tickets_organization_id_number"):
        await add(migrated_database_url, ticket(world, 1))


@pytest.mark.parametrize("number", [0, -1])
async def test_number_must_be_positive(
    migrated_database_url: str, world: World, number: int
) -> None:
    with pytest.raises(IntegrityError, match="number_positive"):
        await add(migrated_database_url, ticket(world, number))


# --- text lengths --------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "constraint"),
    [
        ("title", "", "title_length"),
        ("title", "   ", "title_length"),
        ("title", "x" * 201, "title_length"),
        ("description", " ", "description_length"),
        ("description", "x" * 10_001, "description_length"),
        ("affected_service", "  ", "affected_service_length"),
        ("affected_service", "x" * 201, "affected_service_length"),
    ],
)
async def test_text_lengths_are_enforced(
    migrated_database_url: str, world: World, field: str, value: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        overrides: dict[str, Any] = {field: value}
        await add(migrated_database_url, ticket(world, **overrides))


async def test_maximum_lengths_are_accepted(migrated_database_url: str, world: World) -> None:
    await add(
        migrated_database_url,
        ticket(world, title="x" * 200, description="x" * 10_000, affected_service="x" * 200),
    )


@pytest.mark.parametrize("body", ["", "  ", "x" * 10_001])
async def test_comment_body_length_is_enforced(
    migrated_database_url: str, world: World, body: str
) -> None:
    row = ticket(world)
    await add(migrated_database_url, row)
    with pytest.raises(IntegrityError, match="body_length"):
        await add(migrated_database_url, comment(world, row, body=body))


# --- constrained values ----------------------------------------------------------


INSERT_WITH_UNKNOWN = {
    "status": "INSERT INTO tickets (organization_id, number, requester_id, title, description, "
    "status, first_response_due_at, resolution_due_at) "
    "VALUES (:org, 1, :requester, 'Title', 'Description', 'URGENT', now(), now())",
    "priority": "INSERT INTO tickets (organization_id, number, requester_id, title, description, "
    "priority, first_response_due_at, resolution_due_at) "
    "VALUES (:org, 1, :requester, 'Title', 'Description', 'URGENT', now(), now())",
    "category": "INSERT INTO tickets (organization_id, number, requester_id, title, description, "
    "category, first_response_due_at, resolution_due_at) "
    "VALUES (:org, 1, :requester, 'Title', 'Description', 'URGENT', now(), now())",
}


@pytest.mark.parametrize("column", sorted(INSERT_WITH_UNKNOWN))
async def test_unknown_values_are_rejected(
    migrated_database_url: str, world: World, column: str
) -> None:
    with pytest.raises(IntegrityError, match=f"{column}_valid"):
        await execute(
            migrated_database_url,
            INSERT_WITH_UNKNOWN[column],
            org=world.acme.id,
            requester=world.alice.id,
        )


# --- tenant consistency ----------------------------------------------------------


async def test_comment_organization_must_match_its_ticket(
    migrated_database_url: str, world: World
) -> None:
    row = ticket(world)
    await add(migrated_database_url, row)
    with pytest.raises(IntegrityError, match="fk_ticket_comments_ticket_id_tickets"):
        await add(migrated_database_url, comment(world, row, organization_id=world.globex.id))


# --- deletes -----------------------------------------------------------------------


async def delete_rows(url: str, model: type[Any], row_id: uuid.UUID) -> None:
    database = Database(url)
    try:
        async with database.session() as session:
            await session.execute(delete(model).where(model.id == row_id))
    finally:
        await database.close()


async def test_deleting_organization_removes_its_tickets_and_comments(
    migrated_database_url: str, world: World
) -> None:
    acme_ticket = ticket(world)
    globex_ticket = ticket(world, organization_id=world.globex.id)
    await add(migrated_database_url, acme_ticket, globex_ticket)
    acme_comment = comment(world, acme_ticket)
    await add(migrated_database_url, acme_comment)

    await delete_rows(migrated_database_url, Organization, world.acme.id)

    assert await load(migrated_database_url, Ticket, acme_ticket.id) is None
    assert await load(migrated_database_url, TicketComment, acme_comment.id) is None
    assert await load(migrated_database_url, Ticket, globex_ticket.id) is not None


async def test_deleting_ticket_removes_its_comments(
    migrated_database_url: str, world: World
) -> None:
    row = ticket(world)
    await add(migrated_database_url, row)
    note = comment(world, row, is_internal=True)
    await add(migrated_database_url, note)

    await delete_rows(migrated_database_url, Ticket, row.id)

    assert await load(migrated_database_url, TicketComment, note.id) is None


async def test_requester_cannot_be_deleted(migrated_database_url: str, world: World) -> None:
    await add(migrated_database_url, ticket(world))
    with pytest.raises(IntegrityError, match="fk_tickets_requester_id_users"):
        await delete_rows(migrated_database_url, User, world.alice.id)


async def test_comment_author_cannot_be_deleted(migrated_database_url: str, world: World) -> None:
    row = ticket(world, requester_id=world.alice.id)
    await add(migrated_database_url, row)
    await add(migrated_database_url, comment(world, row, author_id=world.sam.id))
    with pytest.raises(IntegrityError, match="fk_ticket_comments_author_id_users"):
        await delete_rows(migrated_database_url, User, world.sam.id)


async def test_deleting_assignee_unassigns_the_ticket(
    migrated_database_url: str, world: World
) -> None:
    row = ticket(world, assignee_id=world.sam.id)
    await add(migrated_database_url, row)

    await delete_rows(migrated_database_url, User, world.sam.id)

    reloaded = await load(migrated_database_url, Ticket, row.id)
    assert reloaded.assignee_id is None
