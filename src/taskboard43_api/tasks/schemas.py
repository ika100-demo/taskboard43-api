"""Request and response models for the task endpoints."""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints, field_validator

from taskboard43_api.tasks.store import Task

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_MESSAGE = "due_date must be a calendar date in YYYY-MM-DD form"


class TaskCreate(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    due_date: date | None = None

    @field_validator("due_date", mode="before")
    @classmethod
    def _parse_due_date(cls, value: Any) -> date | None:
        if value is None:
            return None
        if not isinstance(value, str) or not _DATE_RE.match(value):
            raise ValueError(_DATE_MESSAGE)
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(_DATE_MESSAGE) from None


class TaskOut(BaseModel):
    id: str
    title: str
    due_date: date | None

    @classmethod
    def from_task(cls, task: Task) -> TaskOut:
        return cls(id=task.id, title=task.title, due_date=task.due_date)
