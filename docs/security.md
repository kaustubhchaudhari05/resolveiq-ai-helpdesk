# Tenant isolation and authorization

ResolveIQ is multi-tenant: each organization's data is visible only to its
members. This document describes how a request is authenticated, how its
organization is chosen, and what each role may do.

## 1. Authentication (who is calling)

Every endpoint except `GET /api/v1/health` needs
`Authorization: Bearer <access token>` from Keycloak. The backend checks the
token's signature, issuer, audience and expiry
(see [keycloak-setup.md](keycloak-setup.md)).

| Situation | Response |
|---|---|
| No or non-Bearer `Authorization` header | `401 UNAUTHENTICATED` |
| Invalid, expired or wrong-audience token | `401 INVALID_TOKEN` |
| Keycloak unreachable and no signing keys cached | `503 AUTH_UNAVAILABLE` |

On the first authenticated request the backend creates a `users` row for the
token's subject (`sub`). Later requests update the stored username and email
only when Keycloak's values have changed.

The token proves identity only. The only role read from it is the
platform-wide `SUPER_ADMIN` realm role.

## 2. Organization (which tenant)

Tenant-scoped endpoints (`/api/v1/organization...`) act on the organization
named in the `X-Organization-Id` header. The value is never trusted on its own:
the caller's membership is checked on every request.

| Situation | Response |
|---|---|
| Header missing or empty | `400 ORGANIZATION_REQUIRED` |
| Header is not a UUID | `400 INVALID_ORGANIZATION_ID` |
| Caller is not a member, or the organization does not exist | `403 FORBIDDEN` |

A nonexistent organization and someone else's organization give the same
response, so organization ids reveal nothing.

Authentication is checked first, so a request with no token gets `401`
whatever its header says.

`SUPER_ADMIN` has **no** exception: reading an organization's data needs a
membership, like anyone else (least privilege).

Inside a tenant-scoped request, every query is constrained by the
organization id from the validated context. Records are never looked up by id
alone: a membership id from another organization is `404`, as if it did not
exist.

The database backs this up where it can. Every tenant-owned table has a
non-null `organization_id`. Child rows repeat it and reference their parent
through a composite foreign key: `ticket_comments (ticket_id,
organization_id)` → `tickets (id, organization_id)`. So a comment can never
belong to a different organization than its ticket, even through a bug in the
application code.

## 3. Roles and permissions

An organization role lives on the membership row (one role per user per
organization), not in Keycloak. Code checks permissions (resource:action),
never role names. The mapping is in `backend/app/core/permissions.py`.

| Permission | ORG_ADMIN | SUPPORT_AGENT | EMPLOYEE |
|---|---|---|---|
| `organization:read` | ✓ | ✓ | ✓ |
| `organization:update` | ✓ | | |
| `membership:read` | ✓ | ✓ | |
| `membership:manage` | ✓ | | |
| `ticket:create` | ✓ | ✓ | ✓ |
| `ticket:read_all` | ✓ | ✓ | |
| `ticket:manage` | ✓ | ✓ | |
| `comment:internal` | ✓ | ✓ | |

A missing permission returns `403 FORBIDDEN`. Creating an organization is a
platform action that requires `SUPER_ADMIN`.

## 4. Organization endpoints

| Endpoint | Requires | Notes |
|---|---|---|
| `POST /organizations` `{name, slug, adminEmail}` | `SUPER_ADMIN` | `201`; the user with `adminEmail` becomes the first `ORG_ADMIN`; `409 SLUG_TAKEN`; `404 USER_NOT_FOUND` |
| `GET /organization` | `organization:read` | |
| `PATCH /organization` `{name}` | `organization:update` | |
| `GET /organization/members?page&pageSize` | `membership:read` | `pageSize` 1–100, default 20; ordered by username |
| `POST /organization/members` `{email, role}` | `membership:manage` | `201`; `404 USER_NOT_FOUND`; `409 ALREADY_MEMBER` |
| `PATCH /organization/members/{membershipId}` `{role}` | `membership:manage` | `409 LAST_ORG_ADMIN` |
| `DELETE /organization/members/{membershipId}` | `membership:manage` | `204`; `409 LAST_ORG_ADMIN` |

- Names must be 1–200 characters after trimming. Slugs are lowercase
  letters, digits and hyphens, 2–63 characters, and must not start or end
  with a hyphen. Unknown request fields are rejected with `422`.
- Users are found by email, compared case-insensitively. The user must have
  signed in at least once so that their row exists. Trade-off accepted: an
  `ORG_ADMIN` can learn whether an email has an account.
