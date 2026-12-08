import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.aircraft.errors import RepositoryError
from app.aircraft.repository import AircraftRepository
from app.database import open_connection
from app.dependencies import get_aircraft_repository, get_connection
from app.main import create_app


PAYLOAD = {"tail_number": "N123AB", "model_number": "B737"}


def test_create_aircraft(client, application):
    before = datetime.now(timezone.utc)
    response = client.post("/aircraft", json=PAYLOAD)
    after = datetime.now(timezone.utc)

    assert response.status_code == 201
    aircraft = response.json()
    assert aircraft.keys() == {
        "tail_number", "model_number", "created_at", "manufacturer", "flight_hours"
    }
    assert aircraft["manufacturer"] is None
    assert aircraft["flight_hours"] is None
    assert aircraft["tail_number"] == PAYLOAD["tail_number"]
    assert aircraft["model_number"] == PAYLOAD["model_number"]
    created_at = datetime.fromisoformat(aircraft["created_at"])
    assert created_at.utcoffset() == timedelta(0)
    assert before <= created_at <= after
    assert application.state.test_connection_calls == 1


def test_normalize_create_and_conflict(client):
    response = client.post("/aircraft", json={
        "tail_number": "  n123ab  ", "model_number": " B737 "
    })
    assert response.status_code == 201
    assert response.json()["tail_number"] == "N123AB"
    assert response.json()["model_number"] == "B737"
    duplicate = client.post("/aircraft", json=PAYLOAD)
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Aircraft already exists"}
    assert len(client.get("/aircraft").json()) == 1


@pytest.mark.parametrize("model_number", ["A", "1234567890"])
def test_model_number_boundaries(client, model_number):
    response = client.post("/aircraft", json={**PAYLOAD, "model_number": model_number})
    assert response.status_code == 201
    assert response.json()["model_number"] == model_number


@pytest.mark.parametrize("tail_number", ["A", "A" * 20, "G-ABCD", "123"])
def test_tail_number_boundaries(client, tail_number):
    response = client.post("/aircraft", json={**PAYLOAD, "tail_number": tail_number})
    assert response.status_code == 201
    assert response.json()["tail_number"] == tail_number


@pytest.mark.parametrize("payload", [
    {},
    {"tail_number": "N123AB"},
    {"model_number": "B737"},
    {**PAYLOAD, "model_number": ""},
    {**PAYLOAD, "model_number": "   "},
    {**PAYLOAD, "model_number": "12345678901"},
    {**PAYLOAD, "model_number": None},
    {**PAYLOAD, "model_number": 737},
    {**PAYLOAD, "tail_number": ""},
    {**PAYLOAD, "tail_number": "   "},
    {**PAYLOAD, "tail_number": "A" * 21},
    {**PAYLOAD, "tail_number": "N 123"},
    {**PAYLOAD, "tail_number": "N_123"},
    {**PAYLOAD, "tail_number": "Né123"},
    {**PAYLOAD, "tail_number": None},
    {**PAYLOAD, "tail_number": 123},
    {**PAYLOAD, "created_at": "2026-01-01T00:00:00Z"},
    {**PAYLOAD, "id": "client-id"},
])
def test_invalid_creation(client, payload):
    assert client.post("/aircraft", json=payload).status_code == 422
    assert client.get("/aircraft").json() == []


def test_enumerate_empty(client):
    response = client.get("/aircraft")
    assert response.status_code == 200
    assert response.json() == []


def test_enumerate_order_and_shared_model(client):
    created = []
    for tail_number in ["N999ZZ", "G-ABCD", "N123AB"]:
        response = client.post("/aircraft", json={**PAYLOAD, "tail_number": tail_number})
        assert response.status_code == 201
        created.append(response.json())
    response = client.get("/aircraft")
    assert response.status_code == 200
    assert response.json() == sorted(created, key=lambda item: item["tail_number"])


def test_delete_aircraft(client):
    client.post("/aircraft", json=PAYLOAD)
    client.post("/aircraft", json={**PAYLOAD, "tail_number": "N999ZZ"})
    response = client.delete("/aircraft/N123AB")
    assert response.status_code == 204
    assert response.content == b""
    assert [item["tail_number"] for item in client.get("/aircraft").json()] == ["N999ZZ"]
    assert client.delete("/aircraft/N123AB").status_code == 404


def test_delete_missing(client):
    response = client.delete("/aircraft/N123AB")
    assert response.status_code == 404
    assert response.json() == {"detail": "Aircraft not found"}


def test_normalized_deletion(client):
    client.post("/aircraft", json=PAYLOAD)
    assert client.delete("/aircraft/%20n123ab%20").status_code == 204
    assert client.get("/aircraft").json() == []


@pytest.mark.parametrize("tail_number", ["N_123", "N%20123", "A" * 21])
def test_invalid_deletion(client, tail_number):
    assert client.delete(f"/aircraft/{tail_number}").status_code == 422


class FailingRepository(AircraftRepository):
    def fail(self):
        try:
            raise sqlite3.OperationalError("secret database path and SQL")
        except sqlite3.Error as exc:
            raise RepositoryError("private repository details") from exc

    def create(self, aircraft):
        self.fail()

    def enumerate(self):
        self.fail()

    def delete(self, tail_number):
        self.fail()


@pytest.mark.parametrize("method,path,payload", [
    ("POST", "/aircraft", PAYLOAD),
    ("GET", "/aircraft", None),
    ("DELETE", "/aircraft/N123AB", None),
])
def test_repository_failure(client, application, caplog, method, path, payload):
    application.dependency_overrides[get_aircraft_repository] = FailingRepository
    response = client.request(method, path, **({"json": payload} if payload else {}))
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "Aircraft persistence failed" in caplog.text


def test_connection_failure(client, application):
    def failing_connection():
        raise RepositoryError("private connection details")

    application.dependency_overrides[get_connection] = failing_connection
    response = client.get("/aircraft")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}


def test_persistence_across_connections_and_lifespans(tmp_path):
    path = tmp_path / "nested" / "aircraft.db"
    with TestClient(create_app(path)) as first:
        created = first.post("/aircraft", json=PAYLOAD)
        assert created.status_code == 201
    with open_connection(path) as connection:
        row = connection.execute("SELECT * FROM aircraft").fetchone()
        assert row["tail_number"] == PAYLOAD["tail_number"]
    with TestClient(create_app(path)) as second:
        assert second.get("/aircraft").json() == [created.json()]
        assert second.delete("/aircraft/N123AB").status_code == 204
    with TestClient(create_app(path)) as third:
        assert third.get("/aircraft").json() == []


@pytest.mark.parametrize("tail_number,model_number", [
    (None, "B737"), ("", "B737"), ("A" * 21, "B737"),
    ("n123ab", "B737"), ("N_123", "B737"),
    ("N123AB", None), ("N123AB", ""), ("N123AB", "A" * 11),
])
def test_database_constraints(application, client, tail_number, model_number):
    with open_connection(application.state.database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO aircraft (tail_number, model_number, created_at) VALUES (?, ?, ?)",
                (tail_number, model_number, "2026-01-01T00:00:00+00:00"),
            )


def test_database_path_from_environment(tmp_path, monkeypatch):
    path = tmp_path / "configured" / "aircraft.db"
    monkeypatch.setenv("AIRCRAFT_DATABASE_PATH", str(path))
    with TestClient(create_app()) as client:
        assert client.post("/aircraft", json=PAYLOAD).status_code == 201
    assert path.exists()


def test_healthcheck(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
