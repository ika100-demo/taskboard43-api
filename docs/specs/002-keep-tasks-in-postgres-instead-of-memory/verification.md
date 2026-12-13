# Verification — 002 Keep tasks in Postgres instead of memory

**Result:** pass
**Commit:** aeab5d2 · **Base:** fb04d72 · **Trace:** 7/7 criteria named by tests

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-002.1 | met | `tests/test_postgres_storage.py::test_task_survives_api_restart` | `src/taskboard43_api/tasks/store.py:87-101`, `src/taskboard43_api/db.py:25-32` | Real uvicorn subprocess with `DATABASE_URL`. The first process is stopped (`poll() is not None`), a second one starts on the same DB, and `GET /tasks == [task]` with "Buy milk" / `2027-01-15` / a 32-hex id |
| AC-002.2 | met | `tests/test_postgres_storage.py::test_two_processes_share_tasks_in_creation_order` | `src/taskboard43_api/tasks/store.py:92` (limit lock serializes inserts), `:108` (`ORDER BY seq`), `src/taskboard43_api/db.py:28` (identity `seq`) | Two concurrent processes, interleaved creates. Both list the same 4 ids in creation order |
| AC-002.3 | met | `tests/test_postgres_storage.py::test_api_creates_its_table_and_lists_empty`; `tests/test_db.py` (ensure_schema idempotent/concurrent) | `src/taskboard43_api/main.py:32-43` (lifespan `ensure_schema`), `src/taskboard43_api/db.py:82-101` | The table is dropped and the absence asserted first. The API process then answers `200 []`, and the table exists afterwards |
| AC-002.4 | met | `tests/test_postgres_storage.py::test_create_and_list_fields_and_order`, `::test_empty_database_lists_empty`, `::test_invalid_title_is_422_and_stores_nothing` (missing, blank, whitespace, 201 chars), `::test_invalid_due_date_is_422_and_stores_nothing` (`2027-02-30`, `15.01.2027`, `2027-01-15T10:00:00`, ...), `::test_tasks_are_stored_in_the_database` | `src/taskboard43_api/tasks/routes.py:26-47`, `src/taskboard43_api/tasks/store.py:87-112` | Checks the trimmed title, the 32-hex string id, `due_date` null/date, 201/200, order and 422 `loc` per field, and that nothing is stored on 422. The row is checked in Postgres directly |
| AC-002.5 | met | `tests/test_postgres_storage.py::test_task_limit_reached_is_409` | `src/taskboard43_api/tasks/store.py:91-95`, `src/taskboard43_api/tasks/routes.py:30-34` | 10,000 rows pre-filled. The exact 409 body is asserted, the list length is 10,000 and the rejected title is absent. Cross-instance race covered in `tests/test_postgres_task_store.py` |
| AC-002.6 | met | `tests/test_postgres_storage.py::test_database_down_is_503_within_5_seconds` | `src/taskboard43_api/tasks/routes.py:35-36,43-46`, `src/taskboard43_api/tasks/store.py:99-100,110-111`, `src/taskboard43_api/db.py:58-73` (pre-ping, 3 s connect, 5 s statement timeout) | A TCP forwarder goes down with a warm pool. GET and POST each return `{"detail": "Task storage is unavailable"}` with 503 in under 5 s. After the forwarder is back up, the list is only `["before"]` |
| AC-002.7 | met | `tests/test_postgres_storage.py::test_probes_while_database_down_and_back`, `::test_api_started_while_database_down_recovers`; `tests/test_ready.py` | `src/taskboard43_api/main.py:57-68`, `src/taskboard43_api/db.py:74-78,103-111` | `/ready` 503 and `/health` 200 while down. After recovery `/ready` returns 200 and GET/POST work in the same process (no restart), also when the process started while the DB was down |

## Non-goals

The spec lists no non-goals of its own. The system contract excludes authentication, and the build adds none. The app is an API with no template-owned layout. `/health`, `/ping` and `/metrics` are unchanged and never touch the database (`src/taskboard43_api/main.py:57-80`). In-memory tasks are not migrated, as the notes require. ✔

## Deviations from the plan

- `tests/test_postgres_storage.py` is in no task's `files`. It holds the acceptance tests written from the criteria before the build. Acceptable.
- `contract/001-persistent-tasks-in-postgres-with-web.json`, `docs/adr/001-postgres-task-storage.md`, `docs/adr/README.md`, `docs/backlog.md` and the spec's `spec.md`/`plan.md`/`design.md` are in no task's `files`. They are the contract copy, the ADR that plan and design ask for (`cplat adr add`) and spec bookkeeping. Acceptable.
- `get_task_store` takes `db: Database | None = None` with a fallback to `get_database()` (`src/taskboard43_api/tasks/store.py:124-134`). The design has a required `Database` parameter. It also caches one store per `Database`. Behaviour through FastAPI is the same, so this is acceptable.
- All tasks t0 to t3 are `done: true`.

## Contract

Matches `design.md` and the system contract. The 503 detail text, the 409 text, `/ready` 200/503 with `SELECT 1` on a NullPool probe engine (2 s), the engine arguments and the `tasks` table are as designed (`src/taskboard43_api/db.py:25-32,57-78`). The contract rules (`title-required`, `title-min`, `title-max`) are checked by `tests/test_contract.py` through the `contract_send` override (`tests/conftest.py`). ✔

## Smoke

No smoke tests were added or changed by this build.

## Mutation check (report only)

11 of 20 mutants tested in 90 s (time budget of 90 s, `--budget`); the score covers the tested ones.

4 of 11 mutants of the changed code were caught by the acceptance tests (36 %; spec 152, report only).

Survived (a test that names the criterion would fail if it checked this):
- `src/taskboard43_api/db.py:18 4300201 → 4300202`
- `src/taskboard43_api/db.py:29 False → True`
- `src/taskboard43_api/db.py:30 False → True`
- `src/taskboard43_api/db.py:100 True → False`
- `src/taskboard43_api/db.py:50 1 → 2`
- `src/taskboard43_api/db.py:61 5 → 6`
- `src/taskboard43_api/db.py:64 1800 → 1801`
