import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.database import open_connection
from app.dependencies import get_connection, get_issue_repository
from app.issues.errors import IssueStateConflict
from app.issues.repository import SQLiteIssueRepository
from app.main import create_app
from app.aircraft.errors import RepositoryError
from app.issues.repository import IssueRepository

AIRCRAFT = {"tail_number": "N123AB", "model_number": "B737"}
PAYLOAD = {
    "title": "Hydraulic leak", "description": "Inspect actuator",
    "estimated_cost": 1250.5, "estimated_manhours": 3.5, "severity": "high",
}
URL = "/aircraft/N123AB/issue"


class FailingIssueRepository(IssueRepository):
    def create(self, tail_number, request):
        raise RepositoryError("private details")

    def enumerate(self, tail_number):
        raise RepositoryError("private details")

    def schedule(self, tail_number, issue_id, scheduled):
        raise RepositoryError("private details")

    def complete(self, tail_number, issue_id, completed):
        raise RepositoryError("private details")


SCHEDULED = "2026-12-08T10:00:00Z"
COMPLETED = "2026-12-08T15:30:00Z"


@pytest.fixture
def issue(client):
    assert client.post("/aircraft", json=AIRCRAFT).status_code == 201
    response = client.post(URL, json=PAYLOAD)
    assert response.status_code == 201
    return response.json()


def endpoint(issue, action):
    return f"{URL}/{issue['id']}/{action}"


def test_schedule_reschedule_and_complete(client, issue):
    response = client.patch(endpoint(issue, "schedule"), json={"scheduled": SCHEDULED})
    assert response.status_code == 200
    assert response.json() == {**issue, "scheduled": SCHEDULED}
    later = "2026-12-09T11:00:00Z"
    rescheduled = client.patch(endpoint(issue, "schedule"), json={"scheduled": later})
    assert rescheduled.status_code == 200
    assert rescheduled.json() == {**issue, "scheduled": later}
    completed = client.patch(endpoint(issue, "complete"), json={"completed": COMPLETED})
    assert completed.status_code == 200
    expected = {**issue, "scheduled": later, "completed": COMPLETED}
    assert completed.json() == expected
    assert client.get(URL).json() == [expected]


def test_cannot_complete_unscheduled_issue(client, issue):
    response = client.patch(endpoint(issue, "complete"), json={"completed": COMPLETED})
    assert response.status_code == 409
    assert response.json() == {"detail": "Issue must be scheduled before completion"}
    assert client.get(URL).json() == [issue]


@pytest.mark.parametrize("action,body", [
    ("schedule", {"scheduled": "2026-12-10T12:00:00Z"}),
    ("complete", {"completed": "2026-12-10T12:00:00Z"}),
])
def test_completed_issue_cannot_change(client, issue, action, body):
    client.patch(endpoint(issue, "schedule"), json={"scheduled": SCHEDULED})
    result = client.patch(endpoint(issue, "complete"), json={"completed": COMPLETED}).json()
    response = client.patch(endpoint(issue, action), json=body)
    assert response.status_code == 409
    assert response.json() == {"detail": "Issue has already been completed"}
    assert client.get(URL).json() == [result]


@pytest.mark.parametrize("action,field", [("schedule", "scheduled"), ("complete", "completed")])
def test_timestamps_normalize_to_utc(client, issue, application, action, field):
    if action == "complete":
        client.patch(endpoint(issue, "schedule"), json={"scheduled": SCHEDULED})
    response = client.patch(endpoint(issue, action), json={field: "2026-12-08T12:00:00-07:00"})
    assert response.status_code == 200
    assert response.json()[field] == "2026-12-08T19:00:00Z"
    with open_connection(application.state.database_path) as connection:
        row = connection.execute("SELECT scheduled, completed FROM issues").fetchone()
        assert row[field] == "2026-12-08T19:00:00+00:00"


@pytest.mark.parametrize("action,field", [("schedule", "scheduled"), ("complete", "completed")])
@pytest.mark.parametrize("value", [None, "", "not-a-date", "2026-12-08", "2026-12-08T12:00:00", True, [], {}])
def test_invalid_timestamp(client, issue, action, field, value):
    response = client.patch(endpoint(issue, action), json={field: value})
    assert response.status_code == 422
    assert client.get(URL).json() == [issue]


@pytest.mark.parametrize("action,field,wrong_field", [
    ("schedule", "scheduled", "completed"), ("complete", "completed", "scheduled"),
])
def test_required_body_and_no_extra_fields(client, issue, action, field, wrong_field):
    for body in [{}, {wrong_field: SCHEDULED}, {field: SCHEDULED, "title": "New title"}]:
        assert client.patch(endpoint(issue, action), json=body).status_code == 422
    assert client.patch(endpoint(issue, action)).status_code == 422


@pytest.mark.parametrize("action,field", [("schedule", "scheduled"), ("complete", "completed")])
def test_missing_and_mismatched_issue(client, issue, action, field):
    missing = {**issue, "id": str(uuid4())}
    assert client.patch(endpoint(missing, action), json={field: SCHEDULED}).status_code == 404
    assert client.post("/aircraft", json={**AIRCRAFT, "tail_number": "N999ZZ"}).status_code == 201
    for tail_number in ["N999ZZ", "MISSING"]:
        response = client.patch(
            f"/aircraft/{tail_number}/issue/{issue['id']}/{action}", json={field: SCHEDULED}
        )
        assert response.status_code == 404
        assert response.json() == {"detail": "Issue not found"}
    assert client.get(URL).json() == [issue]


