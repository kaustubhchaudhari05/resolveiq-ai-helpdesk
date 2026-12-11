"""Readiness checks for external dependencies (database, Redis)."""

import asyncio
import logging
from collections.abc import Mapping
from typing import Literal, Protocol

logger = logging.getLogger("app.health")

CheckStatus = Literal["ok", "unavailable"]


class Dependency(Protocol):
    async def ping(self) -> None: ...

    async def close(self) -> None: ...


async def _check(name: str, dependency: Dependency, timeout_seconds: float) -> CheckStatus:
    try:
        await asyncio.wait_for(dependency.ping(), timeout_seconds)
    except Exception as exc:
        # Log the exception type only: driver messages can include hosts or user names.
        logger.warning(
            "dependency unavailable", extra={"dependency": name, "errorType": type(exc).__name__}
        )
        return "unavailable"
    return "ok"


async def run_checks(
    dependencies: Mapping[str, Dependency], timeout_seconds: float
) -> dict[str, CheckStatus]:
    """Ping every dependency concurrently; each check is bounded by `timeout_seconds`."""
    names = list(dependencies)
    results = await asyncio.gather(
        *(_check(name, dependencies[name], timeout_seconds) for name in names)
    )
    return dict(zip(names, results, strict=True))
