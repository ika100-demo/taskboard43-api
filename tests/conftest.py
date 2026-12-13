"""Shared pytest fixtures."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from taskboard43_api.main import app


@pytest.fixture()
def client(database: Any) -> TestClient:
    """A TestClient for the FastAPI application, wired to the test Postgres."""
    return TestClient(app)


def _psycopg_url(url: str) -> str:
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """A `postgresql+psycopg://` URL of a real Postgres.

    `TEST_DATABASE_URL` when set, else a session-wide postgres:16-alpine testcontainer.
    Never skips: without Docker and without TEST_DATABASE_URL the dependent tests fail.
    """
    configured = os.environ.get("TEST_DATABASE_URL")
    if configured:
        yield _psycopg_url(configured)
        return
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver="psycopg") as container:
        yield _psycopg_url(container.get_connection_url())


@pytest.fixture()
def database(postgres_url: str) -> Iterator[Any]:
    """A `Database` on the test Postgres with an empty `tasks` table, wired into the app."""
    from sqlalchemy import text

    from taskboard43_api.db import Database, get_database

    db = Database(postgres_url)
    db.ensure_schema()
    with db.engine.begin() as conn:
        conn.execute(text("TRUNCATE tasks RESTART IDENTITY"))
    app.dependency_overrides[get_database] = lambda: db
    try:
        yield db
    finally:
        app.dependency_overrides.pop(get_database, None)
        db.dispose()


@pytest.fixture()
def contract_send() -> Iterator[Callable[[str, dict[str, Any]], tuple[int, Any]]]:
    """Send to the app in-process with the in-memory store: the rules check validation only."""
    from taskboard43_api.tasks import TaskStore, get_task_store

    fresh = TaskStore()
    app.dependency_overrides[get_task_store] = lambda: fresh
    http = TestClient(app)

    def send(endpoint: str, body: dict[str, Any]) -> tuple[int, Any]:
        method, path = endpoint.split(" ", 1)
        response = http.request(method, path, json=body)
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, response.text

    try:
        yield send
    finally:
        app.dependency_overrides.pop(get_task_store, None)
