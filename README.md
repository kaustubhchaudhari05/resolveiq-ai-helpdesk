# ResolveIQ

AI-powered, multi-tenant IT helpdesk and incident-resolution platform.

> Early development: Phase 3 (tickets). Sign-in, organizations, tickets and the
> audit log work; AI features, the knowledge base and realtime updates come in
> later phases.

## Prerequisites

- Docker Desktop (with Docker Compose), running
- Python 3.11+
- Node.js 22+ (developed with 24)
- Commands are for Git Bash on Windows. On macOS/Linux use `.venv/bin/`
  instead of `.venv/Scripts/`.

## Quick start

From the repository root, in Git Bash:

```bash
# 1. Local services (PostgreSQL + pgvector, Redis, Keycloak)
cp .env.example .env               # set POSTGRES_PASSWORD, KEYCLOAK_ADMIN_PASSWORD, KEYCLOAK_DEV_USER_PASSWORD
docker compose up -d
docker compose ps                  # wait until all three are "healthy"

# 2. Backend (http://localhost:8001)
cd backend
python -m venv .venv
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
cp .env.example .env               # set DATABASE_URL: your POSTGRES_PASSWORD, port 5434
alembic upgrade head
uvicorn app.main:create_server_app --factory --reload --port 8001
```

In a second terminal:

```bash
# 3. Frontend (http://localhost:5173)
cd frontend
npm install
npm run dev
```

In a third terminal (optional; runs AI ticket analysis, document indexing and
the scheduled jobs in the background):

```bash
# 4. Worker
cd backend
source .venv/Scripts/activate
celery -A app.worker:celery_app worker --pool solo --loglevel INFO
```

In a fourth terminal (optional; schedules the SLA check every minute and the
daily notification cleanup; the worker runs them):

```bash
# 5. Scheduler
cd backend
source .venv/Scripts/activate
celery -A app.worker:celery_app beat --loglevel INFO
```

Beat keeps its state in `backend/celerybeat-schedule*` (git-ignored). Run only
one beat process.

Open http://localhost:5173. The header badge should say **API online**.
API docs: http://localhost:8001/api/v1/docs.

## Configuration files

Each `.env.example` holds placeholders only. Copy it to `.env` next to it; `.env`
files are git-ignored and must never be committed.

| File | Used by | Contents |
|---|---|---|
| `.env` (root) | Docker Compose | Postgres user/password/database, Keycloak admin and dev-user password, host ports |
| `backend/.env` | FastAPI, Alembic | `DATABASE_URL`, `REDIS_URL`, `OIDC_*`, `AI_*`, CORS, log level |
| `frontend/.env` | Vite dev server (optional) | `API_PROXY_TARGET` |

Environment variables set in the shell override values from `.env` files.

## Local services

PostgreSQL (with pgvector), Redis, and Keycloak run in Docker for local
development only.

| Service | Host port | Notes |
|---|---|---|
| PostgreSQL 18 + pgvector | 5434 | database and user from root `.env` |
| Redis 8 | 6380 | |
| Keycloak 26 | 8180 | realm `resolveiq` imported on first start; admin console: http://localhost:8180/admin/ |
| Ollama (optional) | 11434 | local open-source LLM; start with `docker compose up -d ollama` |

AI features are optional. By default the backend uses scripted answers
(`AI_PROVIDER=fake`). To use the local model (Qwen3.5 4B, free, runs on the CPU),
see [docs/ai-and-rag.md](docs/ai-and-rag.md):

```bash
docker compose up -d ollama
docker compose exec ollama ollama pull qwen3.5:4b-q4_K_M   # 3.3 GB, once
```

Keycloak realm, clients, roles, and dev users: see
[docs/keycloak-setup.md](docs/keycloak-setup.md).

Ports are set in the root `.env` and are bound to `127.0.0.1` only. Stop with
`docker compose down` (data is kept in volumes; `docker compose down -v` deletes
it).

