"""Tests for the Database module (AC-002.3, AC-002.6, AC-002.7)."""

from __future__ import annotations

import socket
import threading
import time

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from taskboard43_api.db import (
    Database,
    StorageUnavailableError,
    database_url_from_env,
)


def _closed_port_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"postgresql+psycopg://127.0.0.1:{port}/db"


@pytest.mark.parametrize(
    "given",
    [
        "postgres://h:5432/d",
        "postgresql://h:5432/d",
        "postgresql+psycopg://h:5432/d",
    ],
)
def test_url_schemes_are_normalised(monkeypatch: pytest.MonkeyPatch, given: str) -> None:
    monkeypatch.setenv("DATABASE_URL", given)
    assert database_url_from_env() == "postgresql+psycopg://h:5432/d"


def test_unset_url_leaves_host_to_libpq(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert database_url_from_env() == "postgresql+psycopg://"


def test_bad_scheme_error_does_not_leak_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "mysql://secrethost/db")
    with pytest.raises(ValueError, match="mysql") as info:
        database_url_from_env()
    assert "secrethost" not in str(info.value)


def test_ensure_schema_creates_table_and_is_idempotent(postgres_url: str) -> None:
    db = Database(postgres_url)
    try:
        with db.engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS tasks"))
        db.ensure_schema()
        db.ensure_schema()
        with db.engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM tasks")) == 0
    finally:
        db.dispose()


def test_ensure_schema_from_two_databases_concurrently(postgres_url: str) -> None:
    first, second = Database(postgres_url), Database(postgres_url)
    try:
        with first.engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS tasks"))
        errors: list[BaseException] = []

        def run(db: Database) -> None:
            try:
                db.ensure_schema()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=run, args=(db,)) for db in (first, second)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        assert errors == []
        with first.engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM tasks")) == 0
    finally:
        first.dispose()
        second.dispose()


def test_ping_true_on_reachable_database(postgres_url: str) -> None:
    db = Database(postgres_url)
    try:
        assert db.ping() is True
    finally:
        db.dispose()


def test_ping_false_within_bound_on_closed_port() -> None:
    db = Database(_closed_port_url())
    try:
        started = time.monotonic()
        assert db.ping() is False
        assert time.monotonic() - started < 3
    finally:
        db.dispose()


def test_ensure_schema_on_closed_port_raises_storage_unavailable() -> None:
    db = Database(_closed_port_url())
    try:
        started = time.monotonic()
        with pytest.raises(StorageUnavailableError):
            db.ensure_schema()
        assert time.monotonic() - started < 5
    finally:
        db.dispose()


def test_postgres_url_has_driver(postgres_url: str) -> None:
    assert make_url(postgres_url).drivername == "postgresql+psycopg"
