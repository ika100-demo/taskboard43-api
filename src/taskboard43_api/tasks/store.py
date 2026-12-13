"""Thread-safe, ordered, bounded in-memory task store."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Final

MAX_TASKS: Final = 10_000


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    due_date: date | None


class TaskLimitReachedError(Exception):
    """Raised when the store already holds the maximum number of tasks."""

    def __init__(self, max_tasks: int) -> None:
        super().__init__(f"Task limit of {max_tasks} reached")
        self.max_tasks = max_tasks


class TaskStore:
    def __init__(self, max_tasks: int = MAX_TASKS) -> None:
        self._max_tasks = max_tasks
        self._tasks: list[Task] = []
        self._lock = threading.Lock()

    def add(self, title: str, due_date: date | None) -> Task:
        with self._lock:
            if len(self._tasks) >= self._max_tasks:
                raise TaskLimitReachedError(self._max_tasks)
            task = Task(id=uuid.uuid4().hex, title=title, due_date=due_date)
            self._tasks.append(task)
            return task

    def list(self) -> list[Task]:
        with self._lock:
            return list(self._tasks)

    def clear(self) -> None:
        with self._lock:
            self._tasks.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._tasks)


_store = TaskStore()


def get_task_store() -> TaskStore:
    return _store
