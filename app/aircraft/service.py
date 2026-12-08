from datetime import datetime, timezone

from app.aircraft.errors import AircraftNotFound
from app.aircraft.repository import AircraftRepository
from app.aircraft.schemas import Aircraft, AircraftCreate


class AircraftService:
    def __init__(self, repository: AircraftRepository) -> None:
        self.repository = repository

    def create(self, request: AircraftCreate) -> Aircraft:
        aircraft = Aircraft(
            **request.model_dump(), created_at=datetime.now(timezone.utc)
        )
        return self.repository.create(aircraft)

    def enumerate(self) -> list[Aircraft]:
        return self.repository.enumerate()

    def delete(self, tail_number: str) -> None:
        if not self.repository.delete(tail_number):
            raise AircraftNotFound
