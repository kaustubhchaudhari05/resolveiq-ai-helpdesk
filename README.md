# ResolveIQ

AI-powered, multi-tenant IT helpdesk and incident-resolution platform.

> Early development. This README grows with each step.

## Prerequisites

- Docker Desktop (with Docker Compose)
- Python 3.11+
- Node.js 22+ (developed with 24)
- Commands below are for Git Bash on Windows (on macOS/Linux use
  `.venv/bin/` instead of `.venv/Scripts/`).

## Local services

PostgreSQL (with pgvector), Redis, and Keycloak run in Docker for local
development only.

```bash
cp .env.example .env          # then set your own passwords in .env
docker compose up -d
docker compose ps             # all three should become "healthy"
```

| Service | Host port | Notes |
|---|---|---|
| PostgreSQL 18 + pgvector | 5434 | database and user from `.env` |
| Redis 8 | 6380 | |
| Keycloak 26 | 8180 | admin console: http://localhost:8180/admin/ |

Ports are set in `.env`. Stop with `docker compose down` (data is kept in
volumes; `docker compose down -v` deletes it).

## Backend

FastAPI app in `backend/`.

```bash
cd backend
python -m venv .venv
source .venv/Scripts/activate   # the commands below assume the venv is active
python -m pip install -e ".[dev]"
cp .env.example .env            # then set DATABASE_URL with your Postgres password

# Apply database migrations
alembic upgrade head

# Run (http://localhost:8001/api/v1/health, docs at /api/v1/docs)
uvicorn app.main:create_server_app --factory --reload --port 8001

# Checks
pytest
ruff check .
ruff format --check .
mypy app tests alembic
```

### Tests

Unit tests use fakes and need nothing running. Integration tests
(`tests/integration`, marker `integration`) use a separate test database
`resolveiq_test` and Redis DB 15 in the Docker services; they are skipped if
those are unreachable. Create the test database once (from the repository root):

```bash
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres' < scripts/create-test-db.sql
```

Run only unit tests with `pytest -m "not integration"`. Override the targets with
`TEST_DATABASE_URL` / `TEST_REDIS_URL`.

### Migrations

Alembic with async SQLAlchemy; migrations live in `backend/alembic/versions`
with explicit ids:

```bash
alembic revision --autogenerate --rev-id 0002 -m "describe change"
alembic upgrade head
```

Never edit a migration that has been applied; add a new one.

Configuration (environment variables or `backend/.env`):

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | `development` | `development`, `test`, or `production` (production disables API docs) |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `CORS_ORIGINS` | `http://localhost:5173` | comma-separated allowed origins; `*` is rejected |
| `DATABASE_URL` | (required) | `postgresql+asyncpg://user:password@127.0.0.1:5434/resolveiq` |
| `REDIS_URL` | `redis://127.0.0.1:6380/0` | |
| `HEALTH_CHECK_TIMEOUT_SECONDS` | `2` | per-dependency timeout for `/api/v1/health` |

Invalid configuration stops startup with a list of every problem.

Use `127.0.0.1` rather than `localhost` in connection URLs: on Windows,
`localhost` tries IPv6 first and the Docker ports listen on IPv4 only.

`GET /api/v1/health` returns `200 {"status": "ok", "checks": {"database": "ok",
"redis": "ok"}}`, or `503` with `"status": "error"` and the failing check marked
`"unavailable"`.

API conventions: all endpoints under `/api/v1`; every response carries an
`X-Request-Id` header; errors use
`{"error": {"code", "message", "details"?}, "requestId"}`.

## Frontend

React + TypeScript (Vite) app in `frontend/`.

```bash
cd frontend
npm install

# Dev server: http://localhost:5173 (needs the backend on port 8001)
npm run dev

# Checks
npm run typecheck
npm run lint
npm test
npm run build      # production build into dist/
```

In development, Vite forwards `/api` to the backend at `http://127.0.0.1:8001`,
so the browser uses a single origin and CORS is not involved. Point it elsewhere
with `API_PROXY_TARGET=http://127.0.0.1:9000 npm run dev`. Port 5173 is strict:
if it is taken, Vite stops instead of picking another port.

API calls go through `src/lib/api/client.ts`, which turns every failure into an
`ApiError` (`status`, `code`, `message`, `requestId`). Components call services
in `src/services/`, never `fetch` directly. Tests mock the service layer and
never call the backend.
