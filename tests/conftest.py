import pytest
from fastapi.testclient import TestClient

from app.database import open_connection
from app.dependencies import get_connection
from app.main import create_app


@pytest.fixture
def application(tmp_path):
    database_path = tmp_path / "aircraft.db"
    application = create_app(database_path)
    application.state.test_connection_calls = 0

    def override_connection():
        application.state.test_connection_calls += 1
        with open_connection(database_path) as connection:
            yield connection

    application.dependency_overrides[get_connection] = override_connection
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(application):
    with TestClient(application) as client:
        yield client