## Backend

FastAPI app in `backend/`. With the venv active (`source .venv/Scripts/activate`):

```bash
uvicorn app.main:create_server_app --factory --reload --port 8001   # run
celery -A app.worker:celery_app worker --pool solo --loglevel INFO  # background jobs
celery -A app.worker:celery_app beat --loglevel INFO               # scheduled jobs
pytest                       # all tests
pytest -m "not integration"  # unit tests only
ruff check .                 # lint
ruff format --check .        # formatting
mypy app tests alembic       # type check
```

### Configuration

Environment variables or `backend/.env`:

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | `development` | `development`, `test`, or `production` (production disables API docs) |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `CORS_ORIGINS` | `http://localhost:5173` | comma-separated allowed origins; `*` is rejected |
| `DATABASE_URL` | (required) | `postgresql+asyncpg://user:password@127.0.0.1:5434/resolveiq` |
| `REDIS_URL` | `redis://127.0.0.1:6380/0` | |
| `HEALTH_CHECK_TIMEOUT_SECONDS` | `2` | per-dependency timeout for `/api/v1/health` |
| `OIDC_ISSUER` | (required) | Keycloak realm URL, equal to the tokens' `iss`: `http://localhost:8180/realms/resolveiq` |
| `OIDC_AUDIENCE` | `resolveiq-api` | required `aud` of access tokens |
| `OIDC_JWKS_URL` | `<OIDC_ISSUER>/protocol/openid-connect/certs` | where signing keys are downloaded (use `127.0.0.1`) |

Invalid configuration stops startup with a list of every problem. A test keeps
`backend/.env.example` in step with these settings.

### Tests

Unit tests use fakes and need nothing running. Integration tests
(`tests/integration`, marker `integration`) use a separate test database
`resolveiq_test` and Redis DB 15 in the Docker services; they are skipped if
those are unreachable. Create the test database once (from the repository root):

```bash
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres' < scripts/create-test-db.sql
```

Override the targets with `TEST_DATABASE_URL` / `TEST_REDIS_URL`.

### Migrations

Alembic with async SQLAlchemy; migrations live in `backend/alembic/versions`
with explicit ids:

```bash
alembic revision --autogenerate --rev-id 0004 -m "describe change"   # next free id
alembic upgrade head
```

Never edit a migration that has been applied; add a new one.

### API conventions

- All endpoints under `/api/v1`.
- Every response carries an `X-Request-Id` header (generated by the server).
- Errors use `{"error": {"code", "message", "details"?}, "requestId"}`.
- `GET /api/v1/health` returns `200 {"status": "ok", "checks": {"database": "ok",
  "redis": "ok"}}`, or `503` with `"status": "error"` and the failing check
  marked `"unavailable"`.
- JSON fields are camelCase (`organizationId`, `isSuperAdmin`).
- Authenticated endpoints need `Authorization: Bearer <access token>` from
  Keycloak; see [docs/keycloak-setup.md](docs/keycloak-setup.md). Missing or
  invalid token → `401`; Keycloak unreachable → `503 AUTH_UNAVAILABLE`.
- `GET /api/v1/me` (any signed-in user) returns the caller and their
  memberships: `{"id", "username", "email", "isSuperAdmin", "memberships":
  [{"organizationId", "organizationName", "organizationSlug", "role"}]}`. The
  user row is created on the first authenticated request; username and email
  follow Keycloak.
- Tenant-scoped endpoints (`/api/v1/organization...`) need an
  `X-Organization-Id: <organization uuid>` header. Missing or not a UUID →
  `400`; not a member of that organization (or it does not exist) → `403`.
  `SUPER_ADMIN` needs a membership too. See [docs/security.md](docs/security.md).
