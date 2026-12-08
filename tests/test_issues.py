import sqlite3
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.aircraft.errors import RepositoryError
from app.database import open_connection
from app.dependencies import get_connection, get_issue_repository
from app.issues.repository import IssueRepository
from app.main import create_app


AIRCRAFT = {"tail_number": "N123AB", "model_number": "B737"}
PAYLOAD = {
    "title": "Hydraulic leak",
    "description": "Fluid leak at the left landing gear actuator.",
    "estimated_cost": 1250.5,
    "estimated_manhours": 3.5,
    "severity": "high",
}
URL = "/aircraft/N123AB/issue"


@pytest.fixture
def aircraft_client(client):
    assert client.post("/aircraft", json=AIRCRAFT).status_code == 201
    return client


def test_create_issue(aircraft_client, application):
    response = aircraft_client.post(URL, json=PAYLOAD)
    assert response.status_code == 201
    issue = response.json()
    assert issue == {**PAYLOAD, "tail_number": "N123AB", "id": issue["id"],
                     "scheduled": None, "completed": None}
    assert UUID(issue["id"]).version == 4
    assert application.state.test_connection_calls == 2
    with open_connection(application.state.database_path) as connection:
        row = connection.execute("SELECT * FROM issues WHERE id = ?", (issue["id"],)).fetchone()
        assert dict(row) == issue


def test_normalize_issue(aircraft_client):
    response = aircraft_client.post("/aircraft/%20n123ab%20/issue", json={
        **PAYLOAD, "title": "  Hydraulic leak  ", "description": "  Needs inspection.  "
    })
    assert response.status_code == 201
    assert response.json()["tail_number"] == "N123AB"
    assert response.json()["title"] == "Hydraulic leak"
    assert response.json()["description"] == "Needs inspection."


def test_issue_ids_unique(aircraft_client):
    responses = [aircraft_client.post(URL, json=PAYLOAD) for _ in range(3)]
    assert all(response.status_code == 201 for response in responses)
    assert len({response.json()["id"] for response in responses}) == 3


@pytest.mark.parametrize("cost,hours", [(0, 0), (0.01, 0.25), (1e308, 1e308)])
def test_estimate_boundaries(aircraft_client, cost, hours):
    response = aircraft_client.post(URL, json={
        **PAYLOAD, "estimated_cost": cost, "estimated_manhours": hours
    })
    assert response.status_code == 201
    assert response.json()["estimated_cost"] == cost
    assert response.json()["estimated_manhours"] == hours


@pytest.mark.parametrize("field,limit", [("title", 200), ("description", 5000)])
@pytest.mark.parametrize("length", [1, 0, -1])
def test_text_boundaries(aircraft_client, field, limit, length):
    size = {1: 1, 0: limit, -1: limit + 1}[length]
    response = aircraft_client.post(URL, json={**PAYLOAD, field: "A" * size})
    assert response.status_code == (422 if size > limit else 201)


@pytest.mark.parametrize("field", list(PAYLOAD))
def test_required_fields(aircraft_client, field):
    payload = {key: value for key, value in PAYLOAD.items() if key != field}
    assert aircraft_client.post(URL, json=payload).status_code == 422
    assert aircraft_client.post(URL, json={**PAYLOAD, field: None}).status_code == 422


@pytest.mark.parametrize("field", ["title", "description"])
@pytest.mark.parametrize("value", ["", " \t\n ", 123, True, []])
def test_invalid_text(aircraft_client, field, value):
    assert aircraft_client.post(URL, json={**PAYLOAD, field: value}).status_code == 422


@pytest.mark.parametrize("field", ["estimated_cost", "estimated_manhours"])
@pytest.mark.parametrize("value", [-1, -0.01, "1.5", True, [], {}])
def test_invalid_estimates(aircraft_client, field, value):
    assert aircraft_client.post(URL, json={**PAYLOAD, field: value}).status_code == 422


