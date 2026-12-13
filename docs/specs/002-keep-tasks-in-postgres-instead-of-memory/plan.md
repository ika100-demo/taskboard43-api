---
spec_id: 002-keep-tasks-in-postgres-instead-of-memory
shape: service-python
spec_hash: fdd25f9cc2b9
summary: Tasks stored in Postgres (SQLAlchemy Core on psycopg 3), app-created schema, 503 and readiness when the database is down
tasks:
  - id: t0
    title: Add SQLAlchemy, psycopg and testcontainers dependencies
    files: [pyproject.toml, uv.lock]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
  - id: t1
    title: Add the Database module (config, engines, schema, ping) and Postgres test fixtures
    files: [src/taskboard43_api/db.py, tests/conftest.py, tests/test_db.py, docs/env-vars.md]
    covers: [AC-002.3, AC-002.6, AC-002.7]
    parallel_safe: true
    depends_on: [t0]
    done: true
  - id: t2
    title: Add PostgresTaskStore, route tasks through it and answer 503 when storage is down
    files: [src/taskboard43_api/tasks/store.py, src/taskboard43_api/tasks/routes.py, src/taskboard43_api/tasks/__init__.py, tests/test_postgres_task_store.py]
    covers: [AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6, AC-002.7]
    parallel_safe: true
    depends_on: [t1]
    done: true
  - id: t3
    title: Create the schema at startup and make /ready check the database
    files: [src/taskboard43_api/main.py, tests/test_ready.py]
    covers: [AC-002.3, AC-002.7]
    parallel_safe: true
    depends_on: [t1]
    done: true
---

# Plan — 002 Keep tasks in Postgres instead of memory

Design, contract and test fixtures: [design.md](design.md). No gitops change: the system plan already wires the
`postgres` resource (`DATABASE_URL`, `PG*`) into this component, and `/health` and `/ready` keep their paths.
The ADR for the storage choice still has to be created with `cplat adr add` (see design.md, Decisions).

## t0 — Add SQLAlchemy, psycopg and testcontainers dependencies

**Files:** pyproject.toml, uv.lock
**Covers:** none (packages only)
**Goal:** the packages t1 to t3 and the acceptance tests import are installed and locked.

**Implementation notes:**
- `[project] dependencies`: add `sqlalchemy>=2.0.36` and `psycopg[binary]>=3.2`.
- `[project.optional-dependencies] dev`: add `testcontainers[postgres]>=4.8`.
- Regenerate `uv.lock` through the devbox environment (`devbox shell` runs `uv sync`), never with `pip` or `uv add` directly.
- No code changes.

**Done when:** `devbox run audit` and `devbox run quality` are clean, and `import sqlalchemy, psycopg, testcontainers.postgres` works in `devbox shell`.

## t1 — Add the Database module (config, engines, schema, ping) and Postgres test fixtures

**Files:** src/taskboard43_api/db.py, tests/conftest.py, tests/test_db.py, docs/env-vars.md
**Covers:** AC-002.3, AC-002.6, AC-002.7
**Goal:** one module owns everything about the database connection, exactly as in design.md ("Interfaces"): URL from the environment, the pre-pinged task engine with its 3 s connect and 5 s statement timeouts, the probe engine, the idempotent locked schema creation, and the mapping of driver errors to `StorageUnavailableError`. It also adds the shared test fixtures the acceptance tests use.

**Implementation notes:**
- `database_url_from_env()`: `DATABASE_URL` with `postgres://` / `postgresql://` rewritten to `postgresql+psycopg://`, kept as is when already `postgresql+psycopg://`, `ValueError` naming only the scheme otherwise. When it is unset, return `postgresql+psycopg://` (libpq reads `PG*`).
- `Database.__init__` builds both engines with the exact arguments in design.md and never connects.
- `ensure_schema()`: one transaction, `pg_advisory_xact_lock(SCHEMA_LOCK)`, then `metadata.create_all(conn, checkfirst=True)` for the `tasks` table (`seq` identity PK, `id` text unique, `title` varchar(200), `due_date` date null). Guard it with a `threading.Lock` plus a done flag. Log `schema_ready` once. Wrap `DBAPIError` / `sqlalchemy.exc.TimeoutError` into `StorageUnavailableError` and log `task_storage_unavailable` (operation, error class).
- `ping()`: `SELECT 1` on the probe engine, `True`/`False`, logs `ready_check_failed` on failure; never raises.
- `get_database()`: lazily built process singleton. `dispose()` disposes both engines.
- Never log the URL or the title.
- `tests/conftest.py`: add `postgres_url` (session; `TEST_DATABASE_URL` or a `postgres:16-alpine` testcontainer, URL with the `postgresql+psycopg` driver) and `database` (function; `ensure_schema`, `TRUNCATE tasks RESTART IDENTITY`, overrides `get_database`, cleans up).
- `client` now requests `database`, so the existing `tests/test_health.py` (`/ready` → 200) stays green once t3 makes `/ready` check the database.
- Add the `contract_send` override that uses the in-memory `TaskStore` through `app.dependency_overrides[get_task_store]`.
- `tests/test_db.py`: URL rewriting (each scheme, unset, a bad scheme whose message does not contain the URL), `ensure_schema` twice and from two `Database` objects concurrently, `ping` true on `postgres_url` and false within 3 s on a closed port, and a `StorageUnavailableError` from a closed port.
- `docs/env-vars.md`: a "Database" section with `DATABASE_URL`, `PG*` and `TEST_DATABASE_URL` as in design.md, using credential-free example URLs.

