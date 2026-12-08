import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS aircraft (
    tail_number TEXT PRIMARY KEY NOT NULL
        CHECK (length(tail_number) BETWEEN 1 AND 20
               AND tail_number NOT GLOB '*[^A-Z0-9-]*'),
    model_number TEXT NOT NULL
        CHECK (length(model_number) BETWEEN 1 AND 10
               AND model_number = trim(model_number)),
    created_at TEXT NOT NULL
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
