from datetime import timezone
from uuid import UUID

from app.issues.repository import IssueRepository
from app.issues.schemas import Issue, IssueComplete, IssueCreate, IssueSchedule


class IssueService:
    def __init__(self, repository: IssueRepository) -> None:
        self.repository = repository

    def create(self, tail_number: str, request: IssueCreate) -> Issue:
        return self.repository.create(tail_number, request)

    def enumerate(self, tail_number: str) -> list[Issue]:
        return self.repository.enumerate(tail_number)

    def schedule(self, tail_number: str, issue_id: UUID, request: IssueSchedule) -> Issue:
        return self.repository.schedule(
            tail_number, issue_id, request.scheduled.astimezone(timezone.utc)
        )

    def complete(self, tail_number: str, issue_id: UUID, request: IssueComplete) -> Issue:
        return self.repository.complete(
            tail_number, issue_id, request.completed.astimezone(timezone.utc)
        )
