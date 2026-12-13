"""`ChatRateLimiter` (`stage-ii-event-chat` design D10; `event-chat` "Chat use is limited per
customer", `caching-policy` "The chat message counter lives only until its window ends").

A fixed window of `CHAT_RATE_WINDOW_SECONDS` per customer, counted in the distributed cache with
`CachePort.increment`, and in process memory while the cache is down. Unit tests run on the fake
clock and cache of `fakes.py`; the last tests run against a real Redis (`TEST_REDIS_URL`), as the
other Redis tests do, and skip without it.
"""

import logging
import math
import os
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import redis
from fakes import CUSTOMER, OTHER_CUSTOMER, START, FakeCache, FakeClock

from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.adapters.redis_cache import RedisCache
from recommendations_service.application.cache import chat_rate_key
from recommendations_service.application.ports import CachePort, CacheUnavailable
from recommendations_service.application.rate_limit import ChatRateLimiter, RateDecision

LIMIT = 20
WINDOW = 600
MESSAGE = "busco jazz para el sábado"


def window_of(moment: datetime) -> int:
    return math.floor(moment.timestamp() / WINDOW)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def cache(clock: FakeClock) -> FakeCache:
    return FakeCache(clock)


@pytest.fixture
def limiter(cache: FakeCache, clock: FakeClock) -> ChatRateLimiter:
    return ChatRateLimiter(cache, limit=LIMIT, window_seconds=WINDOW, clock=clock)


def send(limiter: ChatRateLimiter, times: int, customer: str = CUSTOMER) -> list[RateDecision]:
    return [limiter.check(customer) for _ in range(times)]


def test_the_fake_clock_starts_a_window():
    assert START.timestamp() % WINDOW == 0  # the arithmetic below relies on it


# Scenario: Limit reached
def test_the_21st_message_in_a_window_is_refused_with_the_seconds_left(
    limiter: ChatRateLimiter, clock: FakeClock
):
    clock.advance(100)
    decisions = send(limiter, 20)
    assert all(d.allowed for d in decisions)
    assert all(d.retry_after == 0 for d in decisions)

    refused = limiter.check(CUSTOMER)

    assert refused == RateDecision(allowed=False, retry_after=500)


def test_retry_after_rounds_up_and_is_at_least_one_second(
    limiter: ChatRateLimiter, clock: FakeClock
):
    clock.advance(WINDOW - 100.25)
    send(limiter, 20)
    assert limiter.check(CUSTOMER).retry_after == 101  # 100.25 s left
    clock.advance(99.9)
    send(limiter, 1)
    assert limiter.check(CUSTOMER).retry_after == 1  # 0.35 s left


def test_a_refused_message_is_counted_and_the_window_stays_closed(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock
):
    send(limiter, 25)
    key = chat_rate_key(CUSTOMER, window_of(clock()))
    assert cache.entries[key][0] == "25"
    assert limiter.check(CUSTOMER).allowed is False


# Scenario: Next window
def test_the_next_window_accepts(limiter: ChatRateLimiter, clock: FakeClock):
    send(limiter, 21)
    clock.advance(WINDOW)
    assert limiter.check(CUSTOMER).allowed is True


def test_the_window_is_fixed_not_sliding(limiter: ChatRateLimiter, clock: FakeClock):
    clock.advance(WINDOW - 1)
    assert all(d.allowed for d in send(limiter, 20))
    clock.advance(1)  # a new window: 20 more, though 20 were sent a second ago
    assert all(d.allowed for d in send(limiter, 20))
    assert limiter.check(CUSTOMER).allowed is False


# Scenario: Limit is per customer
def test_the_limit_is_per_customer(limiter: ChatRateLimiter):
    send(limiter, 21)
    assert limiter.check(CUSTOMER).allowed is False
    assert limiter.check(OTHER_CUSTOMER).allowed is True


