"""The whole-turn deadline on a real socket (design D14, `event-chat` "Chat generation is bounded").

httpx fixes the read timeout when the request is sent, so a provider that sends a chunk and then
goes silent would hold a read until that timeout: up to about twice the chat timeout. The
adapters arm a watchdog that shuts the socket down at the deadline. These tests run both adapters
against a local HTTP server (no model, no network beyond 127.0.0.1) and assert only an upper
bound on the elapsed time, so a loaded runner cannot make them flake.

The silent-upstream case sends its one chunk shortly before the deadline: sent at once, the read
timeout (the time left when the request was sent) would end the call near the deadline anyway, and
the test could not tell the watchdog from its absence. Without the watchdog that case ends at about
DEADLINE + FIRST_CHUNK_AT (2.8 s), above UPPER_BOUND; with it, at about DEADLINE (1.5 s).
"""

import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator

import httpx
import pytest
from chat_upstream import NOW, Monotonic, Upstream, chat_request, events, streaming

from recommendations_service.adapters import _chat_stream
from recommendations_service.adapters._chat_stream import WATCHDOG_THREAD_NAME, _Watchdog
from recommendations_service.adapters.chat_ollama import OllamaChat
from recommendations_service.adapters.chat_openai_compat import OpenAiCompatChat
from recommendations_service.domain.chat import ChatPiece, ChatPort, ChatRequest, build_chat_request

MODEL = "gemma4:e4b"
DEADLINE = 1.5
FIRST_CHUNK_AT = 1.3
UPPER_BOUND = 2.3
SILENCE = 10.0

OLLAMA_FIRST = (
    json.dumps(
        {"message": {"role": "assistant", "content": '{"answer": "Hola'}, "done": False}
    ).encode()
    + b"\n"
)
OLLAMA_LAST = (
    json.dumps(
        {"message": {"role": "assistant", "content": '."}'}, "done": True, "done_reason": "stop"}
    ).encode()
    + b"\n"
)
SSE_FIRST = (
    b"data: "
    + json.dumps(
        {"choices": [{"index": 0, "delta": {"content": '{"answer": "Hola'}, "finish_reason": None}]}
    ).encode()
    + b"\n\n"
)
SSE_LAST = (
    b"data: "
    + json.dumps(
        {"choices": [{"index": 0, "delta": {"content": '."}'}, "finish_reason": "stop"}]}
    ).encode()
    + b"\n\ndata: [DONE]\n\n"
)


class LocalProvider:
    """One-connection HTTP/1.1 server: it reads the request, answers 200 with a chunked body,
    waits `delay` seconds, sends `chunks`, and then either ends the body or stays silent until
    released."""

    def __init__(self, chunks: list[bytes], *, end: bool, delay: float = 0.0) -> None:
        self._chunks = chunks
        self._end = end
        self._delay = delay
        self._release = threading.Event()
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        conn, _ = self._listener.accept()
        with conn:
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(65536)
            head, _, body = data.partition(b"\r\n\r\n")
            match = re.search(rb"content-length: *(\d+)", head, re.IGNORECASE)
            length = int(match.group(1)) if match else 0
            while len(body) < length:
                body += conn.recv(65536)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nTransfer-Encoding: chunked\r\n\r\n"
            )
            if self._release.wait(self._delay):
                return
            for chunk in self._chunks:
                conn.sendall(b"%x\r\n%s\r\n" % (len(chunk), chunk))
            if self._end:
                conn.sendall(b"0\r\n\r\n")
            self._release.wait(SILENCE)

    def close(self) -> None:
        self._release.set()
        self._listener.close()
        self._thread.join(timeout=2)


def real_request(deadline: float = DEADLINE) -> ChatRequest:
    """A request whose deadline is on the real monotonic clock, as in production."""
    return build_chat_request(
        now=NOW,
        events=events(3),
        history=[],
        message="¿Qué jazz hay?",
        max_tokens=256,
        deadline=time.monotonic() + deadline,
    )


ADAPTERS: dict[str, tuple[Callable[[str], ChatPort], bytes, bytes]] = {
    "ollama": (lambda url: OllamaChat(url, MODEL), OLLAMA_FIRST, OLLAMA_LAST),
    "openai_compat": (lambda url: OpenAiCompatChat(url + "/v1", MODEL), SSE_FIRST, SSE_LAST),
}


@pytest.fixture
def armed(monkeypatch: pytest.MonkeyPatch) -> list[_Watchdog]:
    """Every watchdog the adapters arm during the test."""
    created: list[_Watchdog] = []

    class Recording(_Watchdog):
        def __init__(self, response: httpx.Response, seconds: float) -> None:
            super().__init__(response, seconds)
            created.append(self)

    monkeypatch.setattr(_chat_stream, "_Watchdog", Recording)
    return created


def finished(watchdogs: list[_Watchdog]) -> bool:
    """Each watchdog's timer thread ended (given a second), so it can no longer act."""
    for watchdog in watchdogs:
        watchdog._timer.join(timeout=1.0)
    return all(not watchdog._timer.is_alive() for watchdog in watchdogs)


