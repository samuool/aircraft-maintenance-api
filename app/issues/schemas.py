from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.aircraft.schemas import TailNumber

Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]
Estimate = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class IssueCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    description: Description
    estimated_cost: Estimate
    estimated_manhours: Estimate
    severity: Literal["low", "medium", "high"]


class Issue(IssueCreate):
    id: UUID
    tail_number: TailNumber
    scheduled: AwareDatetime | None = None
    completed: AwareDatetime | None = None


class IssueSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled: AwareDatetime


class IssueComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed: AwareDatetime
