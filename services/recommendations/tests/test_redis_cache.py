"""`redis_cache` (design D9) against an injected stub client: no Redis, no network.

The adapter is a thin get / set-with-TTL / delete. Keys and TTLs belong to `application.cache`
and the use cases; here they are passed through untouched. Any client failure is
`CacheUnavailable`, with a fixed message that never carries the key, the value or the URL.
"""

import logging

import pytest
import redis

from recommendations_service.adapters.redis_cache import RedisCache
from recommendations_service.application.ports import CachePort, CacheUnavailable

SECRET_URL = "redis://:s3cr3t-password@cache.internal:6379/0"


class StubClient:
    """The three calls the adapter makes, with the arguments recorded. `error` makes them raise."""

    def __init__(self, error: Exception | None = None, stored: str | bytes | None = None) -> None:
        self.error = error
        self.stored = stored
        self.calls: list[tuple] = []
        self.closed = False

    def get(self, key):
        self.calls.append(("get", key))
        if self.error:
            raise self.error
        return self.stored

    def set(self, key, value, ex=None):
        self.calls.append(("set", key, value, ex))
        if self.error:
            raise self.error
        return True

    def delete(self, key):
        self.calls.append(("delete", key))
        if self.error:
            raise self.error
        return 1

    def close(self):
        self.closed = True


def test_it_is_a_cache_port():
    assert isinstance(RedisCache(StubClient()), CachePort)


def test_get_returns_the_stored_text_and_none_for_a_missing_key():
    assert RedisCache(StubClient(stored='{"a":1}')).get("rec:v1:catalog") == '{"a":1}'
    assert RedisCache(StubClient(stored=None)).get("rec:v1:catalog") is None


def test_get_decodes_bytes_when_the_client_does_not_decode():
    cache = RedisCache(StubClient(stored="café".encode()))
    assert cache.get("k") == "café"


def test_get_treats_bytes_that_are_not_utf8_as_a_miss():
    assert RedisCache(StubClient(stored=b"\xff\xfe")).get("k") is None


def test_set_passes_the_key_value_and_ttl_untouched():
    client = StubClient()
    RedisCache(client).set("rec:v1:list:abc", "{}", 120)
    assert client.calls == [("set", "rec:v1:list:abc", "{}", 120)]


def test_set_with_no_time_to_live_stores_nothing():
    """Redis refuses `EX 0` (an error that would bypass the whole request): nothing to store."""
    client = StubClient()
    cache = RedisCache(client)
    cache.set("k", "v", 0)
    cache.set("k", "v", -5)
    assert client.calls == []


def test_delete_passes_the_key():
    client = StubClient()
    RedisCache(client).delete("rec:v1:list:abc")
    assert client.calls == [("delete", "rec:v1:list:abc")]


@pytest.mark.parametrize(
    "error",
    [
        redis.ConnectionError("Error 111 connecting to 10.0.0.1:6379. Connection refused."),
        redis.TimeoutError("Timeout reading from socket"),
        redis.ResponseError("OOM command not allowed when used memory > 'maxmemory'."),
        redis.BusyLoadingError("loading"),
        redis.AuthenticationError("invalid password"),
        ConnectionResetError("reset"),
        TimeoutError("timed out"),
        OSError("no route"),
        ValueError("anything else a client raises"),
    ],
    ids=lambda e: type(e).__name__,
)
@pytest.mark.parametrize("operation", ["get", "set", "delete"])
def test_every_client_error_is_cache_unavailable(error, operation):
    cache = RedisCache(StubClient(error=error))
    call = {
        "get": lambda: cache.get("k"),
        "set": lambda: cache.set("k", "v", 10),
        "delete": lambda: cache.delete("k"),
    }[operation]
    with pytest.raises(CacheUnavailable) as raised:
        call()
    assert str(raised.value) == "cache is unavailable"
    # The driver error is not chained: it could quote the key or the value.
    assert raised.value.__suppress_context__ is True


def test_the_failure_text_never_holds_the_key_or_the_value(caplog):
    caplog.set_level(logging.DEBUG)
    cache = RedisCache(StubClient(error=redis.ConnectionError("failed on rec:v1:list:SECRET-ID")))
    with pytest.raises(CacheUnavailable) as raised:
        cache.set("rec:v1:list:SECRET-ID", "preference words", 10)
    assert "SECRET-ID" not in str(raised.value)
    assert "preference words" not in str(raised.value)
    assert "SECRET-ID" not in caplog.text


def test_from_url_builds_a_client_with_200_ms_timeouts_and_text_responses(monkeypatch):
    seen: dict = {}

    class Capture:
        @staticmethod
        def from_url(url, **kwargs):
            seen["url"], seen["kwargs"] = url, kwargs
            return StubClient()

    monkeypatch.setattr(redis, "Redis", Capture)
    cache = RedisCache.from_url(SECRET_URL, timeout_seconds=0.2)

    assert isinstance(cache, RedisCache)
    assert seen["url"] == SECRET_URL
    assert seen["kwargs"]["socket_timeout"] == 0.2
    assert seen["kwargs"]["socket_connect_timeout"] == 0.2
    assert seen["kwargs"]["decode_responses"] is True


def test_from_url_rejects_a_malformed_url_without_echoing_it():
    with pytest.raises(ValueError) as raised:
        RedisCache.from_url("not-a-scheme://:s3cr3t-password@host", timeout_seconds=0.2)
    assert "s3cr3t-password" not in str(raised.value)
    assert "s3cr3t-password" not in repr(raised.value.__cause__)


def test_close_closes_the_client_and_never_raises():
    client = StubClient()
    RedisCache(client).close()
    assert client.closed is True

    class Broken(StubClient):
        def close(self):
            raise redis.RedisError("x")

    RedisCache(Broken()).close()
