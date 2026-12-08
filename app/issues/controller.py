from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.aircraft.schemas import TailNumber
from app.dependencies import get_issue_service
from app.issues.schemas import Issue, IssueComplete, IssueCreate, IssueSchedule
from app.issues.service import IssueService

router = APIRouter(prefix="/aircraft", tags=["issues"])
Service = Annotated[IssueService, Depends(get_issue_service)]


@router.post("/{tail_id}/issue", response_model=Issue, status_code=status.HTTP_201_CREATED)
def create_issue(tail_id: TailNumber, request: IssueCreate, service: Service) -> Issue:
    return service.create(tail_id, request)


@router.get("/{tail_id}/issue", response_model=list[Issue])
def enumerate_issues(tail_id: TailNumber, service: Service) -> list[Issue]:
    return service.enumerate(tail_id)


@router.patch("/{tail_id}/issue/{issue_id}/schedule", response_model=Issue)
def schedule_issue(
    tail_id: TailNumber, issue_id: UUID, request: IssueSchedule, service: Service,
) -> Issue:
    return service.schedule(tail_id, issue_id, request)


@router.patch("/{tail_id}/issue/{issue_id}/complete", response_model=Issue)
def complete_issue(
    tail_id: TailNumber, issue_id: UUID, request: IssueComplete, service: Service,
) -> Issue:
    return service.complete(tail_id, issue_id, request)
