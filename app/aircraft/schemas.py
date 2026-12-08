from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, StringConstraints


def normalize_tail_number(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


TailNumber = Annotated[
    str,
    BeforeValidator(normalize_tail_number),
    StringConstraints(min_length=1, max_length=20, pattern=r"^[A-Z0-9-]+$"),
]
ModelNumber = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10)
]


class AircraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tail_number: TailNumber
    model_number: ModelNumber


class Aircraft(BaseModel):
    tail_number: TailNumber
    model_number: ModelNumber
    created_at: datetime
