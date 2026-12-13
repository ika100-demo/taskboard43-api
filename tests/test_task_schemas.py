"""Unit tests for the task request schemas."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from taskboard43_api.tasks.schemas import TaskCreate


def test_title_is_trimmed() -> None:
    assert TaskCreate(title="  Buy milk  ").title == "Buy milk"


def test_title_200_chars_ok() -> None:
    assert len(TaskCreate(title="a" * 200).title) == 200


@pytest.mark.parametrize("title", ["a" * 201, "", "   "])
def test_bad_titles_rejected(title: str) -> None:
    with pytest.raises(ValidationError):
        TaskCreate(title=title)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("2027-01-15", date(2027, 1, 15)), ("2000-01-01", date(2000, 1, 1)), (None, None)],
)
def test_due_date_accepted(raw: str | None, expected: date | None) -> None:
    assert TaskCreate(title="x", due_date=raw).due_date == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("raw", ["2027-02-30", "15.01.2027", "2027-01-15T10:00:00", 20270115])
def test_due_date_rejected(raw: Any) -> None:
    with pytest.raises(ValidationError, match="due_date must be a calendar date"):
        TaskCreate(title="x", due_date=raw)
