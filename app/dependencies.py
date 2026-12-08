import sqlite3
from typing import Annotated, Iterator

from fastapi import Depends, Request

from app.aircraft.errors import RepositoryError
from app.aircraft.repository import AircraftRepository, SQLiteAircraftRepository
from app.aircraft.service import AircraftService
from app.database import open_connection
from app.issues.repository import IssueRepository, SQLiteIssueRepository
from app.issues.service import IssueService


def get_connection(request: Request) -> Iterator[sqlite3.Connection]:
    try:
        with open_connection(request.app.state.database_path) as connection:
            yield connection
    except sqlite3.Error as exc:
        raise RepositoryError("Database connection failed") from exc


def get_aircraft_repository(
    connection: Annotated[sqlite3.Connection, Depends(get_connection)],
) -> AircraftRepository:
    return SQLiteAircraftRepository(connection)


def get_aircraft_service(
    repository: Annotated[AircraftRepository, Depends(get_aircraft_repository)],
) -> AircraftService:
    return AircraftService(repository)


def get_issue_repository(
    connection: Annotated[sqlite3.Connection, Depends(get_connection)],
) -> IssueRepository:
    return SQLiteIssueRepository(connection)


def get_issue_service(
    repository: Annotated[IssueRepository, Depends(get_issue_repository)],
) -> IssueService:
    return IssueService(repository)
