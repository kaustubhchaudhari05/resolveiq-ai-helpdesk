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
| `audit:read` | ✓ | | |
| `ai:read` | ✓ | ✓ | |
| `ai:request` | ✓ | ✓ | |
| `ai:apply` | ✓ | ✓ | |
| `knowledge:read` | ✓ | ✓ | ✓ |
| `knowledge:read_all` | ✓ | ✓ | |
| `knowledge:manage` | ✓ | ✓ | |
| `incident:read` | ✓ | ✓ | |
| `incident:manage` | ✓ | ✓ | |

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
| `GET`/`POST /tickets/{number}/ai-analysis` | Staff only (`ai:read` / `ai:request`); employees get `403` even on their own ticket. The ticket is looked up within the caller's organization (`404 TICKET_NOT_FOUND` otherwise). The worker loads an analysis's ticket by id *and* organization, and a composite foreign key keeps each analysis in its ticket's organization. See [ai-and-rag.md](ai-and-rag.md#ticket-analysis). |
| `POST /tickets/{number}/ai-analysis/{analysisId}/apply` | Needs `ai:apply` (staff). The analysis must belong to this ticket (`404` for another ticket's or organization's id), be the newest and SUCCEEDED (`409`). Only category, affected service and priority can be applied, through the normal ticket update and its row lock; audited as `ticket.ai_suggestion_applied`. |
| `POST /tickets/{number}/comments` `{body, isInternal?}` | `isInternal` needs `comment:internal` (`403`). A CLOSED ticket returns `409 TICKET_CLOSED`. A public reply by the requester to a WAITING_FOR_EMPLOYEE ticket moves it to IN_PROGRESS, or to OPEN if it is unassigned. |

**In the browser.** The frontend hides controls a role can't use: staff
fields, internal notes, the assignee filter, and the member list (only staff
have `membership:read`). It shows only the status buttons listed in
`availableTransitions`. This is for convenience; the API above enforces every
rule. Ticket and comment text is rendered as plain React text, never as HTML.
Ticket pages are keyed by organization, so after a switch no page shows data
from the previous organization.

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

## 7. Audit log

Security-relevant changes write a row to `audit_events` **in the same
transaction** as the change. A change is never saved without its event, and a
failed change leaves no event.

| Action | Recorded `changes` |
|---|---|
| `organization.created` | `name`, `slug` |
| `organization.renamed` | `name` from → to |
| `membership.added` / `membership.removed` | `userId`, `role` |
| `membership.role_changed` | `userId`, `role` from → to |
| `ticket.created` | `number`, `priority`, `category` |
| `ticket.updated` | `priority` / `category` from → to; title, description and affected service only as `{"changed": true}` |
| `ticket.assignee_changed` | `assigneeId` from → to |
| `ticket.status_changed` | `status` from → to, including the automatic move when a requester replies |
| `ticket.ai_suggestion_applied` | `analysisId`, and `priority` / `category` from → to and affected service as `{"changed": true}` (only fields that changed) |
| `ticket.sla_breached` | `deadline` (`response` or `resolution`), `dueAt`; no actor (written by the scheduled check) |
| `knowledge_document.uploaded` | `title`, `filename`, `contentType`, `sizeBytes`, `sha256`, `visibility` |
| `knowledge_document.updated` | `title` / `visibility` from → to |
| `knowledge_document.deleted` | `title`, `filename`, `sha256`, `visibility` |

- **Contents of each event:** the actor (none for system events), the target (`ticket`, `membership`,
  `organization` or `knowledge_document` plus its id), and the request id that links it to the
  request log.
- **No ticket or document text:** it is confidential and never goes into the
  log.
- **No empty events:** a request that changes nothing writes no event.
- **Insert-only:** a database trigger rejects any `UPDATE` of `audit_events`.
  (Only the downgrade of migration 0006 relabels `ticket.ai_suggestion_applied`
  events as `ticket.updated`, with the trigger off inside that migration's
  transaction, so no events are lost. The downgrade of migration 0007 deletes
  the `knowledge_document` events together with the documents.)
  `DELETE` stays possible so that deleting an organization removes its events
  too (retention).

**Reading the log:**
- `GET /organization/audit-events` needs `audit:read` (ORG_ADMIN). It returns
  the newest events first and accepts `page`, `pageSize`, `targetType` and
  `targetId`. It includes request ids.
- `GET /tickets/{number}/history` is open to anyone who can see the ticket.
  It returns that ticket's created, updated, assignee, status and SLA events,
  oldest first, without request ids.

## 8. Knowledge documents

- Every document belongs to one organization; every query filters by the
  organization from the validated header, and another tenant's document id is
  `404`.
- Each document has a `visibility`: `STAFF` (ORG_ADMIN, SUPPORT_AGENT, via
  `knowledge:read_all`) or `EVERYONE`. Reads filter on it in the query itself,
  so hidden documents are never loaded; a hidden document is `404`, not `403`.
  Retrieval for answers and recommendations applies the same filter.