- An organization always keeps at least one `ORG_ADMIN`. Admin changes lock
  the organization row, so two admins cannot step down at the same moment.

## 5. Ticket endpoints

Tickets are addressed by their per-organization number (`/tickets/42`) inside
the organization from the header.

**Who sees what.** Anyone with `ticket:read_all` (staff) sees every ticket of
the organization. Everyone else sees only tickets they requested. The list is
filtered in the query, and a ticket you can't see is `404 TICKET_NOT_FOUND`,
the same as one that doesn't exist. Internal comments are left out unless you
have `comment:internal`.

| Endpoint | Rules |
|---|---|
| `POST /tickets` `{title, description, category?, affectedService?, priority?}` | `ticket:create`. The caller becomes the requester. Only staff may set `priority` (`403`); the default is `MEDIUM`. The number is the organization's highest number plus 1, assigned while the organization row is locked. |
| `GET /tickets` | Accepts `page`, `pageSize` (1–100) and `sort` (`createdAt`, `updatedAt`, `priority`, `number`; prefix `-` for descending; default `-createdAt`). Filters: `status`, `priority` and `category` (each repeatable), `assignee` (`me`, `none` or a user id) and `requester=me`. Filters can't widen what a non-staff user sees. |
| `GET /tickets/{number}` | Includes `availableTransitions` for the caller. |
| `PATCH /tickets/{number}` | Changes fields, assignee and status in one go, with the ticket row locked. `category`, `affectedService`, `priority` and `assigneeId` need `ticket:manage`. The requester may change `title`/`description` only while the ticket is OPEN (`409 TICKET_NOT_EDITABLE`). A CLOSED ticket only accepts a status request, which is rejected. The assignee must be a member of this organization with `ticket:manage` (`422 INVALID_ASSIGNEE`). A ticket left IN_PROGRESS must have an assignee (`409 ASSIGNEE_REQUIRED`). |
| `GET /tickets/{number}/comments` | Accepts `page` and `pageSize`. Oldest first. |
| `POST /tickets/{number}/comments` `{body, isInternal?}` | `isInternal` needs `comment:internal` (`403`). A CLOSED ticket returns `409 TICKET_CLOSED`. A public reply by the requester to a WAITING_FOR_EMPLOYEE ticket moves it to IN_PROGRESS, or to OPEN if it is unassigned. |

## 6. Ticket status changes

Status rules live in `backend/app/modules/tickets/workflow.py`, which is pure
code with no database and no role names. The caller passes the actor:
**staff** (allowed to work on any ticket of the organization) or the ticket's
**requester**.

| From | To | Staff | Requester |
|---|---|---|---|
| OPEN | IN_PROGRESS, WAITING_FOR_EMPLOYEE, RESOLVED | yes | no |
| OPEN | CLOSED (withdraw) | yes | yes |
| IN_PROGRESS | OPEN, WAITING_FOR_EMPLOYEE, RESOLVED | yes | no |
| WAITING_FOR_EMPLOYEE | IN_PROGRESS ("I replied") | yes | yes |
| WAITING_FOR_EMPLOYEE | RESOLVED | yes | no |
| RESOLVED | CLOSED (accept), IN_PROGRESS (reopen) | yes | yes |
| CLOSED | (final) | no | no |

- A move that isn't in the table, including a move to the same status, is
  rejected with `409 INVALID_TRANSITION`.
- A move that exists but isn't allowed for the actor is rejected with
  `403 FORBIDDEN`.
- IN_PROGRESS needs an assignee:
  - staff get `409 ASSIGNEE_REQUIRED`;
  - a requester sending an unassigned ticket back to work puts it in the
    OPEN queue instead.
- Timestamps:
  - entering RESOLVED sets `resolved_at`;
  - reopening clears it;
  - entering CLOSED sets `closed_at`.
- AI suggestions never change a ticket's status. Only an authorized person
  does.

## 7. Tests

`backend/tests/integration/test_organizations_api.py` covers:

- users in one organization cannot read or change another's data, including
  through another organization's membership ids;
- the header rules;
- `SUPER_ADMIN` without a membership;
- the permission of every role;
- the last-admin rule.

`test_users_and_memberships.py` covers the database constraints and the
concurrent last-admin case.

`backend/tests/test_ticket_workflow.py` checks every status pair for both actors,
the assignee rule and the timestamps.

`backend/tests/integration/test_tickets_api.py` covers:

- cross-organization isolation;
- employees seeing only their own tickets;
- field permissions per role;
- assignee rules;
- internal notes;
- the reply rule;
- concurrent creates getting distinct numbers.
