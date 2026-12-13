"""`null_cache` (design D9): no distributed cache. Every read misses; writes are dropped.

It has no counter either: `increment` raises `CacheUnavailable`, so the chat's rate limiter counts
in process memory (`stage-ii-event-chat` design D10).
"""

from recommendations_service.application.ports import CacheUnavailable


class NullCache:
    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        return None

    def delete(self, key: str) -> None:
        return None

    def increment(self, key: str, ttl_seconds: int) -> int:
        raise CacheUnavailable
