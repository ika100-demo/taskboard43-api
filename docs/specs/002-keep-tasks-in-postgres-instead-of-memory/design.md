# Design — 002 Keep tasks in Postgres instead of memory

## Decisions

- Postgres is reached through **SQLAlchemy 2 Core (sync) on psycopg 3** (`sqlalchemy>=2.0.36`, `psycopg[binary]>=3.2`). The routes stay sync `def` (FastAPI thread pool), so a sync engine fits the existing code. SQLAlchemy's pool gives pre-ping and discard-on-failure out of the box (system "Timeouts"). `psycopg[binary]` bundles libpq, so the slim runtime image needs no apt package. No ORM: one table, two queries. This outlives the feature, so it needs an ADR. It could not be created in this run (no shell). Create it with `cplat adr add postgres-task-storage --decision "Tasks live in Postgres via SQLAlchemy Core on psycopg 3; the app creates its schema itself; tests run against a real Postgres"` and fill in its sections from this list.
- **The app creates its schema itself, with no migration tool** (AC-002.3). It runs `CREATE TABLE IF NOT EXISTS` under a transaction-scoped advisory lock, so two instances that start together do not race on the DDL. It runs once at startup, best-effort, and again lazily before the first task query when startup could not reach the database. Alembic would add a tool and a migration step for a single table that nothing alters yet. A later spec that changes the table introduces it.
- **Order comes from a database identity column** `seq BIGINT GENERATED ALWAYS AS IDENTITY`, not from timestamps (follows the note). Inserts are serialized by the limit lock below, so `seq` order equals commit order across instances (AC-002.2).
- **The 10,000 limit is one transaction**: `pg_advisory_xact_lock(TASK_LIMIT_LOCK)`, then `SELECT count(*)`, then `INSERT` (follows the note). A second instance waits on the lock, so the two cannot both pass the limit (AC-002.5). The lock is released on commit or rollback, so a lost connection cannot leave it held.
- `id` stays `uuid.uuid4().hex`, generated in Python: opaque, unique across instances, and the same 32-hex form spec 001's tests assert.
- **The in-memory `TaskStore` is kept unchanged** as the test double behind the existing `get_task_store` seam. Spec 001's acceptance tests override the dependency with it and keep passing without edits. A new `PostgresTaskStore` with the same `add`/`list` interface is what `get_task_store()` now returns. `get_task_store` itself depends on `get_database`, so overriding `get_database` alone switches the database. In-memory tasks are not migrated (follows the note).
- **Config comes only from the environment** (follows the note). `DATABASE_URL` is used when set. `postgres://` and `postgresql://` are rewritten to `postgresql+psycopg://`. When it is unset, the URL is `postgresql+psycopg://` with no host, so libpq reads `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` and `PGPASSWORD` itself. Any other scheme raises `ValueError` naming the scheme, never the URL. The URL is never logged (credentials).
- **Storage errors become one domain error.** SQLAlchemy `DBAPIError` (which covers `OperationalError`, `InterfaceError` and a statement-timeout `QueryCanceled`) and the pool's `sqlalchemy.exc.TimeoutError` are wrapped into `StorageUnavailableError`. The routes map it to `503 {"detail": "Task storage is unavailable"}`, the same way they map the 409 (AC-002.6).
- **Readiness uses a separate probe engine** with `NullPool`, `connect_timeout=2` and `statement_timeout=2000`: a fresh connection per probe, so a stale pooled connection can never fake readiness and the 2 s bound holds (AC-002.7). `/health` stays free of the database.
- **Tests run against a real Postgres.** The `postgres_url` fixture uses `TEST_DATABASE_URL` when it is set (self-hosted runners without Docker, or a local Postgres). Otherwise it starts a `postgres:16-alpine` container through `testcontainers[postgres]` (dev dependency). GitHub-hosted runners have Docker. SQLite would not exercise the advisory lock, the identity column or psycopg's errors. Without Docker and without `TEST_DATABASE_URL`, the database tests fail. They never skip, because a skip would hide an unbuilt criterion.
- Known limit: the 5 s bound holds when the database refuses or closes connections (pod down, service without endpoints). If the database host silently drops packets, a connection already in the pool can take up to about 7 s. TCP keepalives (idle 5 s, interval 1 s, count 2) end that wait. A client-side deadline was not added for this case.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard43_api/db.py` | `database_url_from_env()`, `Database` (engines, `ensure_schema`, `ping`, `dispose`), `StorageUnavailableError`, the `tasks` table, `get_database()` | new |
| `src/taskboard43_api/tasks/store.py` | adds `PostgresTaskStore`; `get_task_store()` returns `PostgresTaskStore` on `get_database`; the in-memory `TaskStore` stays | changed |
| `src/taskboard43_api/tasks/routes.py` | maps `StorageUnavailableError` to 503 | changed |
| `src/taskboard43_api/tasks/__init__.py` | re-exports `PostgresTaskStore` | changed |
| `src/taskboard43_api/main.py` | lifespan: best-effort `ensure_schema()` at startup and `dispose()` at shutdown; `/ready` pings the database | changed |
| `tests/conftest.py` | `postgres_url`, `database` and `contract_send` fixtures | changed |

### Interfaces

```python
# db.py
TASKS_TABLE: Final = "tasks"
SCHEMA_LOCK: Final = 4_300_201       # pg advisory lock keys (bigint constants)
TASK_LIMIT_LOCK: Final = 4_300_202
tasks: sqlalchemy.Table              # the table in "Data"