@pytest.mark.parametrize("action,field", [("schedule", "scheduled"), ("complete", "completed")])
def test_identifier_validation(client, issue, action, field):
    assert client.patch(f"{URL}/invalid-uuid/{action}", json={field: SCHEDULED}).status_code == 422
    assert client.patch(
        f"/aircraft/N_123/issue/{issue['id']}/{action}", json={field: SCHEDULED}
    ).status_code == 422


def test_normalized_tail_id(client, issue):
    response = client.patch(
        f"/aircraft/%20n123ab%20/issue/{issue['id']}/schedule", json={"scheduled": SCHEDULED}
    )
    assert response.status_code == 200
    assert response.json()["tail_number"] == "N123AB"


@pytest.mark.parametrize("action,field", [("schedule", "scheduled"), ("complete", "completed")])
@pytest.mark.parametrize("failure", ["repository", "sqlite"])
def test_transition_failure(client, issue, application, action, field, failure):
    if failure == "repository":
        application.dependency_overrides[get_issue_repository] = FailingIssueRepository
    else:
        def closed_connection():
            with open_connection(application.state.database_path) as connection:
                pass
            yield connection
        application.dependency_overrides[get_connection] = closed_connection
    response = client.patch(endpoint(issue, action), json={field: SCHEDULED})
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}


def test_concurrent_completion_only_succeeds_once(client, issue, application):
    from datetime import datetime

    client.patch(endpoint(issue, "schedule"), json={"scheduled": SCHEDULED})
    barrier = Barrier(2)
    def complete_once():
        with open_connection(application.state.database_path) as connection:
            repository = SQLiteIssueRepository(connection)
            barrier.wait(timeout=5)
            try:
                repository.complete("N123AB", UUID(issue["id"]), datetime.fromisoformat(COMPLETED))
                return "completed"
            except IssueStateConflict:
                return "conflict"
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(complete_once) for _ in range(2)]
        assert sorted(future.result(timeout=10) for future in futures) == ["completed", "conflict"]
    assert client.get(URL).json()[0]["completed"] == COMPLETED


@pytest.mark.parametrize("has_scheduled", [False, True])
def test_migrate_lifecycle_columns_and_persist(tmp_path, has_scheduled):
    path = tmp_path / "legacy.db"
    issue_id = str(uuid4())
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE aircraft (
            tail_number TEXT PRIMARY KEY NOT NULL, model_number TEXT NOT NULL, created_at TEXT NOT NULL
        )""")
        connection.execute("INSERT INTO aircraft VALUES (?, ?, ?)", ("N123AB", "B737", SCHEDULED))
        connection.execute("""CREATE TABLE issues (
            id TEXT PRIMARY KEY NOT NULL, tail_number TEXT NOT NULL
                REFERENCES aircraft(tail_number) ON DELETE CASCADE,
            title TEXT NOT NULL, description TEXT NOT NULL,
            estimated_cost REAL NOT NULL, estimated_manhours REAL NOT NULL, severity TEXT NOT NULL
        )""")
        connection.execute(
            "INSERT INTO issues VALUES (?, ?, ?, ?, ?, ?, ?)",
            (issue_id, "N123AB", PAYLOAD["title"], PAYLOAD["description"],
             PAYLOAD["estimated_cost"], PAYLOAD["estimated_manhours"], PAYLOAD["severity"]),
        )
        if has_scheduled:
            connection.execute("ALTER TABLE issues ADD COLUMN scheduled TIMESTAMP")
            connection.execute("UPDATE issues SET scheduled = ?", (SCHEDULED,))
    with TestClient(create_app(path)) as client:
        issue = client.get(URL).json()[0]
        assert issue["scheduled"] == (SCHEDULED if has_scheduled else None)
        assert issue["completed"] is None
        with open_connection(path) as connection:
            columns = {row["name"]: row for row in connection.execute("PRAGMA table_info(issues)")}
            for name in ["scheduled", "completed"]:
                assert columns[name]["type"] == "TIMESTAMP"
                assert columns[name]["notnull"] == 0
        assert client.patch(endpoint(issue, "schedule"), json={"scheduled": SCHEDULED}).status_code == 200
        response = client.patch(endpoint(issue, "complete"), json={"completed": COMPLETED})
        assert response.status_code == 200
        completed = response.json()
    with TestClient(create_app(path)) as client:
        assert client.get(URL).json() == [completed]
        assert client.patch(endpoint(issue, "schedule"), json={"scheduled": SCHEDULED}).status_code == 409


def test_database_cannot_complete_unscheduled_issue(client, issue, application):
    with open_connection(application.state.database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE issues SET completed = ? WHERE id = ?", (COMPLETED, issue["id"]))


@pytest.mark.parametrize("field", ["scheduled", "completed"])
def test_create_cannot_set_lifecycle_fields(client, field):
    client.post("/aircraft", json=AIRCRAFT)
    assert client.post(URL, json={**PAYLOAD, field: SCHEDULED}).status_code == 422
