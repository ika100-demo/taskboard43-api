---
spec_id: 001-create-and-list-tasks-in-memory
title: Create and list tasks in memory
status: done
priority: P1
shape: service-python
---

# 001 — Create and list tasks in memory

## Problem

The Task API serves only health and metrics today, so nobody can record a task at all. Clients of the taskboard need the most basic capability first: write a task down with a title and, when it has one, a due date, and read the tasks back. Keeping tasks in memory gives a working first slice now, without waiting for a storage decision.

## Stories

As a taskboard user, I want to create a task with a title and an optional due date, so that I can write down what I have to do.

As a taskboard user, I want to list all tasks I created, so that I can see what is still to do.

## Acceptance criteria

- **AC-001.1** Given the service is running, when a client sends `POST /tasks` with `{"title": "Buy milk", "due_date": "2027-01-15"}`, then the response is 201 with a JSON body holding a server-assigned string `id`, `title` `"Buy milk"` and `due_date` `"2027-01-15"`. (smoke)
- **AC-001.2** Given the service is running, when a client sends `POST /tasks` with `{"title": "Call Bob"}` and no `due_date`, then the response is 201 and the body's `due_date` is `null`.
- **AC-001.3** Given tasks "A", "B" and "C" were created in that order, when a client sends `GET /tasks`, then the response is 200 with a JSON array of exactly those three tasks, each with `id`, `title` and `due_date`, ordered oldest first. (smoke)
- **AC-001.4** Given no task was created since the service started, when a client sends `GET /tasks`, then the response is 200 with an empty JSON array `[]`.
- **AC-001.5** Given the service is running, when a client sends `POST /tasks` with a missing `title`, a title that is empty or only whitespace after trimming, or a title longer than 200 characters, then the response is 422 naming the field `title`, and `GET /tasks` does not contain a new task.
- **AC-001.6** Given the service is running, when a client sends `POST /tasks` with a `due_date` that is not a calendar date in `YYYY-MM-DD` form (such as `"2027-02-30"`, `"15.01.2027"` or `"2027-01-15T10:00:00"`), then the response is 422 naming the field `due_date`, and no task is created.
- **AC-001.7** Given 10,000 tasks exist, when a client sends a valid `POST /tasks`, then the response is 409 with a message saying the task limit is reached, and the number of tasks in `GET /tasks` stays at 10,000.

## Non-goals

- Persistence: tasks are lost when the service restarts or is redeployed, and each replica holds its own tasks.
- Reading, updating, completing or deleting a single task.
- Filtering, sorting options, search and pagination of the list.
- Authentication and access control: in this in-memory slice anyone who can reach the service may create and list tasks without credentials; authentication comes with a later spec.
- Users and ownership of tasks.
- Any further task fields (description, status, priority, tags).

## Assumptions

- **A1** The title is trimmed of leading and trailing whitespace, must be 1 to 200 characters after trimming, and is stored trimmed (other option: no trimming, a different limit; affects AC-001.1, AC-001.5).
- **A2** `due_date` is a calendar date without time in ISO form `YYYY-MM-DD`; dates in the past are accepted (other option: date-time with time zone, or reject past dates; affects AC-001.1, AC-001.6).
- **A3** A task without a due date returns `due_date: null` rather than omitting the field (other option: omit the field; affects AC-001.2, AC-001.3).
- **A4** `id` is a server-generated opaque string, unique for the lifetime of the process (other option: an increasing integer; affects AC-001.1, AC-001.3).
- **A5** The list returns all tasks in creation order, oldest first, without pagination (other option: newest first, or paginated; affects AC-001.3).
- **A6** Invalid input returns the framework's standard 422 validation error naming the field (other option: 400 with a custom error body; affects AC-001.5, AC-001.6).
- **A7** At most 10,000 tasks are kept in memory, so that memory stays bounded; a create beyond the limit answers 409 (other option: no limit, or evict the oldest task; affects AC-001.7).
- **A8** Unknown extra fields in the create request are ignored (other option: reject with 422; affects AC-001.1).

## Open questions

- ~~May anyone who can reach the service create and list tasks without authentication? (suggested: yes, no authentication in this first in-memory slice; access control comes with a later spec; affects AC-001.1, AC-001.3)~~ Answered 2026-12-13: yes, no authentication in this slice; listed under Non-goals.

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-13 created
- 2026-12-13 priority P1 proposed: P1: normal bug or feature
- 2026-12-13 amended: open question on authentication answered (no authentication in this slice), added as non-goal
- 2026-12-13 approved
- 2026-12-13 building
- 2026-12-13 done
