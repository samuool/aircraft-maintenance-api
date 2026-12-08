import sqlite3
from abc import ABC, abstractmethod
from uuid import uuid4

from app.aircraft.errors import AircraftNotFound, RepositoryError
from app.issues.schemas import Issue, IssueCreate


class IssueRepository(ABC):
    @abstractmethod
    def create(self, tail_number: str, request: IssueCreate) -> Issue:
        """Persist an issue with a generated UUID for an existing aircraft."""

    @abstractmethod
    def enumerate(self, tail_number: str) -> list[Issue]:
        """Return issues ordered by UUID, or raise if the aircraft is missing."""


class SQLiteIssueRepository(IssueRepository):
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def create(self, tail_number: str, request: IssueCreate) -> Issue:
        issue = Issue(id=uuid4(), tail_number=tail_number, **request.model_dump())
        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO issues "
                    "(id, tail_number, title, description, estimated_cost, estimated_manhours, severity) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (str(issue.id), issue.tail_number, issue.title, issue.description,
                     issue.estimated_cost, issue.estimated_manhours, issue.severity),
                )
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY:
                raise AircraftNotFound from exc
            raise RepositoryError("Could not create issue") from exc
        except sqlite3.Error as exc:
            raise RepositoryError("Could not create issue") from exc
        return issue

    def enumerate(self, tail_number: str) -> list[Issue]:
        try:
            aircraft = self.connection.execute(
                "SELECT 1 FROM aircraft WHERE tail_number = ?", (tail_number,)
            ).fetchone()
            if aircraft is None:
                raise AircraftNotFound
            rows = self.connection.execute(
                "SELECT id, tail_number, title, description, estimated_cost, estimated_manhours, severity "
                "FROM issues WHERE tail_number = ? ORDER BY id", (tail_number,)
            ).fetchall()
        except sqlite3.Error as exc:
            raise RepositoryError("Could not enumerate issues") from exc
        return [Issue.model_validate(dict(row)) for row in rows]
