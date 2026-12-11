from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from app.core.health import CheckStatus, run_checks

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok", "error"]
    checks: dict[str, CheckStatus]


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "A dependency is unavailable"}},
)
async def health(request: Request, response: Response) -> HealthResponse:
    """Readiness: 200 when the database and Redis respond, otherwise 503."""
    state = request.app.state
    checks = await run_checks(
        {"database": state.database, "redis": state.redis},
        timeout_seconds=state.settings.health_check_timeout_seconds,
    )
    healthy = all(status == "ok" for status in checks.values())
    if not healthy:
        response.status_code = 503
    return HealthResponse(status="ok" if healthy else "error", checks=checks)
