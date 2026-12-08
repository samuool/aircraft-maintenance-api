from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.aircraft.schemas import Aircraft, AircraftCreate, TailNumber
from app.aircraft.service import AircraftService
from app.dependencies import get_aircraft_service

router = APIRouter(prefix="/aircraft", tags=["aircraft"])
Service = Annotated[AircraftService, Depends(get_aircraft_service)]


@router.post("", response_model=Aircraft, status_code=status.HTTP_201_CREATED)
def create_aircraft(request: AircraftCreate, service: Service) -> Aircraft:
    return service.create(request)


@router.get("", response_model=list[Aircraft])
def enumerate_aircraft(service: Service) -> list[Aircraft]:
    return service.enumerate()


@router.delete("/{tail_number}", status_code=status.HTTP_204_NO_CONTENT)
def delete_aircraft(tail_number: TailNumber, service: Service) -> Response:
    service.delete(tail_number)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
