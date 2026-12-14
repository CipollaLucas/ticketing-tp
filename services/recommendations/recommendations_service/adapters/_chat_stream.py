"""Shared plumbing of the two chat adapters (`stage-ii-event-chat` design D3, D4): one streamed
POST that never raises.

Each adapter supplies its URL, its body, its headers and a `LineParser` for its wire format
(Ollama's NDJSON, or server-sent events). This module sends the request, reads the body line by
line, enforces the monotonic deadline (a check after every read, and a watchdog for a read that
never returns), and turns every way the call can fail into one last `ChatPiece` with a `failure`.
Only the failure reason and a status code are logged: never the request, the reply, a reasoning
field, an error body or a header.
"""

import codecs
import contextlib
import json
import logging
import socket
import threading
from collections.abc import Callable, Generator, Iterator
from typing import Any, Protocol

import httpx

from recommendations_service.domain.chat import ChatFailure, ChatPiece, ChatRequest, StopReason

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 2.0
# A chunk line is a few hundred bytes. An upstream that never ends its line is cut off here
# instead of growing the buffer until the deadline.
MAX_LINE_CHARS = 65_536

Clock = Callable[[], float]
WATCHDOG_THREAD_NAME = "chat-deadline-watchdog"


class MalformedStream(Exception):
    """The upstream sent something that is not a chat chunk. Carries no upstream text."""


class _DeadlinePassed(Exception):
    pass


class LineParser(Protocol):
    def line(self, line: str) -> tuple[str, StopReason | None]:
        """The answer content of one line (often ""), and the stop reason once the reply ended.
        Raises `MalformedStream` for anything that is not a chunk of the expected shape."""
        ...

    def end(self) -> tuple[str, StopReason | None]:
        """Called when the body ended before the parser saw the end of the reply."""
        ...


def json_object(text: str) -> dict[str, Any]:
    """One chunk: a JSON object without an `error` member, else `MalformedStream`. The parse error,
    which would quote the upstream text, is dropped."""
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        raise MalformedStream from None
    if not isinstance(value, dict) or "error" in value:
        raise MalformedStream
    return value