class StorageUnavailableError(Exception): ...

def database_url_from_env() -> str: ...   # DATABASE_URL normalised, or "postgresql+psycopg://" (libpq reads PG*)

class Database:
    def __init__(self, url: str) -> None: ...          # builds both engines; never connects
    engine: sqlalchemy.Engine                          # task queries
    def ensure_schema(self) -> None: ...               # idempotent; no-op once it succeeded in this object;
                                                       # raises StorageUnavailableError
    def ping(self) -> bool: ...                        # SELECT 1 on the probe engine; False on any DB error
    def dispose(self) -> None: ...

def get_database() -> Database: ...   # process singleton, built from database_url_from_env() on first call

# tasks/store.py (added)
class PostgresTaskStore:
    def __init__(self, db: Database, max_tasks: int = MAX_TASKS) -> None: ...
    def add(self, title: str, due_date: date | None) -> Task: ...
        # raises TaskLimitReachedError (409) or StorageUnavailableError (503); nothing committed on either
    def list(self) -> list[Task]: ...                  # ORDER BY seq; raises StorageUnavailableError

def get_task_store(db: Annotated[Database, Depends(get_database)]) -> PostgresTaskStore: ...
```

Main engine: `create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_timeout=2, pool_recycle=1800, connect_args={"connect_timeout": 3, "options": "-c statement_timeout=5000", "keepalives": 1, "keepalives_idle": 5, "keepalives_interval": 1, "keepalives_count": 2})`.
Probe engine: same URL, `poolclass=NullPool`, `connect_args={"connect_timeout": 2, "options": "-c statement_timeout=2000"}`.

`add` pseudocode:

```
db.ensure_schema()
with engine.begin() as conn:                                   # one transaction
    conn.execute(select(func.pg_advisory_xact_lock(TASK_LIMIT_LOCK)))
    if conn.scalar(select(func.count()).select_from(tasks)) >= max_tasks: raise TaskLimitReachedError(max_tasks)
    conn.execute(insert(tasks).values(id=uuid4().hex, title=title, due_date=due_date))
