"""Postgres access: configuration, engines, schema creation and readiness ping."""

from __future__ import annotations

import os
import threading
from typing import Final

import sqlalchemy as sa
import structlog
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.pool import NullPool

logger = structlog.get_logger(__name__)

TASKS_TABLE: Final = "tasks"
SCHEMA_LOCK: Final = 4_300_201
TASK_LIMIT_LOCK: Final = 4_300_202

DRIVER_PREFIX: Final = "postgresql+psycopg://"

metadata = sa.MetaData()

tasks = sa.Table(
    TASKS_TABLE,
    metadata,
    sa.Column("seq", sa.BigInteger, sa.Identity(always=True), primary_key=True),
    sa.Column("id", sa.Text, nullable=False, unique=True),
    sa.Column("title", sa.String(200), nullable=False),
    sa.Column("due_date", sa.Date, nullable=True),
)


class StorageUnavailableError(Exception):
    """Raised when the database cannot be reached or a statement times out."""


def database_url_from_env() -> str:
    """The SQLAlchemy URL from `DATABASE_URL`; without it libpq reads the `PG*` variables."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        return DRIVER_PREFIX
    if url.startswith(DRIVER_PREFIX):
        return url
    for scheme in ("postgresql", "postgres"):
        prefix = f"{scheme}://"
        if url.startswith(prefix):
            return DRIVER_PREFIX + url[len(prefix) :]
    found = url.split("://", 1)[0] if "://" in url else "(none)"
    raise ValueError(f"Unsupported DATABASE_URL scheme: {found!r}")


class Database:
    """Task engine, probe engine and schema creation. Never connects in `__init__`."""

    def __init__(self, url: str) -> None:
        self.engine: sa.Engine = sa.create_engine(
            url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            pool_timeout=2,
            pool_recycle=1800,
            connect_args={
                "connect_timeout": 3,
                "options": "-c statement_timeout=5000",
                "keepalives": 1,
                "keepalives_idle": 5,
                "keepalives_interval": 1,
                "keepalives_count": 2,
            },
        )
        self._probe: sa.Engine = sa.create_engine(
            url,
            poolclass=NullPool,
            connect_args={"connect_timeout": 2, "options": "-c statement_timeout=2000"},
        )
        self._schema_lock = threading.Lock()
        self._schema_done = False

    def ensure_schema(self) -> None:
        """Create the tasks table if missing; no-op once it succeeded in this object."""
        if self._schema_done:
            return
        with self._schema_lock:
            if self._schema_done:
                return
            try:
                with self.engine.begin() as conn:
                    conn.execute(sa.select(sa.func.pg_advisory_xact_lock(SCHEMA_LOCK)))
                    metadata.create_all(conn, checkfirst=True)
            except (DBAPIError, PoolTimeoutError) as exc:
                logger.warning(
                    "task_storage_unavailable",
                    operation="ensure_schema",
                    error=type(exc).__name__,
                )
                raise StorageUnavailableError("Task storage is unavailable") from exc
            self._schema_done = True
            logger.info("schema_ready")

    def ping(self) -> bool:
        """`SELECT 1` on a fresh connection; False on any database error."""
        try:
            with self._probe.connect() as conn:
                conn.execute(sa.text("SELECT 1"))
        except Exception as exc:
            logger.warning("ready_check_failed", error=type(exc).__name__)
            return False
        return True

    def dispose(self) -> None:
        self.engine.dispose()
        self._probe.dispose()


_database: Database | None = None
_database_lock = threading.Lock()


def get_database() -> Database:
    """The process-wide Database, built from the environment on first use."""
    global _database
    with _database_lock:
        if _database is None:
            _database = Database(database_url_from_env())
        return _database
