"""Acceptance tests for spec 002: keep tasks in Postgres instead of memory."""

from __future__ import annotations

import contextlib
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from taskboard43_api.main import app

HEX32 = re.compile(r"[0-9a-f]{32}")


# --- harness -------------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _plain_url(url: str) -> str:
    """The `postgresql://` form, as the platform injects it into DATABASE_URL."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


class ApiProcess:
    """The API as a uvicorn subprocess against a database URL."""

    def __init__(self, database_url: str) -> None:
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        env["DATABASE_URL"] = _plain_url(database_url)
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "taskboard43_api.main:app",
                "--port",
                str(self.port),
                "--log-level",
                "warning",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._wait_healthy()

    def _wait_healthy(self) -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(f"API process exited with {self.proc.returncode}")
            try:
                if httpx.get(f"{self.base}/health", timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.2)
        self.stop()
        raise AssertionError("API process did not answer /health within 30 s")

    def get(self, path: str) -> httpx.Response:
        return httpx.get(f"{self.base}{path}", timeout=10)

    def post(self, path: str, payload: dict[str, Any]) -> httpx.Response:
        return httpx.post(f"{self.base}{path}", json=payload, timeout=10)

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


@contextlib.contextmanager
def api_process(database_url: str) -> Iterator[ApiProcess]:
    api = ApiProcess(database_url)
    try:
        yield api
    finally:
        api.stop()


class Forwarder:
    """A test-owned TCP forwarder.

    `down()` closes the listener and every socket, `up()` listens again.
    """

    def __init__(self, target_host: str, target_port: int) -> None:
        self.target = (target_host, target_port)
        self.port = _free_port()
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []
        self._listener: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self.up()

    def up(self) -> None:
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", self.port))
        listener.listen(64)
        self._listener = listener
        self._thread = threading.Thread(target=self._accept, args=(listener,), daemon=True)
        self._thread.start()

    def _track(self, sock: socket.socket) -> None:
        with self._lock:
            self._sockets.append(sock)

    def _accept(self, listener: socket.socket) -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            try:
                upstream = socket.create_connection(self.target, timeout=5)
            except OSError:
                client.close()
                continue
            upstream.settimeout(None)
            self._track(client)
            self._track(upstream)
            threading.Thread(target=self._pipe, args=(client, upstream), daemon=True).start()
            threading.Thread(target=self._pipe, args=(upstream, client), daemon=True).start()

    @staticmethod
    def _pipe(src: socket.socket, dst: socket.socket) -> None:
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for sock in (src, dst):
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
                with contextlib.suppress(OSError):
                    sock.close()

    def down(self) -> None:
        if self._listener is not None:
            with contextlib.suppress(OSError):
                self._listener.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                self._listener.close()
            self._listener = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        with self._lock:
            sockets, self._sockets = self._sockets, []
        for sock in sockets:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                sock.close()


@pytest.fixture()
def forwarder(database: Any, postgres_url: str) -> Iterator[tuple[Forwarder, str]]:
    """A forwarder to the test Postgres and the URL that goes through it."""
    from sqlalchemy.engine import make_url

    real = make_url(postgres_url)
    fwd = Forwarder(real.host or "127.0.0.1", real.port or 5432)
    url = real.set(host="127.0.0.1", port=fwd.port).render_as_string(hide_password=False)
    try:
        yield fwd, url
    finally:
        fwd.down()


@pytest.fixture()
def db_client(database: Any) -> TestClient:
    return TestClient(app)


def _error_fields(response: Any) -> list[str]:
    return [str(item["loc"][-1]) for item in response.json()["detail"]]


# --- AC-002.1 ------------------------------------------------------------------------------


def test_task_survives_api_restart(database: Any, postgres_url: str) -> None:  # AC-002.1
    with api_process(postgres_url) as first:
        created = first.post("/tasks", {"title": "Buy milk", "due_date": "2027-01-15"})
        assert created.status_code == 201
        task = created.json()
    assert first.proc.poll() is not None
    with api_process(postgres_url) as second:
        response = second.get("/tasks")
        assert response.status_code == 200
        assert response.json() == [task]
        assert task["title"] == "Buy milk"
        assert task["due_date"] == "2027-01-15"
        assert HEX32.fullmatch(task["id"])


# --- AC-002.2 ------------------------------------------------------------------------------


def test_two_processes_share_tasks_in_creation_order(  # AC-002.2
    database: Any, postgres_url: str
) -> None:
    with api_process(postgres_url) as one, api_process(postgres_url) as two:
        a = one.post("/tasks", {"title": "first"}).json()
        b = two.post("/tasks", {"title": "second"}).json()
        c = one.post("/tasks", {"title": "third"}).json()
        d = two.post("/tasks", {"title": "fourth"}).json()
        created = [a, b, c, d]
        assert len({t["id"] for t in created}) == 4
        for api in (one, two):
            response = api.get("/tasks")
            assert response.status_code == 200
            assert [t["id"] for t in response.json()] == [t["id"] for t in created]
            assert [t["title"] for t in response.json()] == ["first", "second", "third", "fourth"]


# --- AC-002.3 ------------------------------------------------------------------------------


def test_api_creates_its_table_and_lists_empty(  # AC-002.3
    database: Any, postgres_url: str
) -> None:
    from sqlalchemy import inspect, text

    with database.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS tasks"))
    assert not inspect(database.engine).has_table("tasks")
    with api_process(postgres_url) as api:
        response = api.get("/tasks")
        assert response.status_code == 200
        assert response.json() == []
        assert api.post("/tasks", {"title": "first task"}).status_code == 201
        assert [t["title"] for t in api.get("/tasks").json()] == ["first task"]
    assert inspect(database.engine).has_table("tasks")


# --- AC-002.4 ------------------------------------------------------------------------------


def test_create_and_list_fields_and_order(db_client: TestClient) -> None:  # AC-002.4
    first = db_client.post("/tasks", json={"title": "  Buy milk  ", "due_date": "2027-01-15"})
    assert first.status_code == 201
    body = first.json()
    assert isinstance(body["id"], str)
    assert HEX32.fullmatch(body["id"])
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2027-01-15"
    second = db_client.post("/tasks", json={"title": "Call Bob"})
    assert second.status_code == 201
    assert second.json()["due_date"] is None
    assert db_client.post("/tasks", json={"title": "x" * 200}).status_code == 201
    listed = db_client.get("/tasks")
    assert listed.status_code == 200
    items = listed.json()
    assert [t["title"] for t in items] == ["Buy milk", "Call Bob", "x" * 200]
    assert items[0] == body
    assert items[1]["due_date"] is None
    assert len({t["id"] for t in items}) == 3


def test_empty_database_lists_empty(db_client: TestClient) -> None:  # AC-002.4
    response = db_client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    "payload",
    [{}, {"due_date": "2027-01-15"}, {"title": ""}, {"title": "   "}, {"title": "x" * 201}],
)
def test_invalid_title_is_422_and_stores_nothing(  # AC-002.4
    db_client: TestClient, payload: dict[str, Any]
) -> None:
    response = db_client.post("/tasks", json=payload)
    assert response.status_code == 422
    assert "title" in _error_fields(response)
    assert db_client.get("/tasks").json() == []


@pytest.mark.parametrize(
    "due_date", ["2027-02-30", "15.01.2027", "2027-01-15T10:00:00", "tomorrow", ""]
)
def test_invalid_due_date_is_422_and_stores_nothing(  # AC-002.4
    db_client: TestClient, due_date: str
) -> None:
    response = db_client.post("/tasks", json={"title": "Bad date", "due_date": due_date})
    assert response.status_code == 422
    assert "due_date" in _error_fields(response)
    assert db_client.get("/tasks").json() == []


def test_tasks_are_stored_in_the_database(database: Any, db_client: TestClient) -> None:  # AC-002.4
    from sqlalchemy import text

    payload = {"title": "Stored", "due_date": "2027-03-01"}
    assert db_client.post("/tasks", json=payload).status_code == 201
    with database.engine.connect() as conn:
        rows = conn.execute(text("SELECT title, due_date FROM tasks")).all()
    assert [(r[0], str(r[1])) for r in rows] == [("Stored", "2027-03-01")]


# --- AC-002.5 ------------------------------------------------------------------------------


def test_task_limit_reached_is_409(database: Any, db_client: TestClient) -> None:  # AC-002.5
    from sqlalchemy import text

    with database.engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tasks (id, title, due_date) "
                "SELECT md5(g::text), 'task ' || g, NULL FROM generate_series(1, 10000) g"
            )
        )
    response = db_client.post("/tasks", json={"title": "one too many"})
    assert response.status_code == 409
    assert response.json() == {"detail": "Task limit of 10000 reached"}
    listed = db_client.get("/tasks")
    assert listed.status_code == 200
    assert len(listed.json()) == 10_000
    assert "one too many" not in [t["title"] for t in listed.json()]


# --- AC-002.6 ------------------------------------------------------------------------------


def test_database_down_is_503_within_5_seconds(  # AC-002.6
    forwarder: tuple[Forwarder, str],
) -> None:
    fwd, url = forwarder
    with api_process(url) as api:
        assert api.post("/tasks", {"title": "before"}).status_code == 201
        assert api.get("/tasks").status_code == 200  # the pool now holds a live connection
        fwd.down()

        started = time.monotonic()
        listed = api.get("/tasks")
        list_seconds = time.monotonic() - started
        assert listed.status_code == 503
        assert listed.json() == {"detail": "Task storage is unavailable"}
        assert list_seconds < 5

        started = time.monotonic()
        created = api.post("/tasks", {"title": "lost while down"})
        create_seconds = time.monotonic() - started
        assert created.status_code == 503
        assert created.json() == {"detail": "Task storage is unavailable"}
        assert create_seconds < 5

        fwd.up()
        after = api.get("/tasks")
        assert after.status_code == 200
        assert [t["title"] for t in after.json()] == ["before"]


# --- AC-002.7 ------------------------------------------------------------------------------


def test_probes_while_database_down_and_back(  # AC-002.7
    forwarder: tuple[Forwarder, str],
) -> None:
    fwd, url = forwarder
    with api_process(url) as api:
        assert api.get("/ready").status_code == 200
        assert api.post("/tasks", {"title": "warm pool"}).status_code == 201
        fwd.down()

        started = time.monotonic()
        ready = api.get("/ready")
        assert time.monotonic() - started < 5
        assert ready.status_code == 503
        health = api.get("/health")
        assert health.status_code == 200

        fwd.up()
        assert api.get("/ready").status_code == 200
        assert api.get("/health").status_code == 200
        listed = api.get("/tasks")
        assert listed.status_code == 200
        assert [t["title"] for t in listed.json()] == ["warm pool"]
        assert api.post("/tasks", {"title": "after recovery"}).status_code == 201
        assert [t["title"] for t in api.get("/tasks").json()] == ["warm pool", "after recovery"]


def test_api_started_while_database_down_recovers(  # AC-002.7
    forwarder: tuple[Forwarder, str],
) -> None:
    fwd, url = forwarder
    fwd.down()
    with api_process(url) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/ready").status_code == 503
        assert api.get("/tasks").status_code == 503
        assert api.post("/tasks", {"title": "nope"}).status_code == 503

        fwd.up()
        assert api.get("/ready").status_code == 200
        assert api.get("/tasks").json() == []
        assert api.post("/tasks", {"title": "created later"}).status_code == 201
        assert [t["title"] for t in api.get("/tasks").json()] == ["created later"]
