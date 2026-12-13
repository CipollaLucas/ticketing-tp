"""Shared plumbing of the two chat adapters (design D14): one streamed POST that never raises.

Each adapter supplies its URL, its body, its headers and a `LineParser` for its wire format
(Ollama's NDJSON, or server-sent events). This module sends the request, reads the body line by
line, checks the monotonic deadline after every read, and turns every way the call can fail into
one last `ChatPiece` with a `failure`. Only the failure reason and a status code are logged:
never the request, the reply, a reasoning field, an error body or a header.
"""

import codecs
import json
import logging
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
    # The read timeout bounds a silent upstream; the per-read deadline check bounds a slow drip,
    # which would never trip a per-read timeout.
    timeout = httpx.Timeout(remaining, connect=min(CONNECT_TIMEOUT_SECONDS, remaining))
    try:
        with (
            httpx.Client(timeout=timeout, transport=transport) as client,
            client.stream("POST", url, json=body, headers=headers) as response,
        ):
            if response.status_code != 200:
                # The error body is never read: it may echo the request or the key.
                return _failure(provider, "http_status", response.status_code)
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
            return _failure(provider, "malformed_response")  # the body ended before the reply
    except (_DeadlinePassed, httpx.TimeoutException):
        return _failure(provider, "timeout")
    except MalformedStream:
        return _failure(provider, "malformed_response")
    except (httpx.HTTPError, httpx.StreamError, httpx.InvalidURL, UnicodeError, OSError):
        # A refused connection, a reset, a bad URL, or a header or body that cannot be encoded
        # (a non-ASCII key, a lone surrogate). The exception may quote the key or the text.
        return _failure(provider, "transport_error")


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
