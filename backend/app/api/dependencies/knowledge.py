from typing import Annotated, cast

from fastapi import Depends, Request

from app.infrastructure.database import Database
from app.infrastructure.llm import EmbeddingClient, LlmClient
from app.modules.knowledge.dispatch import IndexDispatcher
from app.modules.knowledge.queue import IndexQueue


def get_index_dispatcher(request: Request) -> IndexDispatcher:
    return IndexDispatcher(
        cast(Database, request.app.state.database),
        cast(IndexQueue, request.app.state.index_queue),
    )


IndexDispatcherDep = Annotated[IndexDispatcher, Depends(get_index_dispatcher)]


def get_embedder(request: Request) -> EmbeddingClient:
    return cast(EmbeddingClient, request.app.state.embedder)


EmbedderDep = Annotated[EmbeddingClient, Depends(get_embedder)]


def get_llm(request: Request) -> LlmClient:
    return cast(LlmClient, request.app.state.llm)


LlmDep = Annotated[LlmClient, Depends(get_llm)]