@pytest.mark.parametrize("field", ["estimated_cost", "estimated_manhours"])
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e309"])
def test_nonfinite_estimates(aircraft_client, field, value):
    import json

    payload = {**PAYLOAD, field: "PLACEHOLDER"}
    body = json.dumps(payload).replace('"PLACEHOLDER"', value)
    response = aircraft_client.post(URL, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize("extra", [
    {"id": str(uuid4())}, {"tail_number": "N999ZZ"}, {"tail_id": "N999ZZ"}, {"unknown": "value"}
])
def test_reject_extra_fields(aircraft_client, extra):
    assert aircraft_client.post(URL, json={**PAYLOAD, **extra}).status_code == 422


@pytest.mark.parametrize("tail_id", ["N_123", "A" * 21, "N%20123"])
def test_invalid_tail_number(client, tail_id):
    assert client.post(f"/aircraft/{tail_id}/issue", json=PAYLOAD).status_code == 422


def test_missing_aircraft(client, application):
    response = client.post(URL, json=PAYLOAD)
    assert response.status_code == 404
    assert response.json() == {"detail": "Aircraft not found"}
    with open_connection(application.state.database_path) as connection:
        assert connection.execute("SELECT count(*) FROM issues").fetchone()[0] == 0


def test_cascade_deletion(aircraft_client, application):
    aircraft_client.post("/aircraft", json={**AIRCRAFT, "tail_number": "N999ZZ"})
    for _ in range(2):
        assert aircraft_client.post(URL, json=PAYLOAD).status_code == 201
    other = aircraft_client.post("/aircraft/N999ZZ/issue", json=PAYLOAD).json()
    assert aircraft_client.delete("/aircraft/N123AB").status_code == 204
    with open_connection(application.state.database_path) as connection:
        assert [dict(row) for row in connection.execute("SELECT * FROM issues")] == [other]
    assert [row["tail_number"] for row in aircraft_client.get("/aircraft").json()] == ["N999ZZ"]
    assert aircraft_client.post(URL, json=PAYLOAD).status_code == 404


class FailingIssueRepository(IssueRepository):
    def schedule(self, tail_number, issue_id, scheduled):
        raise RepositoryError("secret SQL and database path")

    def complete(self, tail_number, issue_id, completed):
        raise RepositoryError("secret SQL and database path")

    def enumerate(self, tail_number):
        raise RepositoryError("secret SQL and database path")

    def create(self, tail_number, request):
        raise RepositoryError("secret SQL and database path")


@pytest.mark.parametrize("method", ["POST", "GET"])
def test_repository_failure(aircraft_client, application, caplog, method):
    application.dependency_overrides[get_issue_repository] = FailingIssueRepository
    response = aircraft_client.request(method, URL, **({"json": PAYLOAD} if method == "POST" else {}))
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "persistence failed" in caplog.text


@pytest.mark.parametrize("method", ["POST", "GET"])
def test_sqlite_failure(aircraft_client, application, method):
    def closed_connection():
        with open_connection(application.state.database_path) as connection:
            pass
        yield connection

    application.dependency_overrides[get_connection] = closed_connection
    response = aircraft_client.request(method, URL, **({"json": PAYLOAD} if method == "POST" else {}))
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}


def test_uuid_collision_rolls_back(aircraft_client, application, monkeypatch):
    issue = aircraft_client.post(URL, json=PAYLOAD).json()
    with monkeypatch.context() as patch:
        patch.setattr("app.issues.repository.uuid4", lambda: UUID(issue["id"]))
        response = aircraft_client.post(URL, json=PAYLOAD)
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    with open_connection(application.state.database_path) as connection:
        assert connection.execute("SELECT count(*) FROM issues").fetchone()[0] == 1
    assert aircraft_client.post(URL, json=PAYLOAD).status_code == 201


def test_foreign_keys_on_every_connection(client, application):
    for _ in range(2):
        with open_connection(application.state.database_path) as connection:
            assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO issues (id, tail_number, title, description, estimated_cost, estimated_manhours) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (str(uuid4()), "MISSING", "Leak", "Inspect leak", 10, 1),
                )


@pytest.mark.parametrize("field,value", [
    ("id", None), ("tail_number", None), ("title", None), ("description", None),
    ("estimated_cost", None), ("estimated_manhours", None),
    ("severity", None), ("severity", "urgent"), ("severity", "HIGH"),
    ("title", ""), ("title", "A" * 201),
    ("description", ""), ("description", "A" * 5001),
    ("estimated_cost", -1), ("estimated_cost", float("inf")),
    ("estimated_manhours", -1), ("estimated_manhours", float("inf")),
])
def test_database_constraints(aircraft_client, application, field, value):
    issue = {"id": str(uuid4()), "tail_number": "N123AB", **PAYLOAD, field: value}
    with open_connection(application.state.database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO issues (id, tail_number, title, description, estimated_cost, estimated_manhours, severity) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                tuple(issue[key] for key in (
                    "id", "tail_number", "title", "description", "estimated_cost", "estimated_manhours", "severity"
                )),
            )


