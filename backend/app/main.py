"""Application factory.

Run with: uvicorn app.main:create_server_app --factory --reload --port 8001
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.dependencies.tenancy import ORGANIZATION_HEADER
from app.api.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.api.routes import (
    ai,
    audit,
    health,
    incidents,
    knowledge,
    me,
    notifications,
    organizations,
    realtime,
    tickets,
)
from app.core.config import Settings, load_settings
from app.core.errors import register_error_handlers
from app.core.health import Dependency
from app.core.logging import configure_logging
from app.core.security import TokenValidator
from app.infrastructure.database import Database
from app.infrastructure.events import RedisEventBus
from app.infrastructure.keycloak import JwksClient
from app.infrastructure.llm import (
    EmbeddingClient,
    LlmClient,
    create_embedding_client,
    create_llm_client,
)
from app.infrastructure.llm.fake import FakeLlmClient
from app.infrastructure.redis import RedisClient
from app.infrastructure.tasks.celery_app import (
    CeleryAnalysisQueue,
    CeleryIndexQueue,
    create_celery,
)
from app.modules.ai.queue import AnalysisQueue
from app.modules.knowledge import answering, recommending
from app.modules.knowledge.queue import IndexQueue
from app.modules.realtime.bus import EventBus
from app.modules.realtime.hub import ConnectionHub

API_PREFIX = "/api/v1"

logger = logging.getLogger("app")


def create_app(
    settings: Settings | None = None,
    *,
    database: Dependency | None = None,
    redis: Dependency | None = None,
    token_validator: TokenValidator | None = None,
    analysis_queue: AnalysisQueue | None = None,
    index_queue: IndexQueue | None = None,
    embedder: EmbeddingClient | None = None,
    llm: LlmClient | None = None,
    event_bus: EventBus | None = None,
) -> FastAPI:
    """Build the app. `database`, `redis`, `token_validator`, `analysis_queue`,
    `index_queue`, `embedder`, `llm` and `event_bus` default to real clients
    created from settings; tests pass fakes. Resources are opened at startup and closed at
    shutdown."""
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.database = database or Database(settings.database_url.get_secret_value())
        app.state.redis = redis or RedisClient(settings.redis_url.get_secret_value())
        app.state.analysis_queue = analysis_queue or CeleryAnalysisQueue(
            create_celery(settings.redis_url.get_secret_value())
        )
        app.state.index_queue = index_queue or CeleryIndexQueue(
            create_celery(settings.redis_url.get_secret_value())
        )
        # Embeds search questions (documents are embedded by the worker).
        app.state.embedder = embedder or create_embedding_client(settings)
        # Answers knowledge questions and recommends ticket resolutions (ticket
        # analysis runs in the worker).
        app.state.llm = llm or _create_llm(settings)
        # Realtime: events from this process and the worker reach this
        # process's WebSocket connections through the bus.
        app.state.hub = ConnectionHub()
        app.state.events = event_bus or RedisEventBus(settings.redis_url.get_secret_value())
        await app.state.events.start(app.state.hub.dispatch)
        jwks_client = None
        if token_validator is None:
            jwks_client = JwksClient(settings.jwks_url)
            app.state.token_validator = TokenValidator(
                jwks_client, issuer=settings.oidc_issuer, audience=settings.oidc_audience
            )
        else:
            app.state.token_validator = token_validator
        try:
            yield
        finally:
            await app.state.database.close()
            await app.state.redis.close()
            app.state.analysis_queue.close()
            app.state.index_queue.close()
            await app.state.embedder.aclose()
            await app.state.llm.aclose()
            await app.state.events.close()
            if jwks_client is not None:
                await jwks_client.aclose()

    app = FastAPI(
        lifespan=lifespan,
        title="ResolveIQ API",
        version="0.1.0",
        openapi_url=f"{API_PREFIX}/openapi.json" if settings.docs_enabled else None,
        docs_url=f"{API_PREFIX}/docs" if settings.docs_enabled else None,
        redoc_url=None,
    )
    app.state.settings = settings

    register_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(me.router, prefix=API_PREFIX)
    app.include_router(organizations.router, prefix=API_PREFIX)
    app.include_router(tickets.router, prefix=API_PREFIX)
    app.include_router(incidents.router, prefix=API_PREFIX)
    app.include_router(audit.router, prefix=API_PREFIX)
    app.include_router(ai.router, prefix=API_PREFIX)
    app.include_router(knowledge.router, prefix=API_PREFIX)
    app.include_router(notifications.router, prefix=API_PREFIX)
    app.include_router(realtime.router, prefix=API_PREFIX)

    # Middleware added last runs first: RequestContextMiddleware is outermost.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", ORGANIZATION_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(RequestContextMiddleware)
    return app


def _create_llm(settings: Settings) -> LlmClient:
    llm = create_llm_client(settings)
    if isinstance(llm, FakeLlmClient):
        llm.script(answering.OPERATION, answering.fake_answer)
        llm.script(recommending.OPERATION, recommending.fake_recommendation)
    return llm


def create_server_app() -> FastAPI:
    """Entry point for uvicorn (--factory): loads settings, configures logging."""
    settings = load_settings()
    configure_logging(settings.log_level.value)
    logger.info(
        "starting",
        extra={"appEnv": settings.app_env.value, "corsOrigins": settings.cors_origins},
    )
    return create_app(settings)
