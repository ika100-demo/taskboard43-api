"""Smoke tests for spec 001 (tasks): base URL only, own uniquely named data."""

from __future__ import annotations

import json
import urllib.request
import uuid
from typing import Any

import pytest


def _request(
    base: str, method: str, path: str, body: dict[str, Any] | None = None
) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        return response.status, json.load(response)


@pytest.mark.smoke
@pytest.mark.writes
def test_smoke_create_task(smoke_base_url: str) -> None:  # AC-001.1
    title = f"smoke-{uuid.uuid4()}"
    status, body = _request(
        smoke_base_url, "POST", "/tasks", {"title": title, "due_date": "2027-01-15"}
    )
    assert status == 201
    assert isinstance(body["id"], str)
    assert body["title"] == title
    assert body["due_date"] == "2027-01-15"


@pytest.mark.smoke
@pytest.mark.writes
def test_smoke_list_tasks_in_creation_order(smoke_base_url: str) -> None:  # AC-001.3
    run = uuid.uuid4()
    titles = [f"smoke-{run}-{suffix}" for suffix in ("A", "B", "C")]
    for title in titles:
        status, _ = _request(smoke_base_url, "POST", "/tasks", {"title": title})
        assert status == 201
    status, items = _request(smoke_base_url, "GET", "/tasks")
    assert status == 200
    mine = [item["title"] for item in items if item["title"] in titles]
    assert mine == titles


@pytest.mark.smoke
def test_smoke_list_tasks_is_readable(smoke_base_url: str) -> None:
    status, items = _request(smoke_base_url, "GET", "/tasks")
    assert status == 200
    assert isinstance(items, list)
