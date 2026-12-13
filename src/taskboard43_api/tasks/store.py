"""Thread-safe, ordered, bounded in-memory task store."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Final, Protocol

import structlog
from fastapi import Depends
from sqlalchemy import func, insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from taskboard43_api.db import (
    TASK_LIMIT_LOCK,
    Database,
    StorageUnavailableError,
    get_database,
    tasks,
)

logger = structlog.get_logger(__name__)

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


class TaskRepository(Protocol):
    """The add/list interface the routes depend on."""

    def add(self, title: str, due_date: date | None) -> Task: ...

    def list(self) -> list[Task]: ...


class PostgresTaskStore:
    """Tasks in Postgres, listed in creation order; the limit holds across instances."""

    def __init__(self, db: Database, max_tasks: int = MAX_TASKS) -> None:
        self._db = db
        self._max_tasks = max_tasks

    def add(self, title: str, due_date: date | None) -> Task:
        self._db.ensure_schema()
        task = Task(id=uuid.uuid4().hex, title=title, due_date=due_date)
        try:
            with self._db.engine.begin() as conn:
                conn.execute(select(func.pg_advisory_xact_lock(TASK_LIMIT_LOCK)))
                count = conn.scalar(select(func.count()).select_from(tasks))
                if (count or 0) >= self._max_tasks:
                    raise TaskLimitReachedError(self._max_tasks)
                conn.execute(
                    insert(tasks).values(id=task.id, title=task.title, due_date=task.due_date)
                )
        except (DBAPIError, PoolTimeoutError) as exc:
            raise self._unavailable("add", exc) from exc
        return task

    def list(self) -> list[Task]:
        self._db.ensure_schema()
        try:
            with self._db.engine.connect() as conn:
                rows = conn.execute(
                    select(tasks.c.id, tasks.c.title, tasks.c.due_date).order_by(tasks.c.seq)
                ).all()
        except (DBAPIError, PoolTimeoutError) as exc:
            raise self._unavailable("list", exc) from exc
        return [Task(id=r.id, title=r.title, due_date=r.due_date) for r in rows]

    @staticmethod
    def _unavailable(operation: str, exc: Exception) -> StorageUnavailableError:
        logger.warning("task_storage_unavailable", operation=operation, error=type(exc).__name__)
        return StorageUnavailableError("Task storage is unavailable")


_stores: dict[int, tuple[Database, PostgresTaskStore]] = {}
_stores_lock = threading.Lock()


def get_task_store(
    db: Annotated[Database | None, Depends(get_database)] = None,
) -> PostgresTaskStore:
    """One store per Database object (keeps spec 001's singleton behaviour)."""
    database = db if db is not None else get_database()
    with _stores_lock:
        cached = _stores.get(id(database))
        if cached is None or cached[0] is not database:
            cached = (database, PostgresTaskStore(database))
            _stores[id(database)] = cached
        return cached[1]