# Scenario: Chat message counter expires with its window (caching-policy)
def test_the_key_names_the_customer_and_the_window_and_holds_no_text(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock
):
    clock.advance(250)
    limiter.check(CUSTOMER)

    [key] = cache.ops("increment")
    assert key == f"rec:v1:chat:rate:{CUSTOMER}:{window_of(clock())}"
    assert key == chat_rate_key(CUSTOMER, window_of(clock()))
    assert MESSAGE not in key and "jazz" not in key
    assert cache.entries[key][0] == "1"  # the value is a count, nothing else
    assert cache.ops("set") == [] and cache.ops("get") == []


@pytest.mark.parametrize(
    "into_window", [0, 1, 250, 599, 0.4, 100.3, 250.7, 599.6, 599.9985, 599.999]
)
def test_the_counter_expires_no_later_than_the_end_of_its_window(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock, into_window: float
):
    """...and less than 1 ms before it: an earlier expiry would let a message of the same window
    start a fresh count (U33 review I1)."""
    clock.advance(into_window)
    limiter.check(CUSTOMER)

    key = chat_rate_key(CUSTOMER, window_of(clock()))
    window_end = datetime.fromtimestamp((window_of(clock()) + 1) * WINDOW, UTC)
    gap = window_end - cache.expires_at(key)
    assert timedelta(0) <= gap < timedelta(milliseconds=1)
    assert cache.counter_ttls_ms[key] >= 1


def test_in_the_last_millisecond_the_counter_lives_1_ms(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock
):
    """`PEXPIRE key 0` would delete it at once, so the minimum is 1 ms: the counter outlives its
    window by under a millisecond. The next window uses a new key anyway."""
    clock.advance(WINDOW - 0.0004)
    limiter.check(CUSTOMER)

    key = chat_rate_key(CUSTOMER, window_of(clock()))
    assert cache.counter_ttls_ms[key] == 1


# Regression (U33 review I1): whole-second expiries ended the counter up to 1 s early.
def test_a_burst_at_the_end_of_the_window_still_counts_the_earlier_messages(
    limiter: ChatRateLimiter, clock: FakeClock
):
    clock.advance(100.3)
    assert all(d.allowed for d in send(limiter, LIMIT))
    clock.advance(599.5 - 100.3)

    burst = send(limiter, LIMIT)

    assert [d.allowed for d in burst] == [False] * LIMIT  # the 21st message is refused
    assert burst[0].retry_after == 1


def test_in_process_a_burst_at_the_end_of_the_window_still_counts_the_earlier_messages(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock
):
    cache.fail = True
    clock.advance(100.3)
    assert all(d.allowed for d in send(limiter, LIMIT))
    clock.advance(599.5 - 100.3)
    assert limiter.check(CUSTOMER).allowed is False


def test_the_counter_of_an_ended_window_is_never_read_again(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock
):
    send(limiter, 21)
    first = cache.ops("increment")[0]
    clock.advance(WINDOW)
    limiter.check(CUSTOMER)
    assert cache.ops("increment")[-1] != first


# Scenario: Cache down
def test_with_the_cache_down_the_in_process_counter_applies_and_never_raises(
    limiter: ChatRateLimiter, cache: FakeCache
):
    cache.fail = True
    decisions = send(limiter, 21)
    assert [d.allowed for d in decisions] == [True] * 20 + [False]
    assert decisions[-1].retry_after == WINDOW


def test_the_in_process_counter_is_per_customer_and_per_window(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock
):
    cache.fail = True
    send(limiter, 21)
    assert limiter.check(OTHER_CUSTOMER).allowed is True
    clock.advance(WINDOW)
    assert limiter.check(CUSTOMER).allowed is True


def test_the_in_process_counter_drops_the_counters_of_ended_windows(
    limiter: ChatRateLimiter, cache: FakeCache, clock: FakeClock
):
    cache.fail = True
    for n in range(50):
        limiter.check(f"customer-{n}")
    clock.advance(WINDOW)
    limiter.check(CUSTOMER)
    assert limiter.local_counters() == 1


