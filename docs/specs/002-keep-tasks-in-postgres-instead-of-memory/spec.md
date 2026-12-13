---
spec_id: 002-keep-tasks-in-postgres-instead-of-memory
title: Keep tasks in Postgres instead of memory
status: done
priority: P1
shape: service-python
parent: ika100-demo/taskboard43-gitops:001-persistent-tasks-in-postgres-with-web
---

# 002 — Keep tasks in Postgres instead of memory

## Problem

The Task API of taskboard43 keeps tasks only in memory: every restart or redeploy of the API loses all tasks, and two running instances of it would each hold their own tasks. People also cannot use the taskboard without an HTTP client, because the website is still the bare template and is not connected to the API. Now that creating and listing tasks works, tasks have to survive deploys and be usable from the browser for the taskboard to be of any use.

## System context

Slice of the system plan `001-persistent-tasks-in-postgres-with-web` in `ika100-demo/taskboard43-gitops` for `taskboard43-api` (service-python). The system criteria and the contract below are binding: every criterion of this spec implements one of them and names it: `(system AC-<NNN>.<n>)`.

### System criteria

- **AC-001.1** Given a task "Buy milk" with due date `2027-01-15` was created with `POST /tasks`, when every instance of the Task API is restarted or redeployed, then `GET /tasks` still returns that task with the same `id`, `title` and `due_date`.
- **AC-001.2** Given two instances of the Task API run at the same time, when a task is created through one of them, then a `GET /tasks` answered by the other one contains that task.
- **AC-001.3** Given the Task API stores tasks in the database, when clients call `POST /tasks` and `GET /tasks`, then the request and response fields, the oldest-first order, the 422 validation errors for `title` (missing, blank, over 200 characters) and `due_date` (not `YYYY-MM-DD`), and the 409 at 10,000 tasks behave exactly as they did with in-memory storage. (guard)
- **AC-001.4** Given the database cannot be reached, when a client calls `GET /tasks` or `POST /tasks`, then the response is 503 with a message saying the task storage is unavailable, no task is created, the readiness check answers 503 while the liveness check keeps answering 200, and once the database is reachable again both task calls work without restarting the API.

### Contract

The Task API (`taskboard43-api`) is reached in the cluster at `http://taskboard43-api` (the website reads it from
`TASK_API_URL`). All bodies are JSON (`Content-Type: application/json`). No authentication (non-goal).

**Task object**

| field | type | notes |
|---|---|---|
| `id` | string | server-generated, opaque, unique across all instances and restarts |
| `title` | string | trimmed of leading and trailing whitespace, 1 to 200 characters |
| `due_date` | string or null | calendar date `YYYY-MM-DD`, past dates accepted; `null` when none (never omitted) |

**`GET /tasks`** → `200` with a JSON array of every task, oldest first (creation order), no pagination; `[]` when none.
→ `503` `{"detail": "Task storage is unavailable"}` when the database cannot be reached.

**`POST /tasks`** request `{"title": string, "due_date": string | null}`; `due_date` may be omitted (= null); unknown extra
fields are ignored.
→ `201` with the created task object.
→ `422` validation error (format under Errors) for `title` (missing, blank after trimming, over 200 characters) or
`due_date` (not a calendar date in `YYYY-MM-DD` form, such as `"2027-02-30"`, `"15.01.2027"`, `"2027-01-15T10:00:00"`); no
task is created.
→ `409` `{"detail": "Task limit of 10000 reached"}` when 10,000 tasks exist; no task is created.
→ `503` `{"detail": "Task storage is unavailable"}` when the database cannot be reached; no task is created.

**Probes of the API:** `GET /health` → `200` always while the process runs; `GET /ready` → `200` when a database query
succeeds, `503` when it does not.

### Rules

```yaml
rules:
  - id: title-required
    endpoint: POST /tasks
    field: title
    kind: required
    value: true
    code: missing
    provider: taskboard43-api
    consumers: [taskboard43-web]
  - id: title-min
    endpoint: POST /tasks
    field: title
    kind: min_length
    value: 1
    code: string_too_short
    provider: taskboard43-api
    consumers: [taskboard43-web]
  - id: title-max
    endpoint: POST /tasks
    field: title
    kind: max_length
    value: 200
    code: string_too_long
    provider: taskboard43-api
    consumers: [taskboard43-web]
```

Rules no tool checks: the title lengths count after trimming leading and trailing whitespace, so a whitespace-only title
violates `title-min` (code `string_too_short`). `due_date` must be `null`, absent, or a string matching `YYYY-MM-DD` that is
a real calendar date; a violation answers 422 with `loc` `["body", "due_date"]` and `type` `value_error`. The website applies
the same checks before sending (A6).

### Errors

