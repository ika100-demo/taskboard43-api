"""/ready follows the database; /health never does (AC-002.7)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from taskboard43_api.db import Database, get_database
from taskboard43_api.main import app

DEAD_URL = "postgresql+psycopg://u:p@127.0.0.1:1/db"


@pytest.fixture()
def dead_database() -> Iterator[Database]:
    db = Database(DEAD_URL)
    app.dependency_overrides[get_database] = lambda: db
    try:
        yield db
    finally:
        app.dependency_overrides.pop(get_database, None)
        db.dispose()


def test_ready_ok_with_database(client: TestClient, database: Any) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_503_when_database_down(dead_database: Database) -> None:
    http = TestClient(app)
    started = time.monotonic()
    response = http.get("/ready")
    assert time.monotonic() - started < 3
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_health_ok_when_database_down(dead_database: Database) -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_ok_with_database(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