- Only staff (`knowledge:manage`) upload, edit and delete. Uploaded files are
  untrusted: size is limited before the body is read, the type is decided from
  the content, the original file is not stored, and extracted text is plain data.
- Chunks (`knowledge_chunks`) carry the organization and reference their
  document together with it (composite foreign key), so a chunk cannot belong
  to another tenant than its document; they are deleted with the document.
  Visibility is not copied onto chunks: retrieval joins the document, so a
  visibility change applies immediately.
- The indexing job re-reads the document by its job id inside the database and
  writes results only while the document still holds that id. Re-indexing
  needs `knowledge:manage`; another tenant's document is `404`.
- Search filters inside the SQL query (organization, visibility, embedding
  model), never on results afterwards, so another tenant's or a hidden chunk is
  never even ranked. Search text is not logged.
- Answers (`/knowledge/ask`) send the model only the chunks retrieval let
  through. Retrieved text and the question are untrusted content in tagged
  blocks they cannot close; citations are mapped in code to retrieved chunks
  only, and unsupported answers are replaced by fixed text. Questions and
  answers are neither stored nor logged.
- Ticket recommendations (`/tickets/{number}/recommendations`) are staff only
  (`ai:request`); the ticket is looked up within the caller's organization
  (another tenant's is `404`), its text goes to the model as untrusted
  `<ticket>` content, every returned step must cite a retrieved chunk, and the
  ticket is never changed by it.

## 9. Realtime updates (WebSocket)

`GET /api/v1/ws` pushes "something changed" notices so open pages reload.

- **Authentication.** The access token travels in the first message
  (`{"type": "auth", "token", "organizationId"}`, within 5 s, at most 16 KB),
  never in the URL, so it does not end up in proxy or server logs. It is
  validated exactly like a REST token, and the organization membership is
  checked like the `X-Organization-Id` header. After a token refresh the
  browser sends the new token on the same socket; it must belong to the same
  user and organization. The socket closes when the token expires without a
  replacement (4401).
- **Origin.** A browser's `Origin` must be one of `CORS_ORIGINS` (cross-site
  WebSocket hijacking); the handshake is refused otherwise. Clients without an
  `Origin` still need a valid token.
- **Events carry ids only** (ticket number, document id, status). Pages reload
  the data over REST, so every permission rule stays in the REST endpoints.
  Even so, each event goes only to users allowed to see the resource, inside
  one organization:

  | Event | Who receives it |
  |---|---|
  | `ticket.changed` | staff, the requester |
  | `ticket.commented` | staff; the requester only for public comments |
  | `ai_analysis.changed` | staff |
  | `knowledge_document.changed` | staff; everyone when the document is, or was until this change, visible to everyone |
  | `membership.changed` | the affected user (their sockets re-read the role; a removed member is disconnected with 4403) |

- **Limits.** 5 sockets per user per API process (1013 beyond), 100 queued
  messages per socket (a slow client is disconnected and reconnects), a ping
  every 25 s. Malformed messages close the socket (1008).
- **Transport.** Events are published to Redis (`resolveiq:events:<orgId>`)
  after the change is committed, by the API and by the worker; each API process
  subscribes and filters per connection. Delivery is best effort: clients
  reload everything after reconnecting, and keep polling running work while
  disconnected.
- **Logging.** Connections log organization, user, close code and reason;
  tokens and message contents are never logged.

## 10. Notifications

- A notification belongs to one user in one organization and one ticket
  (composite foreign key: same organization as the ticket; deleted with it).
  It stores ids and statuses only, never ticket or comment text.
- Who is notified (never the person who acted): the new assignee when someone
  else assigns them; the requester when staff change the status; the assignee
  when the requester changes it; requester and assignee for public comments;
  only the assignee for internal notes. Recipients are checked when the
  notification is written: still a member, allowed to see the ticket
  (requester or `ticket:read_all`) and, for internal notes,
  `comment:internal`.
- Reading re-checks visibility in the query: a user whose role changed no
  longer sees notifications about other people's tickets or internal notes.
- `GET /notifications`, `POST /notifications/{id}/read` and `POST
  /notifications/read-all` act only on the caller's own notifications in the
  `X-Organization-Id` organization; anyone else's id is `404`.
- `notification.created` events go over the socket to the recipient only.
- Missed SLA deadlines notify the assignee while they are still staff in the
  organization, otherwise that organization's `ORG_ADMIN`s; such
  notifications have no actor.
- Notifications older than 90 days are deleted by a daily job.

## 11. SLA deadlines

- Targets per priority, in calendar hours from creation (first response /
  resolution): CRITICAL 1 / 4, HIGH 4 / 24, MEDIUM 8 / 72, LOW 24 / 120
  (`app/modules/tickets/sla.py`, pure and unit-tested).
- First response: the first public comment by staff, or a staff move to
  WAITING_FOR_EMPLOYEE or RESOLVED. Internal notes and the requester's own
  actions do not count.
