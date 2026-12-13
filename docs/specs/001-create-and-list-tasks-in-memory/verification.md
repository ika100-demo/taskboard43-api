# Verification — 001 Create and list tasks in memory

**Result:** pass
**Commit:** a28f11a · **Base:** 708d25c · **Trace:** 7/7 criteria named by tests (smoke: AC-001.1, AC-001.3)

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-001.1 | met | `tests/test_tasks.py::test_create_task_returns_201_with_id`, `tests/test_smoke_tasks.py::test_smoke_create_task` | `src/taskboard43_api/tasks/routes.py:19-30`, `src/taskboard43_api/tasks/store.py:39`, `src/taskboard43_api/main.py:27` | asserts 201, string id (32 hex per contract), title and due_date values |
| AC-001.2 | met | `tests/test_tasks.py::test_create_task_without_due_date_has_null` | `src/taskboard43_api/tasks/schemas.py:19`, `src/taskboard43_api/tasks/schemas.py:34-37` | asserts 201, key present, value `None` |
| AC-001.3 | met | `tests/test_tasks.py::test_list_returns_tasks_oldest_first`, `tests/test_smoke_tasks.py::test_smoke_list_tasks_in_creation_order` | `src/taskboard43_api/tasks/routes.py:33-34`, `src/taskboard43_api/tasks/store.py:44-46` | in-process test asserts the list equals exactly `["A","B","C"]` (so exactly three, oldest first), each item has id/title/due_date, distinct ids; smoke test checks its own three in order, as design.md states |
| AC-001.4 | met | `tests/test_tasks.py::test_list_is_empty_without_tasks` | `src/taskboard43_api/tasks/routes.py:33-34` | asserts 200 and `== []` on a fresh store |
| AC-001.5 | met | `tests/test_tasks.py::test_invalid_title_is_422_and_creates_nothing`, `tests/test_tasks.py::test_title_at_limits_is_accepted_and_trimmed` | `src/taskboard43_api/tasks/schemas.py:18` | missing, empty, whitespace-only, 201 chars: 422 with `title` as last `loc` element, list stays `[]`; 200 chars accepted, trimming stored |
| AC-001.6 | met | `tests/test_tasks.py::test_invalid_due_date_is_422_and_creates_nothing` | `src/taskboard43_api/tasks/schemas.py:21-31` | all three examples from the criterion plus `tomorrow` and `""`: 422 naming `due_date`, list stays `[]` |
| AC-001.7 | met | `tests/test_tasks.py::test_task_limit_reached_is_409` | `src/taskboard43_api/tasks/store.py:36-42`, `src/taskboard43_api/tasks/routes.py:23-27` | fills 10,000 real tasks, asserts 409, a detail mentioning the limit, and a count still at 10,000. The message check looks only for `limit`. That is enough to show the limit message (the contract text is `Task limit of 10000 reached`) |

## Non-goals

No persistence, single-task read/update/delete, filtering/sorting/pagination, auth, ownership or extra task fields were added. `main.py` changed only by including the router. No template-owned layout touched. ✔

## Deviations from the plan

- `tests/test_tasks.py` and `tests/test_smoke_tasks.py` are in no task's `files`: they are the acceptance tests written before the build (commits ad92bdb, a675d5e); acceptable.
- `docs/specs/001-.../{spec,design,plan}.md` changed: spec status `building`, design and plan added; acceptable.
- Both tasks t1 and t2 are `done: true`.
- Small addition: `TaskLimitReachedError` takes `max_tasks` in its constructor (`store.py:24-26`). The plan asked for this ("carrying `max_tasks`"), so it is consistent.

## Contract

Matches `design.md`: 201 body `{id, title, due_date}` with `due_date` always present, native 422 with the field as last `loc` element, the validator message for due dates, 409 `{"detail": "Task limit of 10000 reached"}`, GET without parameters in creation order, structlog `task_created`/`task_limit_reached` without titles. ✔

## Smoke tests

`tests/test_smoke_tasks.py::test_smoke_list_tasks_is_readable` (read-only, no criterion id) fails without the feature, because a 404 makes `urlopen` raise. It is not a smoke-only pass.

## Mutation check (report only)

15 of 20 mutants of the changed code were caught by the acceptance tests (75 %; spec 152, report only).

Survived (a test that names the criterion would fail if it checked this):
- `src/taskboard43_api/tasks/routes.py:28 IsNot → Is`
- `src/taskboard43_api/tasks/schemas.py:26 or → and`
- `src/taskboard43_api/tasks/store.py:60 return value → None`
- `src/taskboard43_api/tasks/store.py:14 True → False`
- `src/taskboard43_api/tasks/store.py:53 return value → None`
