from app.issues.repository import IssueRepository
from app.issues.schemas import Issue, IssueCreate


class IssueService:
    def __init__(self, repository: IssueRepository) -> None:
        self.repository = repository

    def create(self, tail_number: str, request: IssueCreate) -> Issue:
        return self.repository.create(tail_number, request)
