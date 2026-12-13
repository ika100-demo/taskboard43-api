"""Acceptance tests for spec 001: create and list tasks in memory."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from taskboard43_api.main import app


@pytest.fixture()
def store() -> Iterator[Any]:
    """A fresh TaskStore wired into the app for one test."""
    from taskboard43_api.tasks import TaskStore, get_task_store

    fresh = TaskStore()
    app.dependency_overrides[get_task_store] = lambda: fresh
    try:
        yield fresh
    finally:
        app.dependency_overrides.pop(get_task_store, None)


@pytest.fixture()
def tasks_client(store: Any) -> TestClient:
    return TestClient(app)


def _error_fields(response: Any) -> list[str]:
    return [str(item["loc"][-1]) for item in response.json()["detail"]]


def test_create_task_returns_201_with_id(tasks_client: TestClient) -> None:  # AC-001.1
    payload = {"title": "Buy milk", "due_date": "2027-01-15"}
    response = tasks_client.post("/tasks", json=payload)
    assert response.status_code == 201
    body = response.json()
    assert isinstance(body["id"], str)
    assert re.fullmatch(r"[0-9a-f]{32}", body["id"])
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2027-01-15"


def test_create_task_without_due_date_has_null(tasks_client: TestClient) -> None:  # AC-001.2
    response = tasks_client.post("/tasks", json={"title": "Call Bob"})
    assert response.status_code == 201
    body = response.json()
    assert "due_date" in body
    assert body["due_date"] is None
    assert body["title"] == "Call Bob"


def test_list_returns_tasks_oldest_first(tasks_client: TestClient) -> None:  # AC-001.3
    for title in ("A", "B", "C"):
        assert tasks_client.post("/tasks", json={"title": title}).status_code == 201
    response = tasks_client.get("/tasks")
    assert response.status_code == 200
    items = response.json()
    assert [item["title"] for item in items] == ["A", "B", "C"]
    for item in items:
        assert set(item) >= {"id", "title", "due_date"}
    assert len({item["id"] for item in items}) == 3


def test_list_is_empty_without_tasks(tasks_client: TestClient) -> None:  # AC-001.4
    response = tasks_client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"due_date": "2027-01-15"},
        {"title": ""},
        {"title": "   "},
        {"title": "\t\n "},
        {"title": "x" * 201},
    ],
)
def test_invalid_title_is_422_and_creates_nothing(  # AC-001.5
    tasks_client: TestClient, payload: dict[str, Any]
) -> None:
    response = tasks_client.post("/tasks", json=payload)
    assert response.status_code == 422
    assert "title" in _error_fields(response)
    assert tasks_client.get("/tasks").json() == []


def test_title_at_limits_is_accepted_and_trimmed(tasks_client: TestClient) -> None:  # AC-001.5
    assert tasks_client.post("/tasks", json={"title": "x" * 200}).status_code == 201
    response = tasks_client.post("/tasks", json={"title": "  padded  "})
    assert response.status_code == 201
    assert response.json()["title"] == "padded"


@pytest.mark.parametrize(
    "due_date", ["2027-02-30", "15.01.2027", "2027-01-15T10:00:00", "tomorrow", ""]
)
def test_invalid_due_date_is_422_and_creates_nothing(  # AC-001.6
    tasks_client: TestClient, due_date: str
) -> None:
    response = tasks_client.post("/tasks", json={"title": "Bad date", "due_date": due_date})
    assert response.status_code == 422
    assert "due_date" in _error_fields(response)
    assert tasks_client.get("/tasks").json() == []


def test_task_limit_reached_is_409(store: Any, tasks_client: TestClient) -> None:  # AC-001.7
    for index in range(10_000):
        store.add(f"task {index}", None)
    response = tasks_client.post("/tasks", json={"title": "one too many"})
    assert response.status_code == 409
    assert "limit" in response.json()["detail"].lower()
    assert len(tasks_client.get("/tasks").json()) == 10_000
