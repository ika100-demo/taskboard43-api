---
spec_id: 001-create-and-list-tasks-in-memory
shape: service-python
spec_hash: a15a104488d6
summary: In-memory task store with POST /tasks and GET /tasks, bounded at 10,000 tasks
tasks:
  - id: t1
    title: Add in-memory TaskStore with capacity limit
    files: [src/taskboard43_api/tasks/__init__.py, src/taskboard43_api/tasks/store.py, tests/test_task_store.py]
    covers: [AC-001.3, AC-001.4, AC-001.7]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Add POST /tasks and GET /tasks routes and wire them into the app
    files: [src/taskboard43_api/tasks/__init__.py, src/taskboard43_api/tasks/schemas.py, src/taskboard43_api/tasks/routes.py, src/taskboard43_api/main.py, tests/test_task_schemas.py]
    covers: [AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7]
    parallel_safe: true
    depends_on: [t1]
    done: true
---

# Plan — 001 Create and list tasks in memory

Design and contract: [design.md](design.md). No new packages (FastAPI, Pydantic v2 and structlog are
already dependencies), no gitops change (no new port, env var or probe), no ADR.

## t1 — Add in-memory TaskStore with capacity limit

**Files:** src/taskboard43_api/tasks/__init__.py, src/taskboard43_api/tasks/store.py, tests/test_task_store.py
**Covers:** AC-001.3, AC-001.4, AC-001.7
**Goal:** a thread-safe, ordered, bounded in-memory store with the exact interface in design.md
("Store interface"), so the routes and the acceptance tests can rely on it.

**Implementation notes:**
- `store.py`: `MAX_TASKS: Final = 10_000`, frozen dataclass `Task(id, title, due_date)`, `TaskLimitReachedError`, `TaskStore`, module-level singleton and `get_task_store()`.
- `TaskStore` holds a `list[Task]` and a `threading.Lock`; `add` checks `len >= max_tasks` and appends under the same lock, raises `TaskLimitReachedError` (carrying `max_tasks`) when full.
- `id = uuid.uuid4().hex`.
- `list()` returns a copy in insertion order; `clear()` empties; `__len__`.
- `__init__.py` re-exports `Task`, `TaskStore`, `TaskLimitReachedError`, `MAX_TASKS`, `get_task_store` (t2 adds `router`).
- Unit tests: order preserved, empty store lists `[]`, ids unique, limit raises and leaves length unchanged (use a small `max_tasks` plus one test at the default 10,000), `clear()`, `get_task_store()` returns the same instance.
- mypy strict clean.

**Done when:** `tests/test_task_store.py` passes and `devbox run quality` is clean.

## t2 — Add POST /tasks and GET /tasks routes and wire them into the app

**Files:** src/taskboard43_api/tasks/__init__.py, src/taskboard43_api/tasks/schemas.py, src/taskboard43_api/tasks/routes.py, src/taskboard43_api/main.py, tests/test_task_schemas.py
**Covers:** AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7
**Goal:** expose the store over HTTP exactly as the contract in design.md states: 201/200/422/409,
bodies and field names.

**Implementation notes:**
- `schemas.py`: `TaskCreate` with `title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]` and `due_date: date | None = None`; a `field_validator("due_date", mode="before")` that passes `None`, rejects non-`str` and strings not matching `^\d{4}-\d{2}-\d{2}$` with `ValueError("due_date must be a calendar date in YYYY-MM-DD form")`, then `date.fromisoformat` (an invalid day such as `2027-02-30` raises the same message). Extra fields ignored (default).
- `TaskOut`: `id: str`, `title: str`, `due_date: date | None` (serialises as `"YYYY-MM-DD"` / `null`); `from_task(Task)` classmethod.
- `routes.py`: `router = APIRouter(tags=["tasks"])`; `POST /tasks` (`status_code=201`, `response_model=TaskOut`) and `GET /tasks` (`response_model=list[TaskOut]`); both take `store: Annotated[TaskStore, Depends(get_task_store)]`; sync `def` handlers.
- On `TaskLimitReachedError` raise `HTTPException(409, detail=f"Task limit of {max_tasks} reached")`.
- structlog: `task_created` (`task_id`, `has_due_date`), warning `task_limit_reached`; never log titles.
- `__init__.py`: add `router` to the re-exports.
- `main.py`: `app.include_router(tasks_router)` after the middleware setup; nothing else changes.
- Unit tests `tests/test_task_schemas.py`: title trimming and bounds (200 ok, 201 fails, whitespace-only fails), due-date accepted (`2027-01-15`, past date, `None`) and rejected (`2027-02-30`, `15.01.2027`, `2027-01-15T10:00:00`, an integer).

**Done when:** the acceptance tests for AC-001.1 to AC-001.7 pass in-process (`devbox run test`),
`tests/test_task_schemas.py` passes, and `devbox run quality` is clean.