def optional_text(value: object) -> str:
    """A content field: a string, or absent/null (no text in this chunk)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise MalformedStream
    return value


def stop_reason(value: object) -> StopReason:
    """`length` when the output cap ended the reply; any other ending is a plain stop."""
    return "length" if value == "length" else "stop"


class _Watchdog:
    """Shuts the response's socket down when the deadline passes.

    httpx fixes the read timeout when the request is sent, so a read blocked on an upstream that
    went silent mid-reply would otherwise last until that timeout: up to about twice the chat
    timeout. `response.close()` from another thread does not wake such a read; shutting the
    socket down does, and the read then fails. Once `cancel()` has returned, the watchdog never
    touches the socket, so it cannot act after the call finished or its generator was closed.
    """

    def __init__(self, response: httpx.Response, seconds: float) -> None:
        self.fired = False
        self._response = response
        self._lock = threading.Lock()
        self._cancelled = False
        self._timer = threading.Timer(seconds, self.fire)
        self._timer.name = WATCHDOG_THREAD_NAME
        self._timer.daemon = True
        self._timer.start()

    def fire(self) -> None:
        with self._lock:
            if self._cancelled:
                return
            self.fired = True
            network = self._response.extensions.get("network_stream")
            sock = network.get_extra_info("socket") if network is not None else None
            if sock is not None:
                with contextlib.suppress(OSError):  # already closed by the peer
                    sock.shutdown(socket.SHUT_RDWR)

    def cancel(self) -> None:
        with self._lock:  # waits for a `fire` in progress, so none can follow
            self._cancelled = True
        self._timer.cancel()

    def stopped(self, timeout: float) -> bool:
        """Whether the timer thread ended within `timeout` seconds: after that it can never act."""
        self._timer.join(timeout)
        return not self._timer.is_alive()


def stream_chat(
    *,
    provider: str,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    request: ChatRequest,
    parser: LineParser,
    clock: Clock,
    transport: httpx.BaseTransport | None,
) -> Generator[ChatPiece, None, None]:
    """Content pieces as they arrive, then one last piece with `stop` or `failure`. The upstream
    connection is closed before that last piece is yielded, and when the generator is closed."""
    last = yield from _content(
        provider=provider,
        url=url,
        body=body,
        headers=headers,
        request=request,
        parser=parser,
        clock=clock,
        transport=transport,
    )
    yield last


def _content(
    *,
    provider: str,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    request: ChatRequest,
    parser: LineParser,
    clock: Clock,
    transport: httpx.BaseTransport | None,
) -> Generator[ChatPiece, None, ChatPiece]:
    remaining = request.deadline - clock()
    if remaining <= 0:
        return _failure(provider, "timeout")
    # Until the response headers arrive, the connect timeout and a read timeout of the time left
    # bound the call. After them the watchdog ends a read that never returns at the deadline,
    # and the check after every read ends a slow drip, which would never trip either timeout.
    timeout = httpx.Timeout(remaining, connect=min(CONNECT_TIMEOUT_SECONDS, remaining))
    watchdog: _Watchdog | None = None

    def late() -> bool:
        """The deadline passed: a failure now is the deadline's doing (a woken read fails)."""
        return (watchdog is not None and watchdog.fired) or clock() >= request.deadline

    try:
        with (
            httpx.Client(timeout=timeout, transport=transport) as client,
            client.stream("POST", url, json=body, headers=headers) as response,
        ):
            if response.status_code != 200:
                # The error body is never read: it may echo the request or the key.
                return _failure(provider, "http_status", response.status_code)
            left = request.deadline - clock()
            if left <= 0:
                return _failure(provider, "timeout")
            watchdog = _Watchdog(response, left)
            try:
                for line in _lines(response, request.deadline, clock):
                    text, stop = parser.line(line)
                    if text:
                        yield ChatPiece(text=text)
                    if stop is not None:
                        return ChatPiece(stop=stop)
                text, stop = parser.end()
                if text:
                    yield ChatPiece(text=text)
                if stop is not None:
                    return ChatPiece(stop=stop)
                # The body ended before the reply did (a woken read can end it too).
                return _failure(provider, "timeout" if late() else "malformed_response")
            finally:
                watchdog.cancel()  # also when the generator is closed at a `yield`
    except (_DeadlinePassed, httpx.TimeoutException):
        return _failure(provider, "timeout")
    except MalformedStream:
        return _failure(provider, "timeout" if late() else "malformed_response")
    except (httpx.HTTPError, httpx.StreamError, httpx.InvalidURL, UnicodeError, OSError):
        # A refused connection, a reset, a read woken by the watchdog, a bad URL, or a header or
        # body that cannot be encoded (a non-ASCII key, a lone surrogate). The exception may quote
        # the key or the text, so it is dropped.
        return _failure(provider, "timeout" if late() else "transport_error")


def _lines(response: httpx.Response, deadline: float, clock: Clock) -> Iterator[str]:
    """The body's lines, decoded as UTF-8 across reads; `\\r\\n` and `\\n` both end a line."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    pending = ""
    for data in response.iter_bytes():
        if clock() >= deadline:
            raise _DeadlinePassed
        try:
            pending += decoder.decode(data)
        except UnicodeDecodeError:
            raise MalformedStream from None
        *complete, pending = pending.split("\n")
        if len(pending) > MAX_LINE_CHARS:
            raise MalformedStream
        for line in complete:
            yield line.removesuffix("\r")
    try:
        pending += decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        raise MalformedStream from None
    if pending:
        yield pending.removesuffix("\r")


def _failure(provider: str, reason: ChatFailure, status: int | None = None) -> ChatPiece:
    if status is None:
        logger.warning("chat provider=%s unavailable: %s", provider, reason)
    else:
        logger.warning("chat provider=%s unavailable: %s %d", provider, reason, status)
    return ChatPiece(failure=reason)
