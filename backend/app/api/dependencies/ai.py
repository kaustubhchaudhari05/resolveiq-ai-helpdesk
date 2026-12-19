from typing import Annotated, cast

from fastapi import Depends, Request

from app.infrastructure.database import Database
from app.modules.ai.dispatch import AnalysisDispatcher
from app.modules.ai.queue import AnalysisQueue


def get_database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


def get_dispatcher(request: Request) -> AnalysisDispatcher:
    return AnalysisDispatcher(
        cast(Database, request.app.state.database),
        cast(AnalysisQueue, request.app.state.analysis_queue),
    )


DatabaseDep = Annotated[Database, Depends(get_database)]
Dispatcher = Annotated[AnalysisDispatcher, Depends(get_dispatcher)]
