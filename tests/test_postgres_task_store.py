"""PostgresTaskStore against a real Postgres."""

from __future__ import annotations

import re
import threading
from datetime import date
from typing import Any

import pytest
from sqlalchemy import text

from taskboard43_api.db import Database, StorageUnavailableError
from taskboard43_api.tasks import PostgresTaskStore, TaskLimitReachedError


def test_order_across_two_stores(database: Any, postgres_url: str) -> None:
    other = Database(postgres_url)
    try:
        a = PostgresTaskStore(database)
        b = PostgresTaskStore(other)
        a.add("one", None)
        b.add("two", None)
        a.add("three", None)
        assert [t.title for t in b.list()] == ["one", "two", "three"]
        assert [t.title for t in a.list()] == ["one", "two", "three"]
    finally:
        other.dispose()


def test_ids_unique_and_hex(database: Any) -> None:
    store = PostgresTaskStore(database)
    ids = [store.add(f"t{i}", None).id for i in range(5)]
    assert len(set(ids)) == 5
    assert all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids)


def test_due_date_round_trip(database: Any) -> None:
    store = PostgresTaskStore(database)
    store.add("dated", date(2030, 1, 2))
    store.add("undated", None)
    listed = store.list()
    assert listed[0].due_date == date(2030, 1, 2)
    assert listed[1].due_date is None


def test_limit(database: Any) -> None:
    store = PostgresTaskStore(database, max_tasks=2)
    store.add("a", None)
    store.add("b", None)
    with pytest.raises(TaskLimitReachedError):
        store.add("c", None)
    assert len(store.list()) == 2


def test_limit_holds_across_threads(database: Any, postgres_url: str) -> None:
    dbs = [Database(postgres_url) for _ in range(2)]
    results: list[str] = []

    def work(db: Database) -> None:
        store = PostgresTaskStore(db, max_tasks=5)
        for i in range(5):
            try:
                store.add(f"t{i}", None)
                results.append("ok")
            except TaskLimitReachedError:
                results.append("full")

    try:
        threads = [threading.Thread(target=work, args=(db,)) for db in dbs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert results.count("ok") == 5
        assert len(PostgresTaskStore(database).list()) == 5
    finally:
        for db in dbs:
            db.dispose()


def test_lazy_table_creation(database: Any) -> None:
    with database.engine.begin() as conn:
        conn.execute(text("DROP TABLE tasks"))
    fresh = Database(str(database.engine.url.render_as_string(hide_password=False)))
    try:
        store = PostgresTaskStore(fresh)
        store.add("x", None)
        assert [t.title for t in store.list()] == ["x"]
    finally:
        fresh.dispose()


def test_unavailable_on_closed_port() -> None:
    db = Database("postgresql+psycopg://u:p@127.0.0.1:1/none")
    try:
        store = PostgresTaskStore(db)
        with pytest.raises(StorageUnavailableError):
            store.add("x", None)
        with pytest.raises(StorageUnavailableError):
            store.list()
    finally:
        db.dispose()