def test_a_cache_failure_is_logged_once_without_the_key(
    limiter: ChatRateLimiter, cache: FakeCache, caplog
):
    caplog.set_level(logging.DEBUG)
    cache.fail = True
    send(limiter, 5)
    lines = [r.getMessage() for r in caplog.records]
    assert lines.count("rate limit store unavailable: in-process counter") == 1
    assert CUSTOMER not in caplog.text and "rec:v1" not in caplog.text


def test_the_cache_is_used_again_when_it_answers(
    limiter: ChatRateLimiter, cache: FakeCache, caplog
):
    caplog.set_level(logging.DEBUG)
    cache.fail = True
    send(limiter, 3)
    cache.fail = False
    send(limiter, 2)
    key = cache.ops("increment")[-1]
    assert cache.entries[key][0] == "2"  # counted in the cache again
    cache.fail = True
    send(limiter, 1)
    lines = [r.getMessage() for r in caplog.records]
    assert lines.count("rate limit store unavailable: in-process counter") == 2


def test_the_null_cache_has_no_counter_so_the_in_process_one_applies(clock: FakeClock):
    null = NullCache()
    assert isinstance(null, CachePort)
    with pytest.raises(CacheUnavailable):
        null.increment("k", 10)
    limiter = ChatRateLimiter(null, limit=2, window_seconds=WINDOW, clock=clock)
    assert [d.allowed for d in send(limiter, 3)] == [True, True, False]


def test_an_unexpected_cache_error_is_not_swallowed(clock: FakeClock):
    """The port promises `CacheUnavailable` and nothing else; anything else is a bug."""

    class Broken(FakeCache):
        def increment(self, key: str, ttl_ms: int) -> int:
            raise RuntimeError("bug")

    limiter = ChatRateLimiter(Broken(clock), limit=2, window_seconds=WINDOW, clock=clock)
    with pytest.raises(RuntimeError):
        limiter.check(CUSTOMER)


def test_concurrent_checks_in_process_never_lose_a_count(
    limiter: ChatRateLimiter, cache: FakeCache
):
    cache.fail = True
    allowed: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(10):
            decision = limiter.check(CUSTOMER)
            with lock:
                allowed.append(decision.allowed)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert allowed.count(True) == LIMIT


@pytest.mark.parametrize("limit, window", [(0, 600), (20, 0), (-1, 600)])
def test_the_limit_and_window_are_positive(clock: FakeClock, limit: int, window: int):
    with pytest.raises(ValueError):
        ChatRateLimiter(FakeCache(clock), limit=limit, window_seconds=window, clock=clock)


# --- A real Redis (TEST_REDIS_URL) -------------------------------------------------------------

TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
needs_redis = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")


@needs_redis
def test_on_redis_the_21st_message_is_refused_and_the_key_ends_with_its_window():
    customer = str(uuid.uuid4())
    cache = RedisCache.from_url(TEST_REDIS_URL, timeout_seconds=0.2)
    client = redis.Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    window = 3600
    limiter = ChatRateLimiter(cache, limit=LIMIT, window_seconds=window)
    try:
        decisions = [limiter.check(customer) for _ in range(21)]
        now = time.time()
        index = math.floor(now / window)
        [key] = client.keys(f"rec:v1:chat:rate:{customer}:*")
        left = (index + 1) * window - now

        assert [d.allowed for d in decisions] == [True] * 20 + [False]
        assert 1 <= decisions[-1].retry_after <= math.ceil(left) + 1
        assert key == f"rec:v1:chat:rate:{customer}:{index}"
        assert client.get(key) == "21"
        assert 0 < client.pttl(key) <= math.ceil(left * 1000)  # expires with the window
        assert limiter.check(str(uuid.uuid4())).allowed is True  # per customer
    finally:
        client.delete(*client.keys(f"rec:v1:chat:rate:{customer}:*") or ["none"])
        client.close()
        cache.close()