def test_issue_persistence_and_existing_database_upgrade(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE aircraft (
            tail_number TEXT PRIMARY KEY NOT NULL,
            model_number TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        connection.execute(
            "INSERT INTO aircraft VALUES (?, ?, ?)",
            ("N123AB", "B737", "2026-01-01T00:00:00Z"),
        )
    with TestClient(create_app(path)) as client:
        response = client.post(URL, json=PAYLOAD)
        assert response.status_code == 201
        issue = response.json()
    for _ in range(2):
        with TestClient(create_app(path)) as client:
            assert client.get("/aircraft").json()[0]["tail_number"] == "N123AB"
            assert client.get(URL).json() == [issue]
            with open_connection(path) as connection:
                rows = connection.execute("SELECT * FROM issues").fetchall()
                assert [dict(row) for row in rows] == [issue]
                assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
                indexes = connection.execute("PRAGMA index_list(issues)").fetchall()
                assert "idx_issues_tail_number" in {row["name"] for row in indexes}


def test_enumerate_empty_issues(aircraft_client):
    response = aircraft_client.get(URL)
    assert response.status_code == 200
    assert response.json() == []


def test_enumerate_issues_filters_aircraft_and_orders_by_uuid(aircraft_client, monkeypatch):
    assert aircraft_client.post("/aircraft", json={**AIRCRAFT, "tail_number": "N999ZZ"}).status_code == 201
    assert aircraft_client.post("/aircraft/N999ZZ/issue", json=PAYLOAD).status_code == 201
    # Insert UUIDs in reverse order so the ordering assertion cannot pass by chance.
    ids = iter([
        UUID("ffffffff-ffff-4fff-bfff-ffffffffffff"),
        UUID("00000000-0000-4000-8000-000000000000"),
    ])
    with monkeypatch.context() as patch:
        patch.setattr("app.issues.repository.uuid4", lambda: next(ids))
        created = []
        for title in ["Hydraulic leak", "Replace actuator"]:
            response = aircraft_client.post(URL, json={**PAYLOAD, "title": title})
            assert response.status_code == 201
            created.append(response.json())
    response = aircraft_client.get(URL)
    assert response.status_code == 200
    assert response.json() == sorted(created, key=lambda issue: issue["id"])
    assert aircraft_client.get(URL).json() == response.json()


def test_enumerate_issues_normalizes_tail_number(aircraft_client):
    created = aircraft_client.post(URL, json=PAYLOAD).json()
    response = aircraft_client.get("/aircraft/%20n123ab%20/issue")
    assert response.status_code == 200
    assert response.json() == [created]


def test_enumerate_issues_missing_aircraft(client):
    response = client.get(URL)
    assert response.status_code == 404
    assert response.json() == {"detail": "Aircraft not found"}


@pytest.mark.parametrize("tail_id", ["N_123", "A" * 21, "N%20123"])
def test_enumerate_issues_invalid_identifier(client, tail_id):
    assert client.get(f"/aircraft/{tail_id}/issue").status_code == 422


def test_enumerate_issues_after_aircraft_deletion(aircraft_client):
    assert aircraft_client.post(URL, json=PAYLOAD).status_code == 201
    assert aircraft_client.delete("/aircraft/N123AB").status_code == 204
    assert aircraft_client.get(URL).status_code == 404


@pytest.mark.parametrize("severity", ["low", "medium", "high"])
def test_issue_severity_round_trip(aircraft_client, severity):
    response = aircraft_client.post(URL, json={**PAYLOAD, "severity": severity})
    assert response.status_code == 201
    assert response.json()["severity"] == severity
    assert aircraft_client.get(URL).json() == [response.json()]


@pytest.mark.parametrize("severity", ["", "urgent", "LOW", " medium ", 1, True, [], {}])
def test_invalid_issue_severity(aircraft_client, severity):
    response = aircraft_client.post(URL, json={**PAYLOAD, "severity": severity})
    assert response.status_code == 422
    assert aircraft_client.get(URL).json() == []


def test_migrate_existing_issue_severity(tmp_path):
    path = tmp_path / "legacy-issues.db"
    issue_id = str(uuid4())
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE aircraft (
            tail_number TEXT PRIMARY KEY NOT NULL,
            model_number TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        connection.execute(
            "INSERT INTO aircraft VALUES (?, ?, ?)",
            ("N123AB", "B737", "2026-01-01T00:00:00Z"),
        )
        connection.execute("""CREATE TABLE issues (
            id TEXT PRIMARY KEY NOT NULL,
            tail_number TEXT NOT NULL REFERENCES aircraft(tail_number) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            estimated_cost REAL NOT NULL,
            estimated_manhours REAL NOT NULL
        )""")
        connection.execute(
            "INSERT INTO issues VALUES (?, ?, ?, ?, ?, ?)",
            (issue_id, "N123AB", PAYLOAD["title"], PAYLOAD["description"],
             PAYLOAD["estimated_cost"], PAYLOAD["estimated_manhours"]),
        )
    expected = {**PAYLOAD, "id": issue_id, "tail_number": "N123AB", "severity": "medium",
                "scheduled": None, "completed": None}
    for _ in range(2):
        with TestClient(create_app(path)) as client:
            response = client.get(URL)
            assert response.status_code == 200
            assert response.json() == [expected]
            with open_connection(path) as connection:
                with pytest.raises(sqlite3.IntegrityError):
                    connection.execute("UPDATE issues SET severity = 'urgent'")
    with TestClient(create_app(path)) as client:
        assert client.post(URL, json={**PAYLOAD, "severity": "low"}).status_code == 201
        assert client.delete("/aircraft/N123AB").status_code == 204
        with open_connection(path) as connection:
            assert connection.execute("SELECT count(*) FROM issues").fetchone()[0] == 0