return Task(...)
# DBAPIError / sqlalchemy.exc.TimeoutError -> StorageUnavailableError (raise ... from exc)
```

### Test fixtures (binding for testers; `tests/conftest.py`, task t1)

- `postgres_url` (session scope) → `str`: a `postgresql+psycopg://` URL. It is `TEST_DATABASE_URL` when set, otherwise a session-wide `postgres:16-alpine` testcontainer.
- `database` (function scope) → `Database`. It is built on `postgres_url` and runs `ensure_schema()` and `TRUNCATE tasks RESTART IDENTITY`. It sets `app.dependency_overrides[get_database] = lambda: database`, yields, then removes the override and calls `dispose()`. After t2, the routes then use `PostgresTaskStore` on this database. A test that needs a database without the table runs `DROP TABLE IF EXISTS tasks` through `database.engine`, then overrides `get_database` with a fresh `Database(postgres_url)`.
- `contract_send` (override) sends to `TestClient(app)` with `get_task_store` overridden by the in-memory `TaskStore()`. The contract rules check validation only, so the contract test needs no database.

The tests test the following through these fixtures or their own harness:
- **AC-002.1 / AC-002.2 (processes):** start the API as `sys.executable -m uvicorn taskboard43_api.main:app --port <free>` subprocesses with `DATABASE_URL=<postgres_url>`. Wait for `/health`. Stop one and start a new one (AC-002.1), or run two at once (AC-002.2).
- **AC-002.5:** pre-fill in one statement: `INSERT INTO tasks (id, title, due_date) SELECT md5(g::text), 'task ' || g, NULL FROM generate_series(1, 10000) g`.
- **AC-002.6 / AC-002.7 (database down and back):** put a test-owned TCP forwarder between the API and Postgres. "Down" closes its listener and every forwarded socket. "Up" listens again on the same port. Run the API, as a subprocess or in-process with `Database(<forwarder url>)` overriding `get_database`, against the forwarder's port. Assert the 503 arrives within 5 s.

## Contract

Unchanged from spec 001 for `POST /tasks` and `GET /tasks`: fields, 201/200, the oldest-first order, the 422 bodies and `type` codes, and the 409 (AC-002.4, AC-002.5). See [../001-create-and-list-tasks-in-memory/design.md](../001-create-and-list-tasks-in-memory/design.md#contract). The system contract in spec.md is binding. Additions:

- `GET /tasks`, `POST /tasks` → `503` `{"detail": "Task storage is unavailable"}` when the database cannot be reached or a statement exceeds 5 s. It arrives within 5 s, and a failed `POST` stores nothing (AC-002.6).
- `GET /ready` → `200 {"status": "ready"}` when `SELECT 1` succeeds within 2 s; `503 {"status": "unavailable"}` otherwise (AC-002.7).
- `GET /health` → `200 {"status": "ok"}` always; it never touches the database (AC-002.7).
- `id` is still 32 lowercase hex characters, unique across instances and restarts (AC-002.1, AC-002.2).
- Startup never fails because of the database. The process starts, `/health` answers 200, and the schema is created on the first successful task call (AC-002.3, AC-002.7).

Environment (documented in `docs/env-vars.md`):

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | unset | `postgresql://host:5432/<db>` form; credentials come from the injected value; rewritten to the psycopg driver |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` | unset | read by libpq when `DATABASE_URL` is unset |
| `TEST_DATABASE_URL` | unset | tests only: use this Postgres instead of a testcontainer |

## Data

Table `tasks`, created by `Database.ensure_schema()`:

```sql
CREATE TABLE IF NOT EXISTS tasks (
    seq      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,  -- creation order (AC-002.2)
    id       TEXT NOT NULL UNIQUE,                             -- uuid4 hex
    title    VARCHAR(200) NOT NULL,                            -- already trimmed and validated
    due_date DATE NULL
);
```

The schema is created under `pg_advisory_xact_lock(SCHEMA_LOCK)`. `GET /tasks` runs `SELECT id, title, due_date FROM tasks ORDER BY seq`. At most 10,000 rows. No migration of in-memory tasks.

## Observability

structlog events, never with the title or the URL:
- `task_created` and `task_limit_reached`: unchanged.
- `task_storage_unavailable` (warning): `operation` (`list`/`add`/`ensure_schema`) and `error` (the exception class name).
- `schema_ready` (info): once per process.
- `ready_check_failed` (warning): `error`.
