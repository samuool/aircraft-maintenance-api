import sqlite3
from abc import ABC, abstractmethod
from uuid import uuid4

from app.aircraft.errors import AircraftNotFound, RepositoryError
from app.issues.schemas import Issue, IssueCreate


class IssueRepository(ABC):
    @abstractmethod
    def create(self, tail_number: str, request: IssueCreate) -> Issue:
        """Persist an issue with a generated UUID for an existing aircraft."""


class SQLiteIssueRepository(IssueRepository):
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def create(self, tail_number: str, request: IssueCreate) -> Issue:
        issue = Issue(id=uuid4(), tail_number=tail_number, **request.model_dump())
        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO issues "
                    "(id, tail_number, title, description, estimated_cost, estimated_manhours) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (str(issue.id), issue.tail_number, issue.title, issue.description,
                     issue.estimated_cost, issue.estimated_manhours),
                )
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY:
                raise AircraftNotFound from exc
            raise RepositoryError("Could not create issue") from exc
        except sqlite3.Error as exc:
            raise RepositoryError("Could not create issue") from exc
        return issue