**Done when:** `tests/test_db.py`, `tests/test_contract.py`, `tests/test_health.py` and spec 001's `tests/test_tasks.py` pass, and `devbox run quality` and `devbox run security` are clean.

## t2 — Add PostgresTaskStore, route tasks through it and answer 503 when storage is down

**Files:** src/taskboard43_api/tasks/store.py, src/taskboard43_api/tasks/routes.py, src/taskboard43_api/tasks/__init__.py, tests/test_postgres_task_store.py
**Covers:** AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6, AC-002.7
**Goal:** tasks are stored in and listed from Postgres in creation order. The limit is enforced across instances, and a database outage answers 503 with nothing stored.

**Implementation notes:**
- `store.py`: keep `Task`, `MAX_TASKS`, `TaskLimitReachedError` and the in-memory `TaskStore` unchanged (spec 001's tests use it as a double).
- Add `PostgresTaskStore(db, max_tasks=MAX_TASKS)`. `add` and `list` call `db.ensure_schema()` first. `add` runs the advisory lock, count and insert in one transaction per design.md's pseudocode, with `id = uuid.uuid4().hex`. `list` runs `ORDER BY seq`. Both wrap `DBAPIError` / `sqlalchemy.exc.TimeoutError` into `StorageUnavailableError` and log `task_storage_unavailable`.
- `get_task_store(db: Annotated[Database, Depends(get_database)]) -> PostgresTaskStore`; remove the module-level in-memory singleton.
- `routes.py`: `StoreDep` is annotated with the `add`/`list` interface: a `Protocol` in `store.py` (`TaskRepository`) that both stores satisfy. On `StorageUnavailableError`, raise `HTTPException(503, detail="Task storage is unavailable")` in both handlers. 409 and logging are unchanged.
- `__init__.py`: also re-export `PostgresTaskStore` and `TaskRepository`.
- `tests/test_postgres_task_store.py` (uses the `database` fixture): order across two `PostgresTaskStore`s on two `Database` objects, ids unique and 32-hex, `due_date` round-trip, the limit with a small `max_tasks` (and that two threads on separate `Database`s cannot exceed it), lazy table creation after `DROP TABLE`, and `StorageUnavailableError` on a closed port.

**Done when:** the acceptance tests for AC-002.1 to AC-002.6 pass, spec 001's `tests/test_tasks.py` and `tests/test_postgres_task_store.py` pass, and `devbox run quality` is clean.

## t3 — Create the schema at startup and make /ready check the database

**Files:** src/taskboard43_api/main.py, tests/test_ready.py
**Covers:** AC-002.3, AC-002.7
**Goal:** a fresh database gets its table when the API starts. `/ready` follows the database and `/health` never does.

**Implementation notes:**
- Add a FastAPI `lifespan`. On startup, `get_database().ensure_schema()` inside `try/except StorageUnavailableError` (log, never raise), so the process starts while the database is down. On shutdown, `get_database().dispose()`.
- `/ready` takes `db: Annotated[Database, Depends(get_database)]` and returns `200 {"status": "ready"}` when `db.ping()` succeeds, otherwise `JSONResponse(503, {"status": "unavailable"})`.
- `/health`, `/ping` and `/metrics` stay unchanged and never touch the database.
- `tests/test_ready.py`: `/ready` 200 with the `database` fixture, 503 with a `Database` on a closed port within 3 s, and `/health` 200 in both cases.

**Done when:** the acceptance tests for AC-002.3 and AC-002.7 pass, as do `tests/test_ready.py` and `tests/test_health.py` (through the `client` fixture, which now has a database), and `devbox run quality` is clean.
