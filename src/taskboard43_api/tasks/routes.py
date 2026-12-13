"""HTTP routes for creating and listing tasks."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException

from taskboard43_api.tasks.schemas import TaskCreate, TaskOut
from taskboard43_api.tasks.store import TaskLimitReachedError, TaskStore, get_task_store

router = APIRouter(tags=["tasks"])
logger = structlog.get_logger(__name__)

StoreDep = Annotated[TaskStore, Depends(get_task_store)]


@router.post("/tasks", status_code=201, response_model=TaskOut)
def create_task(payload: TaskCreate, store: StoreDep) -> TaskOut:
    try:
        task = store.add(payload.title, payload.due_date)
    except TaskLimitReachedError as exc:
        logger.warning("task_limit_reached", max_tasks=exc.max_tasks)
        raise HTTPException(
            status_code=409, detail=f"Task limit of {exc.max_tasks} reached"
        ) from exc
    logger.info("task_created", task_id=task.id, has_due_date=task.due_date is not None)
    return TaskOut.from_task(task)


@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(store: StoreDep) -> list[TaskOut]:
    return [TaskOut.from_task(t) for t in store.list()]
