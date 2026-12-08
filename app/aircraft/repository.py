import sqlite3
from abc import ABC, abstractmethod

from app.aircraft.errors import AircraftAlreadyExists, RepositoryError
from app.aircraft.schemas import Aircraft


class AircraftRepository(ABC):
    @abstractmethod
    def create(self, aircraft: Aircraft) -> Aircraft:
        """Persist an aircraft or raise on failure."""

    @abstractmethod
    def enumerate(self) -> list[Aircraft]:
        """Return all aircraft ordered by tail number."""

    @abstractmethod
    def delete(self, tail_number: str) -> bool:
        """Delete an aircraft, returning whether it existed."""


class SQLiteAircraftRepository(AircraftRepository):
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def create(self, aircraft: Aircraft) -> Aircraft:
        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO aircraft "
                    "(tail_number, model_number, created_at, manufacturer, flight_hours) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (aircraft.tail_number, aircraft.model_number,
                     aircraft.created_at.isoformat(),
                     aircraft.manufacturer, aircraft.flight_hours),
                )
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY:
                raise AircraftAlreadyExists from exc
            raise RepositoryError("Could not create aircraft") from exc
        except sqlite3.Error as exc:
            raise RepositoryError("Could not create aircraft") from exc
        return aircraft

    def enumerate(self) -> list[Aircraft]:
        try:
            rows = self.connection.execute(
                "SELECT tail_number, model_number, created_at, manufacturer, flight_hours "
                "FROM aircraft ORDER BY tail_number"
            ).fetchall()
        except sqlite3.Error as exc:
            raise RepositoryError("Could not enumerate aircraft") from exc
        return [Aircraft.model_validate(dict(row)) for row in rows]

    def delete(self, tail_number: str) -> bool:
        try:
            with self.connection:
                cursor = self.connection.execute(
                    "DELETE FROM aircraft WHERE tail_number = ?", (tail_number,)
                )
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise RepositoryError("Could not delete aircraft") from exc
