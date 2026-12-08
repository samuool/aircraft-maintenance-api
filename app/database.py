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


SEVERITY_COLUMN = "TEXT NOT NULL DEFAULT 'medium' CHECK (severity IN ('low', 'medium', 'high'))"

ISSUES_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS issues (
    id TEXT PRIMARY KEY NOT NULL,
    tail_number TEXT NOT NULL REFERENCES aircraft(tail_number) ON DELETE CASCADE,
    title TEXT NOT NULL
        CHECK (length(title) BETWEEN 1 AND 200 AND title = trim(title)),
    description TEXT NOT NULL
        CHECK (length(description) BETWEEN 1 AND 5000 AND description = trim(description)),
    estimated_cost REAL NOT NULL
        CHECK (typeof(estimated_cost) IN ('integer', 'real')
               AND estimated_cost >= 0 AND estimated_cost <= 1.7976931348623157e308),
    estimated_manhours REAL NOT NULL
        CHECK (typeof(estimated_manhours) IN ('integer', 'real')
               AND estimated_manhours >= 0 AND estimated_manhours <= 1.7976931348623157e308),
    severity {SEVERITY_COLUMN},
    scheduled TIMESTAMP,
    completed TIMESTAMP CHECK (completed IS NULL OR scheduled IS NOT NULL)
)
"""


@contextmanager
def open_connection(path: Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(path, autocommit=True, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    try:
        # SQLite ignores this pragma inside a transaction.
        connection.execute("PRAGMA foreign_keys = ON")
        connection.autocommit = False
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
        connection.execute(ISSUES_SCHEMA)
        issue_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(issues)")
        }
        if "severity" not in issue_columns:
            connection.execute(f"ALTER TABLE issues ADD COLUMN severity {SEVERITY_COLUMN}")
        if "scheduled" not in issue_columns:
            connection.execute("ALTER TABLE issues ADD COLUMN scheduled TIMESTAMP")
        if "completed" not in issue_columns:
            connection.execute(
                "ALTER TABLE issues ADD COLUMN completed TIMESTAMP "
                "CHECK (completed IS NULL OR scheduled IS NOT NULL)"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_issues_tail_number ON issues(tail_number)"
        )
