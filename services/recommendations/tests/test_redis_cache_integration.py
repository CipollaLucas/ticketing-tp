"""`redis_cache` against a real Redis (`TEST_REDIS_URL`, skipped when it is unset) and against
servers that misbehave (a closed port, a server that never answers), which need no Redis.

Start a disposable server like CI does (design D11):

    docker run -d --name rec-redis -p 127.0.0.1::6379 redis:7-alpine \
        redis-server --save '' --appendonly no --maxmemory 64mb --maxmemory-policy allkeys-lru
    TEST_REDIS_URL=redis://127.0.0.1:<port>/0 pytest tests/test_redis_cache_integration.py

The tests use keys of their own (`it:` plus a random ID) and remove them.
"""

import math
import os
import socket
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import cast

import pytest
import redis

from recommendations_service.adapters.redis_cache import RedisCache
from recommendations_service.application.cache import RequestCache
from recommendations_service.application.ports import CacheUnavailable
from recommendations_service.application.rate_limit import ChatRateLimiter

TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
needs_redis = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")


def ttl_of(name: str) -> int:
    return cast(int, redis.Redis.from_url(TEST_REDIS_URL).ttl(name))


def pttl_of(name: str) -> int:
    return cast(int, redis.Redis.from_url(TEST_REDIS_URL).pttl(name))


@pytest.fixture
def key() -> Iterator[str]:
    name = f"rec:v1:it:{uuid.uuid4()}"
    yield name
    if TEST_REDIS_URL:
        redis.Redis.from_url(TEST_REDIS_URL).delete(name)


@pytest.fixture
def cache() -> Iterator[RedisCache]:
    built = RedisCache.from_url(TEST_REDIS_URL, timeout_seconds=0.2)
    yield built
    built.close()


# --- A real Redis ----------------------------------------------------------------------------


@needs_redis
def test_a_value_round_trips_as_text(cache: RedisCache, key: str):
    value = '{"fingerprint":"abc","body":{"items":[],"note":"canción ñandú ✓"}}'
    cache.set(key, value, 60)
    assert cache.get(key) == value


@needs_redis
def test_a_missing_key_is_none_and_deleting_it_is_not_an_error(cache: RedisCache, key: str):
    assert cache.get(key) is None
    cache.delete(key)


@needs_redis
def test_delete_removes_the_key(cache: RedisCache, key: str):
    cache.set(key, "v", 60)
    cache.delete(key)
    assert cache.get(key) is None


@needs_redis
def test_set_replaces_the_value_and_restarts_the_ttl(cache: RedisCache, key: str):
    cache.set(key, "old", 30)
    cache.set(key, "new", 600)
    assert cache.get(key) == "new"
    ttl = ttl_of(key)
    assert 590 < ttl <= 600


@needs_redis
def test_the_ttl_is_the_one_that_was_asked_for(cache: RedisCache, key: str):
    cache.set(key, "v", 120)
    ttl = ttl_of(key)
    assert 115 < ttl <= 120


@needs_redis
def test_a_value_expires_when_its_ttl_runs_out(cache: RedisCache, key: str):
    cache.set(key, "v", 1)
    assert cache.get(key) == "v"
    time.sleep(1.2)
    assert cache.get(key) is None


@needs_redis
def test_increment_counts_from_one_and_sets_the_ttl_every_time(cache: RedisCache, key: str):
    assert [cache.increment(key, 120_000) for _ in range(3)] == [1, 2, 3]
    assert 115_000 < pttl_of(key) <= 120_000
    cache.increment(key, 30_500)  # the expiry follows the latest call, to the millisecond
    assert 30_000 < pttl_of(key) <= 30_500
    assert cache.get(key) == "4"


@needs_redis
def test_a_counter_expires_when_its_ttl_runs_out(cache: RedisCache, key: str):
    assert cache.increment(key, 300) == 1
    time.sleep(0.5)
    assert cache.get(key) is None
    assert cache.increment(key, 300) == 1


@needs_redis
def test_on_redis_a_counter_lives_until_its_window_ends_so_a_late_burst_is_refused():
    """Regression (U33 review I1): with whole-second expiries, 20 messages 0.1 s into a 2 s
    window left a counter that expired 1.1 s in, and 20 more at 1.6 s started a fresh count in
    the same window. The limiter's clock is real time shifted so that "now" is 0.1 s into a
    window; the expiry Redis applies is relative, so the shift does not matter to it."""
    window, limit = 2, 20
    customer = str(uuid.uuid4())
    real_start = time.time()
    shift = real_start - (math.floor(real_start / window) * window + 0.1)

    def clock() -> datetime:
        return datetime.fromtimestamp(time.time() - shift, UTC)

    cache = RedisCache.from_url(TEST_REDIS_URL, timeout_seconds=0.2)
    client = redis.Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    limiter = ChatRateLimiter(cache, limit=limit, window_seconds=window, clock=clock)
    try:
        first = [limiter.check(customer).allowed for _ in range(limit)]
        assert time.time() - real_start < 0.3  # the old expiry would have been before 1.4 s
        time.sleep(max(0.0, 1.5 - (time.time() - real_start)))  # 1.6 s into the window
        late = limiter.check(customer)

        assert first == [True] * limit
        assert time.time() - real_start < 1.9  # still the same window
        assert late.allowed is False
        assert late.retry_after == 1
    finally:
        client.delete(*client.keys(f"rec:v1:chat:rate:{customer}:*") or ["none"])
        client.close()
        cache.close()


@needs_redis
def test_the_request_cache_reports_no_bypass_while_redis_answers(cache: RedisCache, key: str):
    request_cache = RequestCache(cache)
    request_cache.set(key, "v", 60)
    assert request_cache.get(key) == "v"
    assert request_cache.status(hit=True) == "HIT"


# --- Servers that refuse or never answer (no Redis needed) -------------------------------------


def closed_port_url() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"redis://127.0.0.1:{port}/0"


def test_a_refused_connection_is_cache_unavailable_for_every_operation():
    cache = RedisCache.from_url(closed_port_url(), timeout_seconds=0.2)
    for call in (
        lambda: cache.get("k"),
        lambda: cache.set("k", "v", 5),
        lambda: cache.delete("k"),
        lambda: cache.increment("k", 5),
    ):
        with pytest.raises(CacheUnavailable):
            call()
    cache.close()


def test_a_refused_connection_makes_the_request_cache_bypass():
    request_cache = RequestCache(RedisCache.from_url(closed_port_url(), timeout_seconds=0.2))
    assert request_cache.get("rec:v1:catalog") is None
    assert request_cache.bypassed is True
    assert request_cache.status() == "BYPASS"
    # The rest of the request does not try again: no second connection attempt, no delay.
    started = time.monotonic()
    request_cache.set("rec:v1:catalog", "v", 60)
    request_cache.delete("rec:v1:catalog")
    assert time.monotonic() - started < 0.05


def test_a_server_that_never_answers_times_out_in_about_200_ms():
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen(8)  # the kernel accepts the connection; nobody ever reads or replies
        cache = RedisCache.from_url(
            f"redis://127.0.0.1:{silent.getsockname()[1]}/0", timeout_seconds=0.2
        )
        started = time.monotonic()
        with pytest.raises(CacheUnavailable):
            cache.get("k")
        elapsed = time.monotonic() - started
        cache.close()
    assert 0.15 <= elapsed < 1.5
