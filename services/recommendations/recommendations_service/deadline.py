"""One overall deadline for a request (hardening point 5).

The Gateway stops waiting for an upstream after 5 s (`proxy_read_timeout 5s`), but one
recommendation request makes several outbound calls, each with its own timeout (2 s for Identity,
Events and Ticketing, 3 s for the embedding provider), so their sum can pass it. The route opens
`request_deadline(...)` around the use case; every outbound call then asks `cap(...)` for the time
it may take: the configured timeout, or what is left of the deadline if that is less, and `None`
when nothing is left, in which case the call is not made and counts as a timeout. The use case
needs no change: an unavailable signal already degrades the answer as the spec says.

The deadline travels in a `ContextVar`, so it reaches the adapters without a parameter on every
port. The route is a plain `def` that FastAPI runs in a worker thread, which owns a copy of the
context; the deadline of one request therefore never leaks into another. Outside a request (the
warm-up, the reindex CLI) none is set and `cap` returns the timeout untouched.

Not covered: a PostgreSQL statement that never returns (the engine bounds the connect, not the
query) and a peer that sends one byte per second (httpx's read timeout is per read, not total).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_deadline_at: ContextVar[float | None] = ContextVar("recommendations_deadline_at", default=None)


@contextmanager
def request_deadline(seconds: float) -> Iterator[None]:
    """Set a deadline `seconds` from now for the code inside the block. Zero or less is none."""
    token = _deadline_at.set(monotonic() + seconds if seconds > 0 else None)
    try:
        yield
    finally:
        _deadline_at.reset(token)


def remaining() -> float | None:
    """Seconds left (never negative), or None when there is no deadline."""
    at = _deadline_at.get()
    return None if at is None else max(0.0, at - monotonic())


def cap(timeout: float) -> float | None:
    """The timeout a call may use: `timeout` without a deadline, the smaller of it and what is
    left with one, and None when the deadline has passed (the call must not be made)."""
    left = remaining()
    if left is None:
        return timeout
    if left <= 0:
        return None
    return min(timeout, left)
