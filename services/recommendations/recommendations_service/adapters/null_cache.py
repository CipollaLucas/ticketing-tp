"""`null_cache` (design D9): no distributed cache. Every read misses; writes are dropped."""


class NullCache:
    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        return None

    def delete(self, key: str) -> None:
        return None