`service-python` provider (FastAPI's native 422):

```yaml
errors:
  status: 422
  body: {list: detail, field: loc, rule: type, message: msg}
  unlisted: {message: "Tasks are unavailable right now. Please try again later."}
```

A 422 body is `{"detail": [{"loc": ["body", "<field>"], "msg": "<text>", "type": "<code>"}]}`; the website maps `loc` by its
last part (`title`, `due_date`) and shows `msg` next to that field. `409` and `503` carry `{"detail": "<text>"}`: on 409 the
website shows `detail` above the form; on 503 it shows the unavailable message. Any status the contract does not list
(other 4xx, 500, 502, 504), a body that is not the listed JSON, a refused connection or a timeout is treated like 503: the
website shows "Tasks are unavailable right now. Please try again later.", logs the status, keeps the entered values and
never renders an error page or stack trace.

### Timeouts

- Website server → `GET /tasks`: 10 s total; no retry. On timeout, refused connection or 503 the start page renders with
  the unavailable message in place of the list (the form stays visible).
- Website server → `POST /tasks`: 10 s total; never retried (a retry could create the task twice). On timeout the form
  shows the unavailable message and keeps the values.
- Task API → Postgres: connect timeout 3 s, statement timeout 5 s, connections checked before use (pre-ping) and a failed
  one discarded, so a task call answers 503 within 5 s while the database is down and works again as soon as it is back,
  without a restart. The API answers before the website gives up (5 s < 10 s).
- Task API `/ready` → Postgres: one `SELECT 1` with a 2 s timeout; `/health` never touches the database, so the pod is
  taken out of the Service but not restarted while the database is down.
- Website `/api/ready` does not call the Task API: the website keeps serving its page (AC-001.9) while the API is down.

### Contract rules

Copy: `contract/001-persistent-tasks-in-postgres-with-web.json`, from plan `001-persistent-tasks-in-postgres-with-web` at `ika100-demo/taskboard43-gitops@6314fdb`. The repo's contract check reads it.

| Rule | Endpoint | Field | Kind | Value | Status | Code | Role |
|---|---|---|---|---|---|---|---|
| title-max | POST /tasks | title | max_length | 200 | 422 | string_too_long | provider |
| title-min | POST /tasks | title | min_length | 1 | 422 | string_too_short | provider |
| title-required | POST /tasks | title | required | True | 422 | missing | provider |

Errors: status 422; body `detail[]` of objects with `loc`, `type`, `msg`; the message shown: the provider's message at the field; responses the contract does not list: show "Tasks are unavailable right now. Please try again later.".

### Provided by the system

The gitops part of this plan wires these for this repo; rely on them, do not ask for them again:

- resource `postgres`: env `DATABASE_URL`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`

### Notes for this repo

Config only from the injected DATABASE_URL (and PG* variables). Order by a database-generated sequence, not by
timestamps, so that oldest-first holds across instances. Count and insert for the 10,000 limit in one transaction
under a lock so that two instances cannot pass it together. Tasks of the in-memory store are not migrated.

## Stories

<!-- As a <persona>, I want <goal>, so that <benefit>. -->

## Acceptance criteria

- **AC-002.1** Given a task "Buy milk" with due_date 2027-01-15 was created with POST /tasks, when the API process is stopped and a new one is started against the same database, then GET /tasks returns that task with the same id, title and due_date (system AC-001.1)
- **AC-002.2** Given two API processes run at the same time against one database, when a task is created with POST /tasks through one of them, then GET /tasks answered by the other one contains that task with the same id, and tasks created through both are listed oldest first in creation order (system AC-001.2)
- **AC-002.3** Given an empty database, when the API starts, then it creates its task table itself and GET /tasks answers 200 with [] (replaces AC-001.4) (system AC-001.3)
- **AC-002.4** Given the API stores tasks in the database, when clients call POST /tasks and GET /tasks, then fields (id string, title trimmed, due_date YYYY-MM-DD or null), status codes 201/200, the oldest-first order and the 422 errors for title (missing, blank after trimming, over 200 characters) and due_date (not a calendar date in YYYY-MM-DD form) are exactly as in the contract (system AC-001.3)
- **AC-002.5** Given 10,000 tasks exist in the database, when a client sends a valid POST /tasks, then the response is 409 with detail "Task limit of 10000 reached" and GET /tasks still lists 10,000 tasks (system AC-001.3)
- **AC-002.6** Given the database cannot be reached, when a client calls GET /tasks or POST /tasks, then the response arrives within 5 seconds as 503 with detail "Task storage is unavailable", and after the database is back GET /tasks does not contain a task from that POST (system AC-001.4)
- **AC-002.7** Given the database cannot be reached, when the probes are called, then GET /ready answers 503 and GET /health answers 200; once the database is reachable again GET /ready answers 200 and GET /tasks and POST /tasks work without restarting the API (system AC-001.4)

## Non-goals

## Assumptions

<!-- Spec 149: decisions taken by default, approved with the spec. One bullet each: - **A1** <the decision> (other option: <…>; affects AC-…). A revised one is struck through (~~…~~), never deleted. -->

## Open questions

<!-- Only what may not be decided by default (spec 149): security or access, money, destroying or migrating data, or a request too ambiguous to build. Approval is refused while any is open. Strike answered ones (~~…~~) and fold the answer into the criteria. -->

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-13 created from the system plan, with its criteria (spec 147)
- 2026-12-13 approved
- 2026-12-13 building
- 2026-12-13 done
