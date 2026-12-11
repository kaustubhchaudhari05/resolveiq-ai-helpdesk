# ResolveIQ

AI-powered, multi-tenant IT helpdesk and incident-resolution platform.

> Early development. This README grows with each step.

## Prerequisites

- Docker Desktop (with Docker Compose)
- Python 3.11+

## Local services

PostgreSQL (with pgvector), Redis, and Keycloak run in Docker for local
development only.

```powershell
Copy-Item .env.example .env   # then set your own passwords in .env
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

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env   # optional: local overrides

# Run (http://localhost:8001/api/v1/health, docs at /api/v1/docs)
.venv\Scripts\python -m uvicorn app.main:create_server_app --factory --reload --port 8001

# Checks
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\mypy app tests
```

Configuration (environment variables or `backend/.env`):

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | `development` | `development`, `test`, or `production` (production disables API docs) |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `CORS_ORIGINS` | `http://localhost:5173` | comma-separated allowed origins; `*` is rejected |

Invalid configuration stops startup with a list of every problem.

API conventions: all endpoints under `/api/v1`; every response carries an
`X-Request-Id` header; errors use
`{"error": {"code", "message", "details"?}, "requestId"}`.