@pytest.mark.parametrize("provider", list(ADAPTERS))
def test_a_silent_upstream_ends_in_timeout_at_the_deadline(provider, armed):
    build, first, _ = ADAPTERS[provider]
    server = LocalProvider([first], end=False, delay=FIRST_CHUNK_AT)
    try:
        started = time.monotonic()
        pieces = list(build(f"http://127.0.0.1:{server.port}").stream(real_request()))
        elapsed = time.monotonic() - started
    finally:
        server.close()

    assert pieces[0] == ChatPiece('{"answer": "Hola')
    assert pieces[-1] == ChatPiece(failure="timeout")
    assert elapsed < UPPER_BOUND  # without the watchdog: about DEADLINE + FIRST_CHUNK_AT
    assert len(armed) == 1 and armed[0].fired is True
    assert armed[0]._timer.name == WATCHDOG_THREAD_NAME
    assert finished(armed)


@pytest.mark.parametrize("provider", list(ADAPTERS))
def test_a_finished_call_leaves_no_watchdog_behind(provider, armed):
    build, first, last = ADAPTERS[provider]
    server = LocalProvider([first, last], end=True)
    try:
        pieces = list(build(f"http://127.0.0.1:{server.port}").stream(real_request(SILENCE)))
    finally:
        server.close()

    assert pieces[-1] == ChatPiece(stop="stop")
    assert len(armed) == 1, "a watchdog was armed for the call"
    assert finished(armed)  # cancelled when the call ended
    assert armed[0].fired is False


@pytest.mark.parametrize("provider", list(ADAPTERS))
def test_closing_the_generator_cancels_the_watchdog(provider, armed):
    build, first, _ = ADAPTERS[provider]
    server = LocalProvider([first], end=False)
    try:
        stream = build(f"http://127.0.0.1:{server.port}").stream(real_request(SILENCE))
        assert next(stream) == ChatPiece('{"answer": "Hola')
        stream.close()
    finally:
        server.close()

    assert len(armed) == 1
    assert finished(armed)  # cancelled by the close, long before its 10 s deadline
    assert armed[0].fired is False


# --------------------------------------------------------------------------- the watchdog itself


class FakeSocket:
    def __init__(self) -> None:
        self.shutdowns: list[int] = []

    def shutdown(self, how: int) -> None:
        self.shutdowns.append(how)


class FakeNetworkStream:
    def __init__(self, sock: FakeSocket) -> None:
        self._sock = sock

    def get_extra_info(self, name: str) -> object:
        return self._sock if name == "socket" else None


class FakeResponse:
    def __init__(self, sock: FakeSocket | None) -> None:
        self.extensions = {} if sock is None else {"network_stream": FakeNetworkStream(sock)}


def test_the_watchdog_shuts_the_socket_down_when_it_fires():
    sock = FakeSocket()
    watchdog = _Watchdog(FakeResponse(sock), 60.0)
    watchdog.fire()
    watchdog.cancel()

    assert watchdog.fired is True
    assert sock.shutdowns == [socket.SHUT_RDWR]


def test_a_cancelled_watchdog_never_touches_the_socket():
    sock = FakeSocket()
    watchdog = _Watchdog(FakeResponse(sock), 60.0)
    watchdog.cancel()
    watchdog.fire()  # the timer firing late, after the call finished

    assert watchdog.fired is False
    assert sock.shutdowns == []


def test_a_watchdog_without_a_socket_only_records_that_it_fired():
    watchdog = _Watchdog(FakeResponse(None), 60.0)
    watchdog.fire()
    watchdog.cancel()
    assert watchdog.fired is True


def test_the_watchdog_fires_on_its_own_at_the_interval():
    sock = FakeSocket()
    watchdog = _Watchdog(FakeResponse(sock), 0.05)
    assert finished([watchdog])  # the timer fired after 50 ms and its thread ended
    watchdog.cancel()
    assert watchdog.fired is True and sock.shutdowns == [socket.SHUT_RDWR]


# --------------------------------------------------------------------------- the mapping (mock)


class FailsAfterTheDeadline(httpx.SyncByteStream):
    """One line, then the clock passes the deadline and the read fails as a woken socket does."""

    def __init__(self, clock: Monotonic, line: bytes) -> None:
        self._clock = clock
        self._line = line

    def __iter__(self) -> Iterator[bytes]:
        yield self._line
        self._clock.advance(60.0)
        raise httpx.RemoteProtocolError("peer closed connection without sending complete body")


@pytest.mark.parametrize("provider", list(ADAPTERS))
def test_a_transport_error_after_the_deadline_is_a_timeout(provider):
    clock = Monotonic()
    _, first, _ = ADAPTERS[provider]
    upstream = Upstream(streaming(FailsAfterTheDeadline(clock, first)))
    chat: ChatPort
    if provider == "ollama":
        chat = OllamaChat("http://x", MODEL, transport=upstream.transport, clock=clock)
    else:
        chat = OpenAiCompatChat("http://x/v1", MODEL, transport=upstream.transport, clock=clock)
    pieces = list(chat.stream(chat_request(clock)))
    assert pieces[-1] == ChatPiece(failure="timeout")


def test_a_transport_error_before_the_deadline_stays_a_transport_error():
    clock = Monotonic()

    class Resets(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            yield OLLAMA_FIRST
            raise httpx.RemoteProtocolError("peer closed connection")

    upstream = Upstream(streaming(Resets()))
    chat = OllamaChat("http://x", MODEL, transport=upstream.transport, clock=clock)
    assert list(chat.stream(chat_request(clock)))[-1] == ChatPiece(failure="transport_error")
