"""Fake chat providers for the adapter tests: an `httpx.MockTransport` handler that records every
request, and a response body served piece by piece that can advance a fake monotonic clock, fail
mid-way, and record that it was closed. No network and no model."""

from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime

import httpx

from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.chat import ChatPiece, ChatRequest, build_chat_request

START = 1000.0
TIMEOUT = 10.0
MESSAGE = "¿Qué jazz hay este mes?"
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


class Monotonic:
    """A monotonic clock the test moves by hand."""

    def __init__(self, now: float = START) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Body(httpx.SyncByteStream):
    """A response body served one piece per read. Each read can advance the clock first, and a
    read can raise instead (a timeout or a reset in the middle of the stream)."""

    def __init__(
        self,
        pieces: Sequence[bytes],
        *,
        clock: Monotonic | None = None,
        step: float = 0.0,
        fail_at: int | None = None,
        error: Exception | None = None,
    ) -> None:
        self.pieces = list(pieces)
        self.clock = clock
        self.step = step
        self.fail_at = fail_at
        self.error = error
        self.served = 0
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        for index, piece in enumerate(self.pieces):
            if index == self.fail_at and self.error is not None:
                raise self.error
            if self.clock is not None:
                self.clock.advance(self.step)
            self.served += 1
            yield piece

    def close(self) -> None:
        self.closed = True


class Upstream:
    """The MockTransport handler: records each request, then answers with `respond`."""

    def __init__(self, respond: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self._respond = respond

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def streaming(
    body: httpx.SyncByteStream, status: int = 200
) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, stream=body)


def raising(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def respond(request: httpx.Request) -> httpx.Response:
        raise error

    return respond


def split_bytes(data: bytes, size: int) -> list[bytes]:
    """Cut a body into reads of `size` bytes, so lines and UTF-8 characters straddle reads."""
    return [data[i : i + size] for i in range(0, len(data), size)]


def events(count: int = 5) -> list[EventInfo]:
    return [
        EventInfo(
            id=f"00000000-0000-4000-8000-{n:012d}",
            name=f"Noche de jazz {n}",
            venue=f"Club {n}",
            description="Jazz en vivo.",
            owner_id="33333333-3333-4333-8333-333333333333",
            start_at=datetime(2026, 12, 14 + n, 21, 0, tzinfo=UTC),
        )
        for n in range(1, count + 1)
    ]


def chat_request(
    clock: Monotonic, *, message: str = MESSAGE, max_tokens: int = 256, timeout: float = TIMEOUT
) -> ChatRequest:
    return build_chat_request(
        now=NOW,
        events=events(),
        history=["Busco jazz"],
        message=message,
        max_tokens=max_tokens,
        deadline=clock() + timeout,
    )


def texts(pieces: Sequence[ChatPiece]) -> str:
    return "".join(piece.text for piece in pieces)
