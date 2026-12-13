# ADR-001: Postgres task storage

**Status:** Proposed (2026-12-13)

## Context

Spec 002 moves tasks from process memory to Postgres so that they survive restarts and are shared by several instances. The service has one table, two queries, sync FastAPI routes, and a slim runtime image. The 10,000-task limit and creation order must hold across instances.

## Decision

Tasks live in Postgres via SQLAlchemy Core on psycopg 3; the app creates its schema itself; tests run against a real Postgres

- SQLAlchemy 2 Core (sync) on `psycopg[binary]`: pool pre-ping and discard-on-failure come built in, libpq is bundled, and there is no ORM.
- The schema is created by `CREATE TABLE IF NOT EXISTS` under an advisory lock, with no migration tool. A later spec that alters the table introduces Alembic.
- Creation order comes from an identity column. The task limit is enforced by an advisory lock, a count and an insert in one transaction.
- Tests use `TEST_DATABASE_URL` or a testcontainers Postgres, never SQLite, because the lock, the identity column and the driver errors must be exercised.

## Consequences

- Tests need Docker or `TEST_DATABASE_URL`.
- Inserts are serialized by the limit lock. This is fine at the 10,000-task bound.
- Database outages surface as `503` within 5 s. `/ready` follows the database and `/health` does not.
- A later schema change must bring a migration tool and keep the startup schema creation compatible.
- In-memory tasks are not migrated.
