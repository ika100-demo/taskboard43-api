# Architecture decision records

| ADR | Decision |
|---|---|
| [001](001-postgres-task-storage.md) | Tasks live in Postgres via SQLAlchemy Core on psycopg 3; the app creates its schema itself; tests run against a real Postgres |
