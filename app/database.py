import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

METADATA_COLUMNS = {
    "manufacturer": """TEXT CHECK (
        manufacturer IS NULL OR (
            typeof(manufacturer) = 'text'
            AND length(manufacturer) BETWEEN 1 AND 100
            AND manufacturer = trim(manufacturer)
        )
    )""",
    "flight_hours": """REAL CHECK (
        flight_hours IS NULL OR (
            typeof(flight_hours) IN ('integer', 'real')
            AND flight_hours >= 0
            AND flight_hours <= 1.7976931348623157e308
        )
    )""",
}

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS aircraft (
    tail_number TEXT PRIMARY KEY NOT NULL
        CHECK (length(tail_number) BETWEEN 1 AND 20
               AND tail_number NOT GLOB '*[^A-Z0-9-]*'),
    model_number TEXT NOT NULL
        CHECK (length(model_number) BETWEEN 1 AND 10
               AND model_number = trim(model_number)),
    created_at TEXT NOT NULL,
    manufacturer {METADATA_COLUMNS["manufacturer"]},
    flight_hours {METADATA_COLUMNS["flight_hours"]}
)
"""


@contextmanager
def open_connection(path: Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(path, autocommit=False, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open_connection(path) as connection:
        connection.execute(SCHEMA)
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(aircraft)")
        }
        for name, definition in METADATA_COLUMNS.items():
            if name not in columns:
                # Identifiers and definitions come exclusively from constants above.
                connection.execute(f"ALTER TABLE aircraft ADD COLUMN {name} {definition}")