- The resolution clock stops while WAITING_FOR_EMPLOYEE; leaving that status
  moves the deadline by the time spent waiting. A priority change recalculates
  both deadlines (keeping the waiting time); a breach whose new deadline is
  still ahead is cleared. Reopening a ticket continues the same clock.
- `celery beat` queues `sla.check` every 60 s. Each deadline is marked with one
  `UPDATE … WHERE <mark> IS NULL … RETURNING` (rows locked with `SKIP LOCKED`,
  500 per run), so overlapping or repeated checks mark, notify and audit a
  ticket once per deadline. Resolved, closed and waiting tickets are skipped.
  The mark does not change the ticket's `updatedAt`. After the commit the job
  publishes `ticket.changed` and `notification.created` events through Redis
  like any other change.
- The job works across organizations, but every notification, audit event and
  realtime event it writes carries the ticket's own organization, and
  recipients are checked for membership in it.
- Migration 0010 back-fills deadlines for existing tickets and marks those
  already past due without notifying anyone.

## 12. Incidents

- Incidents group tickets affected by one service disruption. They are
  tenant-owned (`organization_id`, numbers per organization, `INC-n`) and
  every query is scoped to the caller's organization; another organization's
  incident or ticket number is simply not found (404).
- Only staff (`incident:read`, `incident:manage`) see and change incidents. An
  incident owner must be staff in the same organization (422 `INVALID_OWNER`).
  Requesters only see, on their own ticket, the incident's number, title and
  status; never its description, owner or other tickets.
- A ticket belongs to at most one incident. `tickets.incident_id` has a
  composite foreign key (`incident_id`, `organization_id`) to the incident, so
  the database rejects a link across organizations. Linking takes at most 50
  ticket numbers and is all or nothing: an unknown number (404
  `TICKET_NOT_FOUND`) or a ticket in another incident (409
  `TICKET_IN_OTHER_INCIDENT`) links none of them.
- Resolving an incident never resolves tickets on its own. With
  `resolveLinkedTickets: true` (only allowed together with status RESOLVED)
  each open linked ticket is resolved through the normal ticket update: the
  same workflow rules, row lock, audit events (`ticket.status_changed`),
  notifications to requesters and realtime events as a manual change. If any
  ticket cannot be resolved, nothing is changed.
- Audit: `incident.created`, `incident.updated`, `incident.status_changed` and,
  in the ticket's history, `ticket.incident_changed` (`{incidentNumber: {from,
  to}}`). Description text is recorded only as `{"changed": true}`.
- Suggested tickets are chosen by fixed rules, not by AI: open, not linked,
  same affected service (case and surrounding spaces ignored), created within
  48 hours of the incident, at most 20.
- Realtime: `incident.changed {incidentNumber}` goes to staff only; linking,
  unlinking and bulk resolve also send `ticket.changed` (staff and requester).
- There is no delete endpoint; incidents are removed only with their
  organization.

## 13. Tests

`backend/tests/integration/test_organizations_api.py` covers:

- users in one organization cannot read or change another's data, including
  through another organization's membership ids;
- the header rules;
- `SUPER_ADMIN` without a membership;
- the permission of every role;
- the last-admin rule.

`test_users_and_memberships.py` covers the database constraints and the
concurrent last-admin case.

`backend/tests/integration/test_incidents_api.py` covers incident isolation
between organizations, employee access (403), the owner rule, linking limits
and the all-or-nothing rule, bulk resolve with its audit events and
notifications, suggestions, realtime events and the migration downgrade.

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

`backend/tests/integration/test_knowledge_api.py` covers cross-organization
isolation, visibility per role, upload permissions and limits, duplicates and
audit events without document text; `backend/tests/test_knowledge_extraction.py`
covers file names, file types, normalisation and PDF extraction (including
malformed, encrypted and oversized PDFs).
`backend/tests/integration/test_knowledge_indexing.py` covers the indexing job
(chunks per organization, a chunk whose organization differs from its
document's is rejected, deleted and replaced jobs, failures, logs without text)
and re-index permissions and tenant scope.
`backend/tests/integration/test_knowledge_search.py` covers search across
organizations, employee visibility (including a visibility change), deleted
documents, chunks of another embedding model, the relevance threshold and logs
without question or chunk text.
`backend/tests/integration/test_knowledge_ask.py` covers what reaches the model
(no other tenant's or hidden chunks, injected instructions kept inside their
source block), citation mapping, the fixed answers and stable errors;
`backend/tests/test_knowledge_answering.py` covers the citation and prompt rules.

`backend/tests/integration/test_audit.py` covers:

- an event for every action;
- the request id link;
- no events for failed changes or changes that do nothing;
- no ticket text in the log;
- read permissions and cross-organization isolation;
- the UPDATE trigger.

`backend/tests/test_ticket_sla.py` covers the deadline rules (targets, pause and
resume, first response, priority changes). `backend/tests/integration/test_ticket_sla.py`
covers deadlines through the API, the scheduled check (marked once, recipients,
fallback to admins, audit and events, skipped tickets), the list filter and sort
including cross-organization isolation, the notification cleanup and the
migration back-fill and downgrade.
