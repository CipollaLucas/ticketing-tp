"""The chat's per-customer message limit (`stage-ii-event-chat` design D10).

At most `limit` messages per customer in each fixed window of `window_seconds`, windows aligned to
the epoch (`window_index = floor(now / window)`). The count lives in the distributed cache under
`rec:v1:chat:rate:{customer_id}:{window_index}` (`CachePort.increment`), which expires with its
window. A message over the limit is refused with the seconds left in the window, for
`Retry-After`. A refused message is counted too, which in a fixed window changes nothing.

When the cache is unavailable the count moves to process memory, keyed the same way, so the bound
holds per process instead of disappearing exactly when the system is degraded; a cache outage
never refuses a message and never becomes an error. The switch is logged once, without the key.
"""

import logging
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from recommendations_service.application.cache import chat_rate_key
from recommendations_service.application.ports import CachePort, CacheUnavailable

logger = logging.getLogger(__name__)

STORE_UNAVAILABLE = "rate limit store unavailable: in-process counter"


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class RateDecision:
    """`allowed`, or refused with `retry_after`: the whole seconds left in the window (>= 1)."""

    allowed: bool
    retry_after: int = 0


class ChatRateLimiter:
    """A fixed-window counter per customer over `CachePort.increment`, with an in-process fallback.

    One instance per process: the fallback counters and the "store unavailable" state live in it,
    behind a lock, because the routes run in a thread pool.
    """

    def __init__(
        self,
        cache: CachePort,
        *,
        limit: int,
        window_seconds: int,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if limit < 1 or window_seconds < 1:
            raise ValueError("the chat rate limit and window must be at least 1")
        self._cache = cache
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._local: dict[str, int] = {}
        self._local_window: int | None = None
        self._store_down = False

    def check(self, customer_id: str) -> RateDecision:
        """Count one message of the customer and say whether it may be answered."""
        now = self._clock().timestamp()
        window_index = math.floor(now / self._window)
        left = (window_index + 1) * self._window - now  # in (0, window]
        key = chat_rate_key(customer_id, window_index)
        # Redis expiries are whole seconds: the floor makes the counter expire no later than the
        # end of its window (at most 1 s before it), except in the window's last second, where the
        # 1 s minimum outlives it by less than a second. The next window has a key of its own.
        ttl = max(1, math.floor(left))
        try:
            count = self._cache.increment(key, ttl)
        except CacheUnavailable:
            count = self._count_in_process(key, window_index)
        else:
            self._store_down = False
        if count > self._limit:
            return RateDecision(allowed=False, retry_after=max(1, math.ceil(left)))
        return RateDecision(allowed=True)

    def local_counters(self) -> int:
        """How many in-process counters are kept (for tests)."""
        with self._lock:
            return len(self._local)

    def _count_in_process(self, key: str, window_index: int) -> int:
        with self._lock:
            if not self._store_down:
                self._store_down = True
                logger.warning(STORE_UNAVAILABLE)
            if self._local_window != window_index:
                self._local.clear()  # every counter of an ended window
                self._local_window = window_index
            count = self._local.get(key, 0) + 1
            self._local[key] = count
            return count
