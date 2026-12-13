# Design — 001 Create and list tasks in memory

## Decisions

- Tasks live in one process-wide `TaskStore` (an ordered `list` guarded by a `threading.Lock`), reached by the routes only through the FastAPI dependency `get_task_store()`. Sync routes run in FastAPI's thread pool, so the lock keeps the capacity check and the append atomic (AC-001.7). The dependency gives tests one documented seam to swap in a fresh or pre-filled store, and a later persistence spec replaces the store behind it without touching the routes. Feature-local, no ADR.
- `id` is `uuid.uuid4().hex` (32 lowercase hex characters): opaque, unique for the process lifetime, no counter state to protect (A4).
- The 10,000-task limit is the module constant `MAX_TASKS = 10_000`, passed to `TaskStore(max_tasks=...)`; not an environment variable, because the spec fixes the number and offers no operator knob (A7).
- `due_date` is validated by a `mode="before"` validator that accepts only a `str` matching `^\d{4}-\d{2}-\d{2}$` and then `date.fromisoformat`. Pydantic's lax `date` parsing alone would accept Unix timestamps and zero-time date-times, which AC-001.6 / A2 exclude.
- The title uses `StringConstraints(strip_whitespace=True, min_length=1, max_length=200)`, so trimming happens before the length check and the stored value is trimmed (A1). Non-string titles are rejected by Pydantic's v2 string type (no int-to-str coercion).
- Validation errors stay FastAPI's native 422 (A6); extra request fields are ignored (Pydantic default `extra="ignore"`, A8).
- Routes live in a new `APIRouter` in `taskboard43_api/tasks/`, included by `main.py`, rather than in `main.py` itself: keeps `main.py` as wiring only.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard43_api/tasks/__init__.py` | package; re-exports `router`, `get_task_store`, `TaskStore` | new |
| `src/taskboard43_api/tasks/store.py` | `Task` dataclass, `TaskStore`, `TaskLimitReachedError`, `MAX_TASKS`, `get_task_store()` | new |
| `src/taskboard43_api/tasks/schemas.py` | `TaskCreate`, `TaskOut` Pydantic models and validators | new |
| `src/taskboard43_api/tasks/routes.py` | `APIRouter` with `POST /tasks`, `GET /tasks` | new |
| `src/taskboard43_api/main.py` | `app.include_router(tasks.router)` | changed |

### Store interface (for tests and later specs)

```python
MAX_TASKS: Final = 10_000

@dataclass(frozen=True)
class Task:
    id: str
    title: str
    due_date: date | None

class TaskLimitReachedError(Exception): ...

class TaskStore:
    def __init__(self, max_tasks: int = MAX_TASKS) -> None: ...
    def add(self, title: str, due_date: date | None) -> Task:   # raises TaskLimitReachedError when len == max_tasks
    def list(self) -> list[Task]:                                # copy, creation order, oldest first
    def clear(self) -> None:
    def __len__(self) -> int: ...

def get_task_store() -> TaskStore:   # returns the module-level singleton
```

Test isolation: an acceptance test that needs an empty or pre-filled store sets
`app.dependency_overrides[get_task_store] = lambda: store` with its own `TaskStore()` (and removes the
override afterwards), or calls `get_task_store().clear()`. For AC-001.7 a test fills a `TaskStore` with
10,000 `add(...)` calls directly, then overrides the dependency.

## Contract

All bodies are `application/json`. No authentication (spec non-goal).

### `POST /tasks`

Request:

```json
{"title": "Buy milk", "due_date": "2027-01-15"}
```

| Field | Type | Rule |
|---|---|---|
| `title` | string, required | trimmed; 1..200 characters after trimming; stored trimmed (AC-001.5, A1) |
| `due_date` | string or `null`, optional | `YYYY-MM-DD`, a real calendar date; past dates accepted; absent or `null` means no due date (AC-001.2, AC-001.6, A2) |
| any other field | — | ignored (A8) |

Responses:

- `201 Created` — the created task (AC-001.1, AC-001.2):
  ```json
  {"id": "3f2a9c...e1", "title": "Buy milk", "due_date": "2027-01-15"}
  ```
  `id`: string, 32 lowercase hex characters, opaque. `due_date`: `"YYYY-MM-DD"` or `null` (always present, A3).
- `422 Unprocessable Entity` — FastAPI native validation error (AC-001.5, AC-001.6):
  ```json
  {"detail": [{"type": "string_too_short", "loc": ["body", "title"], "msg": "...", "input": "  "}]}
  ```
  The offending field is named by the last element of `loc` (`"title"` or `"due_date"`). `type` values: missing title `missing`; empty/whitespace title `string_too_short`; title over 200 `string_too_long`; non-string title `string_type`; bad due date `value_error` (from the validator, `msg` contains `"due_date must be a calendar date in YYYY-MM-DD form"`). A body that is not a JSON object yields `loc: ["body"]`. No task is stored.
- `409 Conflict` — store already holds 10,000 tasks (AC-001.7):
  ```json
  {"detail": "Task limit of 10000 reached"}
  ```
  No task is stored.

### `GET /tasks`

- `200 OK` — JSON array of every task in creation order, oldest first; `[]` when none (AC-001.3, AC-001.4):
  ```json
  [{"id": "...", "title": "A", "due_date": null}, {"id": "...", "title": "B", "due_date": "2027-01-15"}]
  ```
  No query parameters, no pagination (A5).

### Smoke tests (AC-001.1, AC-001.3)

Both write, so they carry `@pytest.mark.smoke` and `@pytest.mark.writes` and run only in dev. Titles are
`smoke-<uuid>-A` etc. Because other data may exist and each replica holds its own tasks (non-goal), the
AC-001.3 smoke test asserts that its own three tasks appear in `GET /tasks` in creation order, not that the
list holds exactly three; the exact-three check is the in-process acceptance test. A read-only smoke check
for staging/prod: `GET /tasks` answers 200 with a JSON array.

## Observability

`POST /tasks` logs `task_created` (structlog, fields `task_id`, `has_due_date`) and `task_limit_reached`
at warning level on 409. Titles are not logged. Existing `MetricsMiddleware` covers request metrics.

## Data

In memory only: `list[Task]` inside `TaskStore`, max 10,000 entries (about a few MB at 200-char titles).
Lost on restart; per replica (spec non-goal).
