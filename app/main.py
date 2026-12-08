import logging
import math
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.aircraft.controller import router as aircraft_router
from app.aircraft.errors import (
    AircraftAlreadyExists,
    AircraftNotFound,
    RepositoryError,
)
from app.database import initialize_database
from app.issues.controller import router as issue_router
from app.issues.errors import IssueNotFound, IssueStateConflict

logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok"]


def create_app(database_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        path = database_path if database_path is not None else Path(
            os.environ.get("AIRCRAFT_DATABASE_PATH", "./data/aircraft.db")
        )
        application.state.database_path = path
        initialize_database(path)
        yield

    application = FastAPI(title="Aircraft Maintenance API", lifespan=lifespan)
    application.include_router(aircraft_router)
    application.include_router(issue_router)

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        errors = jsonable_encoder(
            exc.errors(),
            custom_encoder={float: lambda value: value if math.isfinite(value) else str(value)},
        )
        return JSONResponse(status_code=422, content={"detail": errors})

    @application.exception_handler(AircraftAlreadyExists)
    async def conflict_handler(request: Request, exc: AircraftAlreadyExists):
        return JSONResponse(status_code=409, content={"detail": "Aircraft already exists"})

    @application.exception_handler(AircraftNotFound)
    async def not_found_handler(request: Request, exc: AircraftNotFound):
        return JSONResponse(status_code=404, content={"detail": "Aircraft not found"})

    @application.exception_handler(IssueNotFound)
    async def issue_not_found_handler(request: Request, exc: IssueNotFound):
        return JSONResponse(status_code=404, content={"detail": "Issue not found"})

    @application.exception_handler(IssueStateConflict)
    async def issue_conflict_handler(request: Request, exc: IssueStateConflict):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @application.exception_handler(RepositoryError)
    async def repository_error_handler(request: Request, exc: RepositoryError):
        logger.error("Aircraft persistence failed", exc_info=(type(exc), exc, exc.__traceback__))
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    async def healthcheck() -> HealthResponse:
        return HealthResponse(status="ok")

    return application


app = create_app()
