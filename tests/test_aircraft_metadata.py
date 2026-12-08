import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.database import open_connection
from app.main import create_app


PAYLOAD = {"tail_number": "N123AB", "model_number": "B737"}


@pytest.mark.parametrize("metadata,expected", [
    ({}, {"manufacturer": None, "flight_hours": None}),
    ({"manufacturer": None, "flight_hours": None},
     {"manufacturer": None, "flight_hours": None}),
    ({"manufacturer": "  Boeing  "}, {"manufacturer": "Boeing", "flight_hours": None}),
    ({"flight_hours": 0}, {"manufacturer": None, "flight_hours": 0.0}),
    ({"flight_hours": 1234.5}, {"manufacturer": None, "flight_hours": 1234.5}),
    ({"manufacturer": "A", "flight_hours": 1}, {"manufacturer": "A", "flight_hours": 1.0}),
    ({"manufacturer": "A" * 100, "flight_hours": 1e308},
     {"manufacturer": "A" * 100, "flight_hours": 1e308}),
])
def test_metadata_round_trip(client, metadata, expected):
    response = client.post("/aircraft", json={**PAYLOAD, **metadata})
    assert response.status_code == 201
    aircraft = response.json()
    assert aircraft["manufacturer"] == expected["manufacturer"]
    assert aircraft["flight_hours"] == expected["flight_hours"]
    listing = client.get("/aircraft")
    assert listing.status_code == 200
    assert listing.json() == [aircraft]


@pytest.mark.parametrize("metadata", [
    {"manufacturer": ""},
    {"manufacturer": " \t\n "},
    {"manufacturer": "A" * 101},
    {"manufacturer": 123},
    {"manufacturer": False},
    {"manufacturer": []},
    {"flight_hours": -1},
    {"flight_hours": -0.01},
    {"flight_hours": "123.5"},
    {"flight_hours": "NaN"},
    {"flight_hours": "Infinity"},
    {"flight_hours": True},
    {"flight_hours": []},
    {"flight_hours": {}},
])
def test_invalid_metadata(client, metadata):
    response = client.post("/aircraft", json={**PAYLOAD, **metadata})
    assert response.status_code == 422
    assert client.get("/aircraft").json() == []


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e309"])
def test_nonfinite_flight_hours(client, number):
    response = client.post(
        "/aircraft",
        content='{"tail_number":"N123AB","model_number":"B737","flight_hours":'
                + number + '}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "flight_hours"]
    assert client.get("/aircraft").json() == []


def test_metadata_persistence(tmp_path):
    path = tmp_path / "aircraft.db"
    with TestClient(create_app(path)) as client:
        response = client.post("/aircraft", json={
            **PAYLOAD, "manufacturer": "Boeing", "flight_hours": 1234.5
        })
        assert response.status_code == 201
        aircraft = response.json()
    with open_connection(path) as connection:
        row = connection.execute("SELECT manufacturer, flight_hours FROM aircraft").fetchone()
        assert dict(row) == {"manufacturer": "Boeing", "flight_hours": 1234.5}
    with TestClient(create_app(path)) as client:
        assert client.get("/aircraft").json() == [aircraft]


@pytest.mark.parametrize("existing_column", [None, "manufacturer", "flight_hours"])
def test_legacy_database_migration(tmp_path, existing_column):
    path = tmp_path / "legacy.db"
    created_at = "2026-01-01T00:00:00Z"
    with sqlite3.connect(path) as connection:
        connection.execute("""
            CREATE TABLE aircraft (
                tail_number TEXT PRIMARY KEY NOT NULL,
                model_number TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        connection.execute(
            "INSERT INTO aircraft (tail_number, model_number, created_at) VALUES (?, ?, ?)",
            (PAYLOAD["tail_number"], PAYLOAD["model_number"], created_at),
        )
        if existing_column == "manufacturer":
            connection.execute("ALTER TABLE aircraft ADD COLUMN manufacturer TEXT")
            connection.execute("UPDATE aircraft SET manufacturer = 'Boeing'")
        elif existing_column == "flight_hours":
            connection.execute("ALTER TABLE aircraft ADD COLUMN flight_hours REAL")
            connection.execute("UPDATE aircraft SET flight_hours = 50.5")

    expected = {
        **PAYLOAD,
        "created_at": created_at,
        "manufacturer": "Boeing" if existing_column == "manufacturer" else None,
        "flight_hours": 50.5 if existing_column == "flight_hours" else None,
    }
    # Repeated lifespans must neither add duplicate columns nor overwrite data.
    for _ in range(2):
        with TestClient(create_app(path)) as client:
            assert client.get("/aircraft").json() == [expected]
    with TestClient(create_app(path)) as client:
        response = client.post("/aircraft", json={
            **PAYLOAD, "tail_number": "N999ZZ", "manufacturer": "Airbus", "flight_hours": 0
        })
        assert response.status_code == 201
        assert len(client.get("/aircraft").json()) == 2


@pytest.mark.parametrize("manufacturer,flight_hours", [
    ("", 0), (" " * 3, 0), ("A" * 101, 0), (" Boeing ", 0),
    ("Boeing", -1), ("Boeing", float("inf")), ("Boeing", "invalid"),
])
def test_metadata_database_constraints(application, client, manufacturer, flight_hours):
    with open_connection(application.state.database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO aircraft "
                "(tail_number, model_number, created_at, manufacturer, flight_hours) "
                "VALUES (?, ?, ?, ?, ?)",
                ("N123AB", "B737", "2026-01-01T00:00:00Z", manufacturer, flight_hours),
            )
