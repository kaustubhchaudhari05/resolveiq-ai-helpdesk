"""Application factory.

Run with: uvicorn app.main:create_server_app --factory --reload --port 8001
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.api.routes import health
from app.core.config import Settings, load_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging

API_PREFIX = "/api/v1"

logger = logging.getLogger("app")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    app = FastAPI(
        title="ResolveIQ API",
        version="0.1.0",
        openapi_url=f"{API_PREFIX}/openapi.json" if settings.docs_enabled else None,
        docs_url=f"{API_PREFIX}/docs" if settings.docs_enabled else None,
        redoc_url=None,
    )
    app.state.settings = settings

    register_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)

    # Middleware added last runs first: RequestContextMiddleware is outermost.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(RequestContextMiddleware)
    return app


def create_server_app() -> FastAPI:
    """Entry point for uvicorn (--factory): loads settings, configures logging."""
    settings = load_settings()
    configure_logging(settings.log_level.value)
    logger.info(
        "starting",
        extra={"appEnv": settings.app_env.value, "corsOrigins": settings.cors_origins},
    )
    return create_app(settings)
