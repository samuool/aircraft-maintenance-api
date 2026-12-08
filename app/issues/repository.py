import sqlite3
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from app.aircraft.errors import AircraftNotFound, RepositoryError
from app.issues.errors import IssueNotFound, IssueStateConflict
from app.issues.schemas import Issue, IssueCreate

ISSUE_COLUMNS = (
    "id, tail_number, title, description, estimated_cost, estimated_manhours, "
    "severity, scheduled, completed"
)


class IssueRepository(ABC):
    @abstractmethod
    def create(self, tail_number: str, request: IssueCreate) -> Issue:
        """Persist an issue with a generated UUID for an existing aircraft."""

    @abstractmethod
    def enumerate(self, tail_number: str) -> list[Issue]:
        """Return issues ordered by UUID, or raise if the aircraft is missing."""

    @abstractmethod
    def schedule(self, tail_number: str, issue_id: UUID, scheduled: datetime) -> Issue:
        """Schedule or reschedule an issue that has not been completed."""

    @abstractmethod
    def complete(self, tail_number: str, issue_id: UUID, completed: datetime) -> Issue:
        """Complete an already scheduled issue exactly once."""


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
                f"SELECT {ISSUE_COLUMNS} FROM issues WHERE tail_number = ? ORDER BY id", (tail_number,)
            ).fetchall()
        except sqlite3.Error as exc:
            raise RepositoryError("Could not enumerate issues") from exc
        return [Issue.model_validate(dict(row)) for row in rows]

    def schedule(self, tail_number: str, issue_id: UUID, scheduled: datetime) -> Issue:
        return self._transition(tail_number, issue_id, "scheduled", scheduled)

    def complete(self, tail_number: str, issue_id: UUID, completed: datetime) -> Issue:
        return self._transition(tail_number, issue_id, "completed", completed)

    def _transition(
        self, tail_number: str, issue_id: UUID,
        field: Literal["scheduled", "completed"], timestamp: datetime,
    ) -> Issue:
        # Both the field and condition are internal constants, never request SQL.
        condition = "completed IS NULL"
        if field == "completed":
            condition += " AND scheduled IS NOT NULL"
        try:
            with self.connection:
                row = self.connection.execute(
                    f"UPDATE issues SET {field} = ? "
                    f"WHERE id = ? AND tail_number = ? AND {condition} "
                    f"RETURNING {ISSUE_COLUMNS}",
                    (timestamp.isoformat(), str(issue_id), tail_number),
                ).fetchone()
                if row is None:
                    current = self.connection.execute(
                        "SELECT completed FROM issues WHERE id = ? AND tail_number = ?",
                        (str(issue_id), tail_number),
                    ).fetchone()
                    if current is None:
                        raise IssueNotFound
                    if current["completed"] is not None:
                        raise IssueStateConflict("Issue has already been completed")
                    raise IssueStateConflict("Issue must be scheduled before completion")
        except sqlite3.Error as exc:
            raise RepositoryError("Could not update issue") from exc
        return Issue.model_validate(dict(row))