- Tickets carry `sla` deadlines (first response and resolution, by priority);
  `GET /api/v1/tickets` accepts `sla=breached|due_soon` and sorts by
  `resolutionDueAt`. See [docs/security.md](docs/security.md#11-sla-deadlines).
- Incidents (staff): `POST`/`GET /api/v1/incidents`, `GET`/`PATCH
  /api/v1/incidents/{number}` (`resolveLinkedTickets` with status RESOLVED also
  resolves the open linked tickets), `GET`/`POST /api/v1/incidents/{number}/tickets`,
  `DELETE /api/v1/incidents/{number}/tickets/{ticketNumber}`, `GET
  /api/v1/incidents/{number}/suggested-tickets`. Tickets carry `incident`
  (`{number, title, status}` or null). See
  [docs/security.md](docs/security.md#12-incidents).
- Notifications: `GET /api/v1/notifications` (`page`, `pageSize`, `unread`;
  returns `unreadCount`), `POST /api/v1/notifications/{id}/read`, `POST
  /api/v1/notifications/read-all`; the caller's own, in the selected
  organization.
- Realtime: `GET /api/v1/ws` (WebSocket). Send `{"type": "auth", "token",
  "organizationId"}` first; the server answers `{"type": "ready"}`, then sends
  events with ids only and `{"type": "ping"}` (answer `{"type": "pong"}`).
  Details and close codes in [docs/security.md](docs/security.md).
- Organization endpoints: `POST /organizations` (SUPER_ADMIN), `GET`/`PATCH
  /organization`, `GET`/`POST /organization/members`, `PATCH`/`DELETE
  /organization/members/{membershipId}`; permissions and error codes are in
  [docs/security.md](docs/security.md).

## Frontend

React + TypeScript (Vite) app in `frontend/`:

```bash
npm run dev         # dev server on http://localhost:5173
npm run typecheck
npm run lint
npm test
npm run build       # production build into dist/
```

In development, Vite forwards `/api` to the backend at `http://127.0.0.1:8001`,
so the browser uses a single origin and CORS is not involved. Change the target
with `API_PROXY_TARGET` in `frontend/.env` or the shell. Port 5173 is strict: if
it is taken, Vite stops instead of picking another port.

API calls go through `src/lib/api/client.ts`, which turns every failure into an
`ApiError` (`status`, `code`, `message`, `requestId`). Components call services
in `src/services/`, never `fetch` directly. Tests mock the service layer and
never call the backend.

### Sign-in

The app signs in with Keycloak using Authorization Code + PKCE (oidc-client-ts),
so Keycloak must be running (`docker compose up -d`) and the app must be served
on `http://localhost:5173`, the only redirect URI the dev realm accepts.

- Tokens are kept **in memory only**. On page load the app asks Keycloak in a
  hidden iframe (`silent-callback.html`) whether a session exists, so a reload
  keeps you signed in without storing tokens. Tokens refresh automatically.
- The client sends `Authorization: Bearer …` on API calls, and
  `X-Organization-Id` on tenant-scoped ones.
- The header dropdown lists your organizations from `GET /api/v1/me`. The
  chosen organization id (not a secret) is remembered in `localStorage`.
- `VITE_OIDC_AUTHORITY` and `VITE_OIDC_CLIENT_ID` default to the local realm in
  development and are required for a production build (see
  `frontend/.env.example`). Never put a secret in a `VITE_` variable.

### Tickets

Pages (React Router, real URLs, so reload, back and links work):

| Path | Page |
|---|---|
| `/` | Current organization and your role |
| `/tickets` | Ticket list; filters, sort and page are kept in the URL (`?status=OPEN&page=2`) |
| `/tickets/new` | Create a ticket |
| `/tickets/:number` | Ticket detail: status buttons, AI suggestions and resolution steps (staff), staff fields, comments, history |
| `/incidents` | Incidents (staff): open ones by default, `?view=all` or a status |
| `/incidents/new` | Create an incident (staff) |
| `/incidents/:number` | Incident detail (staff): edit, status, resolve with linked tickets, link tickets by number or from suggestions |
| `/knowledge` | Knowledge documents (employees: shared with everyone only); staff upload here; `?page=2` |
| `/knowledge/:documentId` | Document details and extracted text; staff edit title/visibility, re-index, delete |
| `/ask` | Ask the knowledge base; the answer is marked AI-generated and lists its sources |

- Status buttons come from the ticket's `availableTransitions`, so the workflow
  rules live only in the backend.
- Controls are shown or hidden by role (staff = `ORG_ADMIN`/`SUPPORT_AGENT`)
  for convenience only; the backend enforces every permission.
- Switching organization on a ticket, incident or knowledge page goes back to
  the list: ticket and incident numbers and document ids belong to one
  organization.
- Pages update live: ticket list and detail, comments, AI suggestions and the
  knowledge pages reload when something changes elsewhere (WebSocket
  `/api/v1/ws`, proxied by Vite; see [docs/security.md](docs/security.md#9-realtime-updates-websocket)).
  While the socket is down, index status and AI analyses are polled instead
  (every 3 s for the first minute, then every 10 s), and pages reload after it
  reconnects.
- Ticket and comment text is rendered as plain text, never as HTML.
- AI suggestions need the worker (see Quick start step 4); see
  [docs/ai-and-rag.md](docs/ai-and-rag.md#in-the-browser).
- The bell in the header shows unread notifications (assigned to you, status
  changes, comments on your tickets, missed SLA deadlines); opening one marks it
  read. Notifications older than 90 days are deleted by the daily cleanup.
- Tickets show their SLA deadlines; the list marks overdue and due-soon tickets
  and can filter and sort by them. Deadlines are marked as missed only while
  the worker and beat run.
- A ticket that is part of an incident shows it: staff get a link to the
  incident, the requester only "Part of a known issue: <title> (status)".
- After a fresh sign-in you land on `/`; a reload keeps the current page.

Try it: start Keycloak, the backend on 8001 and `npm run dev`, open
http://localhost:5173, and sign in as a dev user (see
[docs/keycloak-setup.md](docs/keycloak-setup.md)). A new user has no
organizations until `super.admin` creates one or an `ORG_ADMIN` adds them.

## Project layout

```text
docker-compose.yml   local PostgreSQL + pgvector, Redis, Keycloak
keycloak/            dev realm definition (imported on first start)
docs/                setup and design documents
scripts/             dev helpers (test database, Keycloak login check, LLM check)
backend/
  app/
    api/             routes, dependencies (auth, DB session), middleware
    core/            config, logging, errors, health, security, permissions
    infrastructure/  database, Redis, Keycloak (JWKS), LLM (fake, Ollama), Celery
    modules/         domain modules: models, repositories, services (ai: ticket analysis)
    jobs.py          background jobs (Celery tasks); worker.py is the worker entry point
  alembic/           migrations
  tests/             unit tests; tests/integration needs Docker services
frontend/
  src/
    app/             root component and routes
    components/      shared UI components
    features/        auth (OIDC sign-in), organizations (selection), tickets,
                     knowledge, realtime (WebSocket events)
    hooks/           React hooks
    lib/api/         HTTP client, response checks, paging
    services/        API calls per resource
    types/           API types
```

## Troubleshooting

- **A port is already in use** (`docker compose up` or Vite fails): another
  project may hold it. Change the port in the root `.env` (and the matching URL in
  `backend/.env`), or stop the other service. Check with
  `docker ps` and `netstat -ano | grep LISTENING`.
- **Health check slow or "unavailable" although containers are healthy**: use
  `127.0.0.1`, not `localhost`, in `DATABASE_URL` / `REDIS_URL`. On Windows
  `localhost` tries IPv6 first and the Docker ports listen on IPv4 only, which
  adds about 2 seconds per connection.
- **Password with special characters in `DATABASE_URL`**: URL-encode them
  (for example `@` becomes `%40`).
- **Windows Smart App Control blocks a tool**: prefer packages without native
  binaries; do not disable Smart App Control.
