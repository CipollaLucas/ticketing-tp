"""`redis_cache` (design D9): the cache port over Redis, with a 200 ms timeout.

A thin get / set-with-TTL / delete, and the chat's counter (`increment`: INCR and EXPIRE in one
MULTI). The keys and TTLs are the use cases' (`application.cache`); this module adds none. Any client failure (refused connection, timeout, protocol or memory
error) becomes `CacheUnavailable` with a fixed message: the driver error is not chained,
because it could quote a key or a value, and nothing here logs. The Redis URL may hold a
password, so it is never logged or put in an error either.
"""

import contextlib
from typing import Any

import redis

from recommendations_service.application.ports import CacheUnavailable


class RedisCache:
    def __init__(self, client: Any) -> None:
        """`client` is a `redis.Redis`-like object (`get`, `set(..., ex=)`, `delete`, `close`)."""
        self._client = client

    @classmethod
    def from_url(cls, url: str, timeout_seconds: float) -> "RedisCache":
        """A client that connects on first use, so building it needs no Redis. Responses are
        decoded to text; connect and read timeouts are `timeout_seconds`."""
        try:
            client = redis.Redis.from_url(
                url,
                socket_timeout=timeout_seconds,
                socket_connect_timeout=timeout_seconds,
                decode_responses=True,
            )
        except ValueError:
            # The driver message is about the scheme, but the URL is a secret: say nothing of it.
            raise ValueError("redis_url is not a valid Redis URL") from None
        return cls(client)

    def get(self, key: str) -> str | None:
        try:
            value = self._client.get(key)
        except Exception:  # noqa: BLE001 - the port promises CacheUnavailable and nothing else
            raise CacheUnavailable from None
        if isinstance(value, bytes):  # a client built without decode_responses
            try:
                return value.decode("utf-8")
            except UnicodeDecodeError:
                return None  # a corrupt value reads as a miss, like a hostile one
        return value

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if ttl_seconds < 1:
            return  # Redis refuses `EX 0`; a value that must not outlive 0 s is not stored
        try:
            self._client.set(key, value, ex=ttl_seconds)
        except Exception:  # noqa: BLE001
            raise CacheUnavailable from None

    def delete(self, key: str) -> None:
        try:
            self._client.delete(key)
        except Exception:  # noqa: BLE001
            raise CacheUnavailable from None

    def increment(self, key: str, ttl_seconds: int) -> int:
        """INCR and EXPIRE in one MULTI/EXEC, so the counter never exists without its expiry.
        `EXPIRE 0` would delete it at once, so the expiry is at least 1 s."""
        try:
            with self._client.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, max(1, ttl_seconds))
                reply = pipe.execute()
            count = reply[0]
            if isinstance(count, bytes | str):
                count = int(count)
            if not isinstance(count, int) or isinstance(count, bool):
                raise TypeError("not a count")
        except Exception:  # noqa: BLE001 - the port promises CacheUnavailable and nothing else
            raise CacheUnavailable from None
        return count

    def ping(self) -> bool:
        """True when Redis answers (`/ready`, informational). Never raises; the error is dropped."""
        try:
            return bool(self._client.ping())
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        with contextlib.suppress(Exception):  # shutting down: nothing to do about it
            self._client.close()
