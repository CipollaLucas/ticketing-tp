"""`/ready`: the readiness check next to the unchanged `/health` liveness (hardening point 5).

`/health` stays dependency free: the Compose healthchecks, the CI smoke and the Gateway ordering
(`service_healthy`) call it, and the composition builds nothing that connects. `/ready` is the
readiness check: PostgreSQL answers a cheap `SELECT 1` within a short timeout, or it is 503.
Redis is optional (design D9): it is reported as information and never makes `/ready` fail.
"""

import os
import socket
import threading
import time
from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.adapters.pg_store import database_reachable
from recommendations_service.adapters.redis_cache import RedisCache
from recommendations_service.composition import Services, build_engine, get_services
from recommendations_service.main import create_app
from recommendations_service.settings import Settings

DB_URL = os.getenv("TEST_POSTGRES_URL")
needs_postgres = pytest.mark.skipif(not DB_URL, reason="Disposable PostgreSQL not configured")


class StubRedis:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok

    def ping(self) -> bool:
        if not self.ok:
            raise ConnectionError("redis://:secret@cache:6379 refused")
        return True

    def close(self) -> None:
        pass


def services(engine: sa.Engine | None, cache=None) -> Services:
    return Services(
        recommend=None,  # type: ignore[arg-type]
        read_preferences=None,  # type: ignore[arg-type]
        save_preferences=None,  # type: ignore[arg-type]
        cache=cache if cache is not None else NullCache(),
        engine=engine,
    )


def client_with(built: Services) -> TestClient:
    app = create_app(Settings())
    app.dependency_overrides[get_services] = lambda: built
    return TestClient(app)


def closed_port_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"postgresql+psycopg://u:p@127.0.0.1:{port}/db"


@pytest.fixture
def memory_engine() -> Iterator[sa.Engine]:
    engine = sa.create_engine("sqlite://")
    yield engine
    engine.dispose()


def test_ready_is_200_when_the_database_answers(memory_engine: sa.Engine):
    response = client_with(services(memory_engine)).get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "cache": "disabled"}
    assert response.headers["cache-control"] == "no-store"


def test_ready_is_503_when_the_database_does_not_answer():
    engine = sa.create_engine(closed_port_url())
    try:
        response = client_with(services(engine)).get("/ready")
    finally:
        engine.dispose()
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unavailable", "cache": "disabled"}
    assert response.headers["cache-control"] == "no-store"
    # No URL, host, port or driver message in the answer.
    assert "127.0.0.1" not in response.text and "psycopg" not in response.text


def test_ready_without_an_engine_is_503():
    assert client_with(services(None)).get("/ready").status_code == 503


def test_redis_is_reported_and_never_makes_ready_fail(memory_engine: sa.Engine):
    healthy = client_with(services(memory_engine, RedisCache(StubRedis(ok=True)))).get("/ready")
    assert healthy.status_code == 200
    assert healthy.json() == {"status": "ok", "database": "ok", "cache": "ok"}

    down = client_with(services(memory_engine, RedisCache(StubRedis(ok=False)))).get("/ready")
    assert down.status_code == 200  # the cache is optional
    assert down.json() == {"status": "ok", "database": "ok", "cache": "unavailable"}
    assert "secret" not in down.text and "redis://" not in down.text


def test_health_is_unchanged_and_ignores_the_dependencies():
    """Liveness: 200 {"status": "ok"} even with a database that is down."""
    engine = sa.create_engine(closed_port_url())
    try:
        response = client_with(services(engine)).get("/health")
    finally:
        engine.dispose()
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_carries_a_correlation_id(memory_engine: sa.Engine):
    response = client_with(services(memory_engine)).get(
        "/ready", headers={"X-Request-ID": "ready-probe-1"}
    )
    assert response.headers["x-request-id"] == "ready-probe-1"


def test_database_reachable_is_false_for_a_closed_port():
    engine = sa.create_engine(closed_port_url())
    try:
        assert database_reachable(engine) is False
    finally:
        engine.dispose()


def test_database_reachable_gives_up_on_a_server_that_accepts_and_never_answers():
    """A hung PostgreSQL must not hang `/ready`: the engine's connect timeout bounds it."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(5)
        port = listener.getsockname()[1]
        held: list[socket.socket] = []
        stop = threading.Event()

        def accept() -> None:
            listener.settimeout(0.2)
            while not stop.is_set():
                try:
                    held.append(listener.accept()[0])
                except OSError:
                    continue

        thread = threading.Thread(target=accept, daemon=True)
        thread.start()
        engine = build_engine(
            Settings(
                database_url=f"postgresql+psycopg://u:p@127.0.0.1:{port}/db",
                database_connect_timeout_seconds=1,
            )
        )
        try:
            started = time.monotonic()
            assert database_reachable(engine) is False
            assert time.monotonic() - started < 3.0
        finally:
            stop.set()
            thread.join(timeout=2)
            engine.dispose()
            for connection in held:
                connection.close()


def test_the_engine_has_a_connect_timeout(monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, object] = {}
    real = sa.create_engine

    def spy(url: str, **kwargs: object) -> sa.Engine:
        seen.update(kwargs)
        return real("sqlite://")

    monkeypatch.setattr(sa, "create_engine", spy)
    build_engine(Settings(database_connect_timeout_seconds=3))
    assert seen["connect_args"] == {"connect_timeout": 3}
    assert Settings().database_connect_timeout_seconds == 2


@needs_postgres
def test_database_reachable_against_postgres():
    assert DB_URL is not None
    engine = sa.create_engine(DB_URL)
    try:
        assert database_reachable(engine) is True
    finally:
        engine.dispose()


@needs_postgres
def test_ready_with_the_real_composition_and_postgres():
    assert DB_URL is not None
    app = create_app(Settings(database_url=DB_URL))
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "cache": "disabled"}
