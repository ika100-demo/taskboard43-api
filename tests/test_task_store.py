from datetime import date

import pytest

from taskboard43_api.tasks import (
    MAX_TASKS,
    TaskLimitReachedError,
    TaskStore,
    get_task_store,
)


def test_order_preserved() -> None:
    store = TaskStore()
    for title in ("A", "B", "C"):
        store.add(title, None)
    assert [t.title for t in store.list()] == ["A", "B", "C"]


def test_empty_lists_nothing() -> None:
    assert TaskStore().list() == []


def test_ids_unique() -> None:
    store = TaskStore()
    ids = {store.add("x", date(2030, 1, 1)).id for _ in range(50)}
    assert len(ids) == 50


def test_limit_raises_and_keeps_length() -> None:
    store = TaskStore(max_tasks=2)
    store.add("a", None)
    store.add("b", None)
    with pytest.raises(TaskLimitReachedError) as exc:
        store.add("c", None)
    assert exc.value.max_tasks == 2
    assert len(store) == 2


def test_limit_at_default() -> None:
    store = TaskStore()
    for _ in range(MAX_TASKS):
        store.add("t", None)
    assert len(store) == 10_000
    with pytest.raises(TaskLimitReachedError):
        store.add("one more", None)
    assert len(store) == 10_000


def test_list_returns_copy() -> None:
    store = TaskStore()
    store.add("a", None)
    store.list().clear()
    assert len(store) == 1


def test_clear() -> None:
    store = TaskStore()
    store.add("a", None)
    store.clear()
    assert len(store) == 0
    assert store.list() == []


def test_get_task_store_singleton() -> None:
    assert get_task_store() is get_task_store()
