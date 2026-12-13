"""Which cache `build_services` builds (design D9, D11), and what the routes then report.

`distributed_cache` is derived from the cache that was built, never set by hand: a Redis cache
gives `X-Recommendations-Cache: MISS/HIT`, the null cache gives `BYPASS`. The upstream adapters
and the stores are replaced by the in-memory fakes, so no network and no database are used; the
Redis side is a stub client injected into `RedisCache`, or a real client aimed at a closed port.
"""

import json
import os
import socket
from dataclasses import replace
from datetime import UTC, datetime

import pytest
import redis
from fakes import (
    CUSTOMER,
    TOKEN,
    FakeCatalog,
    FakeClock,
    FakeEmbedding,
    FakeEmbeddingStore,
    FakeIdentity,
    FakePreferences,
    FakeSignals,
    make_event,
)
from fastapi.testclient import TestClient

from recommendations_service import composition
from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.adapters.redis_cache import RedisCache
from recommendations_service.composition import Services, build_services, get_services
from recommendations_service.main import create_app
from recommendations_service.settings import Settings

RECS = "/api/v1/me/recommendations"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


class MemoryClient:
    """The few Redis calls the adapter makes, kept in a dict (TTLs are recorded, not run)."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.closed = False

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.ttls[key] = ex

    def delete(self, key):
        self.data.pop(key, None)

    def close(self):
        self.closed = True


@pytest.fixture
def fake_upstreams(monkeypatch: pytest.MonkeyPatch) -> FakeCatalog:
    """Everything `build_services` connects to is replaced by a fake; the cache is left real."""
    now = datetime.now(UTC)
    catalog = FakeCatalog(
        [make_event(n, f"Event {n}", days=n + 1, clock_start=now) for n in range(1, 4)]
    )
    signals = FakeSignals()
    signals.sales = {catalog.events[0].id: 3}
    identity = FakeIdentity()
    preferences = FakePreferences(FakeClock(now))
    monkeypatch.setattr(composition, "HttpIdentity", lambda *a, **k: identity)
    monkeypatch.setattr(composition, "HttpCatalog", lambda *a, **k: catalog)
    monkeypatch.setattr(composition, "HttpPurchaseSignals", lambda *a, **k: signals)
    monkeypatch.setattr(composition, "PgPreferencesStore", lambda *a, **k: preferences)
    monkeypatch.setattr(composition, "PgEmbeddingStore", lambda *a, **k: FakeEmbeddingStore())
    monkeypatch.setattr(composition, "build_embedding_port", lambda s: FakeEmbedding())
    return catalog


def client_for(services: Services) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_services] = lambda: services
    return TestClient(app)


def closed_port_url() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"redis://127.0.0.1:{port}/0"  # nothing listens: the probe socket is closed


def test_the_settings_default_to_no_redis_and_a_200_ms_timeout():
    settings = Settings()
    assert settings.redis_url == ""
    assert settings.redis_socket_timeout == 0.2


def test_an_empty_redis_url_builds_the_null_cache_and_reports_bypass(fake_upstreams):
    services = build_services(Settings(redis_url=""))
    try:
        assert isinstance(services.cache, NullCache)
        assert services.distributed_cache is False
        response = client_for(services).get(RECS, headers=HEADERS)
        assert response.status_code == 200
        assert response.headers["x-recommendations-cache"] == "BYPASS"
    finally:
        services.close()


def test_a_redis_url_builds_the_redis_cache_and_reports_miss_then_hit(
    fake_upstreams, monkeypatch: pytest.MonkeyPatch
):
    memory = MemoryClient()
    built: list[tuple[str, float]] = []

    def from_url(cls, url: str, timeout_seconds: float) -> RedisCache:
        built.append((url, timeout_seconds))
        return cls(memory)

    monkeypatch.setattr(RedisCache, "from_url", classmethod(from_url))
    url = "redis://:pw@cache.internal:6379/0"
    services = build_services(Settings(redis_url=url, redis_socket_timeout=0.2))
    try:
        assert built == [(url, 0.2)]
        assert isinstance(services.cache, RedisCache)
        assert services.distributed_cache is True
        client = client_for(services)
        first = client.get(RECS, headers=HEADERS)
        second = client.get(RECS, headers=HEADERS)
        assert first.headers["x-recommendations-cache"] == "MISS"
        assert second.headers["x-recommendations-cache"] == "HIT"
        assert any(key.startswith("rec:v1:list:") for key in memory.data)
    finally:
        services.close()
    assert memory.closed is True


def test_distributed_cache_follows_the_cache_it_is_given(fake_upstreams):
    """No flag to keep in step: the answer comes from the cache object."""
    built = build_services(Settings())
    try:
        assert replace(built, cache=RedisCache(MemoryClient())).distributed_cache
        assert not replace(built, cache=NullCache()).distributed_cache
    finally:
        built.close()


def test_a_dead_redis_never_turns_a_request_into_an_error(fake_upstreams):
    services = build_services(Settings(redis_url=closed_port_url(), redis_socket_timeout=0.2))
    try:
        assert services.distributed_cache is True
        client = client_for(services)
        for _ in range(2):
            response = client.get(RECS, headers=HEADERS)
            assert response.status_code == 200
            assert response.headers["x-recommendations-cache"] == "BYPASS"
            assert response.json()["items"]
    finally:
        services.close()


def test_saving_preferences_with_a_dead_redis_still_succeeds(fake_upstreams):
    services = build_services(Settings(redis_url=closed_port_url(), redis_socket_timeout=0.2))
    try:
        response = client_for(services).put(
            "/api/v1/me/preferences", headers=HEADERS, json={"text": "jazz"}
        )
        assert response.status_code == 200
        assert response.json()["text"] == "jazz"
    finally:
        services.close()


def test_a_malformed_redis_url_stops_the_composition_without_echoing_it(fake_upstreams):
    with pytest.raises(ValueError) as raised:
        build_services(Settings(redis_url="nope://:s3cr3t-password@host"))
    assert "s3cr3t-password" not in str(raised.value)


TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")


@pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")
def test_with_a_real_redis_the_list_is_cached_and_a_preference_save_deletes_it(fake_upstreams):
    services = build_services(Settings(redis_url=TEST_REDIS_URL))
    probe = redis.Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    list_key = f"rec:v1:list:{CUSTOMER}"
    probe.delete(list_key)
    try:
        client = client_for(services)
        first = client.get(RECS, headers=HEADERS)
        second = client.get(RECS, headers=HEADERS)
        assert first.headers["x-recommendations-cache"] == "MISS"
        assert second.headers["x-recommendations-cache"] == "HIT"
        assert 0 < probe.ttl(list_key) <= 120
        assert set(json.loads(probe.get(list_key))) == {"fingerprint", "body"}

        saved = client.put("/api/v1/me/preferences", headers=HEADERS, json={"text": "jazz"})
        assert saved.status_code == 200
        assert probe.exists(list_key) == 0
        assert client.get(RECS, headers=HEADERS).headers["x-recommendations-cache"] == "MISS"
    finally:
        probe.delete(list_key)
        probe.close()
        services.close()
