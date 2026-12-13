"""Fake chat providers for the adapter tests: an `httpx.MockTransport` handler that records every
request, a response body served piece by piece that can advance a fake monotonic clock, stall,
fail mid-way, and record that it was closed, and the two providers' wire shapes (Ollama's NDJSON
`message.content` lines and the OpenAI-compatible `delta.content` events). No network and no
model."""

import json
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
    """A response body served one piece per read. Each read can advance the clock first, the read
    at `stall_at` advances it by `stall` more (a provider that goes quiet), and a read can raise
    instead (a timeout or a reset in the middle of the stream)."""

    def __init__(
        self,
        pieces: Sequence[bytes],
        *,
        clock: Monotonic | None = None,
        step: float = 0.0,
        fail_at: int | None = None,
        error: Exception | None = None,
        stall_at: int | None = None,
        stall: float = 0.0,
    ) -> None:
        self.pieces = list(pieces)
        self.clock = clock
        self.step = step
        self.fail_at = fail_at
        self.error = error
        self.stall_at = stall_at
        self.stall = stall
        self.served = 0
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        for index, piece in enumerate(self.pieces):
            if index == self.fail_at and self.error is not None:
                raise self.error
            if self.clock is not None:
                self.clock.advance(self.step + (self.stall if index == self.stall_at else 0.0))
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


# --- The two providers' wire shapes ----------------------------------------------------------


def provider_json(value: object) -> str:
    """JSON as a provider writes it: UTF-8 text, except that a lone surrogate, which UTF-8 cannot
    carry, travels as its `\\uXXXX` escape (the whole envelope is then written in ASCII)."""
    text = json.dumps(value, ensure_ascii=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(value)
    return text


def ollama_lines(pieces: Sequence[str], *, thinking: str | None = None) -> bytes:
    """A native `/api/chat` stream in one read: one NDJSON line per content piece (the first two
    with a `thinking` field when given), then the `done` line."""
    lines = []
    for index, piece in enumerate(pieces):
        message = {"role": "assistant", "content": piece}
        if thinking is not None and index < 2:
            message["thinking"] = thinking
        lines.append(provider_json({"message": message, "done": False}))
    lines.append(json.dumps({"message": {"role": "assistant", "content": ""}, "done": True,
                             "done_reason": "stop"}))  # fmt: skip
    return ("\n".join(lines) + "\n").encode("utf-8")


def sse_chunk(content: str | None = None, *, finish: str | None = None, **delta: str) -> str:
    """One OpenAI-compatible server-sent event: a `delta` (content, reasoning...) or a finish."""
    if content is not None:
        delta["content"] = content
    data = {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return "data: " + provider_json(data) + "\n\n"


def sse_body(pieces: Sequence[str], *, reasoning: str | None = None, done: bool = True) -> bytes:
    """An OpenAI-compatible stream in one read: reasoning deltas first when given, one content
    delta per piece, then the finish and `[DONE]`."""
    events = []
    if reasoning is not None:
        events.append(sse_chunk(reasoning=reasoning))
        events.append(sse_chunk(reasoning_content=reasoning))
    events += [sse_chunk(piece) for piece in pieces]
    if done:
        events.append(sse_chunk(finish="stop"))
        events.append("data: [DONE]\n\n")
    return "".join(events).encode("utf-8")


def wire_reads(
    provider: str, pieces: Sequence[str], *, reasoning: str | None = None
) -> list[bytes]:
    """The reply as `provider` streams it, one upstream read per chunk: Ollama's NDJSON lines
    (`message.content`, with `message.thinking` on the first two when `reasoning` is given) or
    the OpenAI-compatible events (`delta.content`, after `delta.reasoning` and
    `delta.reasoning_content` deltas when given), each followed by the provider's own ending."""
    if provider == "ollama":
        body = ollama_lines(pieces, thinking=reasoning).decode("utf-8")
        return [line.encode("utf-8") + b"\n" for line in body.removesuffix("\n").split("\n")]
    if provider != "openai_compat":
        raise ValueError(provider)
    events = sse_body(pieces, reasoning=reasoning).decode("utf-8")
    return [event.encode("utf-8") + b"\n\n" for event in events.removesuffix("\n\n").split("\n\n")]
