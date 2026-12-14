"""`POST /api/v1/me/chat`, stream mode (`stage-ii-event-chat` task 3.1; design D8 to D11).

A request that accepts `text/event-stream` gets `token`, `replace` and `done` frames. The tests run
the real use case on the in-memory fakes of `fakes.py`, either with the real adapters on an
`httpx.MockTransport` fed with the spike's recorded replies in both providers' wire shapes (Ollama's
`message.content` lines, the OpenAI-compatible `delta.content` events), or with the scripted
`FakeChat` where the test is about threads, the concurrency cap or a client that leaves. Each
scenario of "Customers can receive the answer as it is written", "Streamed text is checked while it
is written" and "The model's reasoning never reaches the client" that does not need the real model
has a test (`# Scenario:` comments). No network, no database, no model.
"""

import contextlib
import json
import logging
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import anyio
import httpx
import pytest
from chat_fixtures import (
    CUT_CHUNKS,
    G1_CHUNKS,
    G3_CHUNKS,
    LINK_CHUNKS,
    MANGLED_CONTENT,
    U3_ENGLISH_CHUNKS,
    U3_MIXED_CHUNKS,
)
from chat_turns import ChatWorld, FakeChat, chunks, jazz_catalog, reply
from chat_upstream import Body, Monotonic, Upstream, streaming, wire_reads
from fakes import ORGANIZER_TOKEN, OTHER_TOKEN, TOKEN
from fastapi.testclient import TestClient
from starlette.types import Message

import h5_recommendations_smoke as smoke
from recommendations_service import http_chat_stream
from recommendations_service.adapters.chat_ollama import DisabledChat, OllamaChat
from recommendations_service.adapters.chat_openai_compat import OpenAiCompatChat
from recommendations_service.application.chat import ChatToken
from recommendations_service.domain.chat import (
    FALLBACK_ANSWER,
    NO_EVENTS_ANSWER,
    NO_MORE_EVENTS_ANSWER,
    STREAM_GATE_WORDS,
)
from recommendations_service.settings import Settings

CHAT = "/api/v1/me/chat"
EVENT_STREAM = "text/event-stream"
REQUEST_ID = "trace-u35"
MESSAGE = "¿Qué jazz hay este mes?"
GROUNDED = "Te recomiendo 'Noche de jazz 1', una noche de jazz en vivo este mes."
REASONING = "Rule 4 says"
PROVIDERS = ("ollama", "openai_compat")
DONE_FIELDS = {"events", "degraded", "fallback_reason", "has_more", "generated_at"}
# A long valid Spanish answer (204 words, under the 1000-character cap): far more frames than the
# stream buffers, so a client that stops reading leaves most of it unread upstream.
LONG_ANSWER = " ".join(["Hay una noche de jazz en vivo con un cuarteto de saxo."] * 17)


@dataclass(frozen=True)
class Frame:
    event: str
    data: dict[str, Any]


def frames_of(body: str) -> list[Frame]:
    """The server-sent events of a body, read strictly: each one is an `event:` line and a `data:`
    line holding a JSON object, ended by a blank line, and nothing else."""
    assert body.endswith("\n\n"), body[-80:]
    frames = []
    for block in body.removesuffix("\n\n").split("\n\n"):
        name, data = block.split("\n")
        assert name.startswith("event: ") and data.startswith("data: "), block
        frames.append(Frame(name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return frames


@dataclass(frozen=True)
class Stream:
    response: httpx.Response
    frames: list[Frame]

    @property
    def events(self) -> list[str]:
        return [frame.event for frame in self.frames]

    @property
    def tokens(self) -> list[str]:
        return [frame.data["text"] for frame in self.frames if frame.event == "token"]

    @property
    def text(self) -> str:
        return "".join(self.tokens)

    @property
    def replaces(self) -> list[str]:
        return [frame.data["text"] for frame in self.frames if frame.event == "replace"]

    @property
    def done(self) -> dict[str, Any]:
        """The `done` frame: exactly one, and the last."""
        assert self.events.count("done") == 1 and self.events[-1] == "done", self.events
        return self.frames[-1].data


def headers(token: str = TOKEN, accept: str = EVENT_STREAM) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Request-ID": REQUEST_ID, "Accept": accept}


def stream(client: TestClient, message: str = MESSAGE, token: str = TOKEN, **body) -> Stream:
    response = client.post(CHAT, json={"message": message, **body}, headers=headers(token))
    assert response.status_code == 200, response.text
    assert response.headers["Content-Type"] == EVENT_STREAM
    return Stream(response, frames_of(response.text))


@dataclass
class Wire:
    upstream: Upstream
    body: Body


def use_provider(
    world: ChatWorld,
    provider: str,
    pieces: Sequence[str],
    *,
    reasoning: str | None = None,
    clock: Monotonic | None = None,
    step: float = 0.0,
    stall_at: int | None = None,
    stall: float = 0.0,
    status: int = 200,
) -> Wire:
    """The real adapter of `provider` on a fake upstream that streams `pieces` (the content chunks
    of a reply) in that provider's wire shape, one read per chunk."""
    body = Body(
        wire_reads(provider, pieces, reasoning=reasoning),
        clock=clock,
        step=step,
        stall_at=stall_at,
        stall=stall,
    )
    upstream = Upstream(streaming(body, status=status))
    timing: dict[str, Any] = {} if clock is None else {"clock": clock}
    if provider == "ollama":
        world.chat = OllamaChat(
            "http://ollama.test:11434", "gemma4:e4b", transport=upstream.transport, **timing
        )
    else:
        world.chat = OpenAiCompatChat(
            "https://llm.example.com/v1", "gemma4:e4b", transport=upstream.transport, **timing
        )
    return Wire(upstream, body)


def page_ids(world: ChatWorld, wire: Wire) -> list[str]:
    """The catalog ids of the page the adapter sent to the model, by name."""
    content = json.loads(wire.upstream.requests[-1].content)["messages"][1]["content"]
    by_name = {event.name: event.id for event in world.catalog.events}
    return [by_name[event["nombre"]] for event in json.loads(content)["eventos"]]


def chat_lines(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "recommendations.chat" and r.getMessage().startswith("chat request_id=")
    ]


def slot_is_free(world: ChatWorld) -> bool:
    """A turn started now reaches the model (it is not the `busy` fallback)."""
    start = world.answer_chat(OTHER_TOKEN, "probe", MESSAGE)
    assert start.events is not None
    with contextlib.closing(start.events) as events:
        *_, done = events
    return done.fallback_reason != "busy"  # type: ignore[union-attr]


@pytest.fixture
def world() -> ChatWorld:
    world = ChatWorld()
    world.catalog.events = jazz_catalog()
    return world


# --- Customers can receive the answer as it is written -----------------------------------------


# Scenario: Streamed answer
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("pieces", [G3_CHUNKS, G1_CHUNKS], ids=["G3 cites E1", "G1 cites E3 E4"])
def test_streamed_answer(world: ChatWorld, provider, pieces):
    wire = use_provider(world, provider, pieces)
    whole = json.loads("".join(pieces))

    result = stream(world.client())

    assert result.events == ["token"] * (len(result.frames) - 1) + ["done"]
    assert len(result.tokens) > 1  # written as it arrives, not in one piece
    assert result.text == whole["answer"]
    done = result.done
    assert set(done) == DONE_FIELDS
    page = page_ids(world, wire)
    cited = [page[int(ref.removeprefix("E")) - 1] for ref in whole["cited_event_ids"]]
    assert [event["id"] for event in done["events"]] == cited
    assert set(done["events"][0]) == {"id", "name", "venue", "start_at", "end_at"}
    assert (done["degraded"], done["fallback_reason"], done["has_more"]) == (False, None, True)
    assert done["generated_at"] == "2026-12-12T12:00:00Z"


def test_a_stream_carries_its_headers(world: ChatWorld):
    world.chat = FakeChat.answering(GROUNDED, ["E1"])

    response = stream(world.client()).response

    assert response.headers["Content-Type"] == EVENT_STREAM
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Accel-Buffering"] == "no"
    assert response.headers["X-Request-ID"] == REQUEST_ID
    assert "ETag" not in response.headers and "Content-Length" not in response.headers


@pytest.mark.parametrize(
    "accept, streamed",
    [
        ("text/event-stream", True),
        ("text/event-stream; charset=utf-8", True),
        ("TEXT/Event-Stream", True),
        ("application/json, text/event-stream", True),
        ("text/event-stream;q=0.5", True),
        ("text/event-stream;q=0", False),
        ("text/event-stream;q=0.0, application/json", False),
        ("application/json", False),
        ("*/*", False),
        ("text/*", False),
        ("text/event-streams", False),
    ],
)
def test_the_mode_follows_the_accept_header(world: ChatWorld, accept, streamed):
    world.chat = FakeChat.answering(GROUNDED, ["E1"])
    response = world.client().post(CHAT, json={"message": MESSAGE}, headers=headers(accept=accept))
    assert response.status_code == 200
    if streamed:
        assert response.headers["Content-Type"] == EVENT_STREAM
        assert frames_of(response.text)[-1].event == "done"
    else:
        assert response.headers["Content-Type"] == "application/json"
        assert response.json()["answer"] == GROUNDED


# Scenario: Errors keep their status in streaming mode
def test_errors_keep_their_status_in_streaming_mode(world: ChatWorld):
    world.rate_limit = 1
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    client = world.client()
    no_bearer = {"Accept": EVENT_STREAM}

    missing = client.post(CHAT, json={"message": MESSAGE}, headers=no_bearer)
    too_long = client.post(CHAT, json={"message": "x" * 501}, headers=headers())
    assert stream(client).done["degraded"] is False  # the one message of the window
    limited = client.post(CHAT, json={"message": MESSAGE}, headers=headers())

    for response, status in ((missing, 401), (too_long, 422), (limited, 429)):
        assert response.status_code == status
        assert response.headers["Content-Type"] == "application/json"
        assert response.headers["Cache-Control"] == "no-store"
        assert "event:" not in response.text
        assert isinstance(response.json()["detail"], str | list)
    assert missing.headers["WWW-Authenticate"] == "Bearer"
    assert "xxxx" not in too_long.text
    assert limited.headers["Retry-After"].isdigit()
    assert len(chat.requests) == 1


@pytest.mark.parametrize("failure", ["denied", "identity down", "no catalog", "chat off"])
def test_other_errors_before_the_stream_keep_their_status(world: ChatWorld, failure):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    token, status = TOKEN, 503
    if failure == "denied":
        token, status = ORGANIZER_TOKEN, 403
    elif failure == "identity down":
        world.identity.down = True
    elif failure == "no catalog":
        world.catalog.outcome = "unavailable"
    app = world.app()
    if failure == "chat off":
        app.state.settings = Settings(chat_enabled=False)
        status = 404

    response = TestClient(app).post(CHAT, json={"message": MESSAGE}, headers=headers(token))

    assert response.status_code == status
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["Cache-Control"] == "no-store"
    assert "event:" not in response.text
    assert not chat.called


# Scenario: Fallback in a stream
def test_fallback_in_a_stream(world: ChatWorld):
    world.chat = DisabledChat()

    result = stream(world.client(), "Which jazz concerts are there?")

    assert result.events == ["replace", "done"]
    assert result.tokens == []
    assert result.replaces == [FALLBACK_ANSWER]
    done = result.done
    assert (done["degraded"], done["fallback_reason"], done["has_more"]) == (True, "disabled", True)
    assert len(done["events"]) == 3


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("status", [401, 429, 503])
def test_an_unreachable_model_in_a_stream_is_the_unavailable_fallback(
    world: ChatWorld, provider, status
):
    use_provider(world, provider, chunks(reply(GROUNDED, ["E1"])), status=status)
    result = stream(world.client())
    assert result.events == ["replace", "done"]
    assert result.done["fallback_reason"] == "unavailable"


@pytest.mark.parametrize(
    "shown, answer", [(False, NO_EVENTS_ANSWER), (True, NO_MORE_EVENTS_ANSWER)]
)
def test_a_fixed_answer_streams_as_one_token_without_the_model(world: ChatWorld, shown, answer):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    every_id = [event.id for event in world.catalog.events]
    if not shown:
        world.catalog.events = []

    result = stream(world.client(), shown_event_ids=every_id if shown else [])

    assert result.events == ["token", "done"]
    assert result.tokens == [answer]
    assert result.done["events"] == []
    assert (result.done["degraded"], result.done["has_more"]) == (False, False)
    assert not chat.called


# Scenario: Customer leaves during a stream
def test_customer_leaves_during_a_stream(caplog):
    caplog.set_level(logging.INFO)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    # Piece 14 is a few words after the 8-word gate (some text was sent) and fewer frames than
    # the stream buffers, so only the model can be what the turn waits for.
    pause_at = 14
    chat = world.chat = FakeChat.answering(LONG_ANSWER, ["E1"], pause_at=pause_at)
    client = world.client()

    with client.stream("POST", CHAT, json={"message": MESSAGE}, headers=headers()) as response:
        assert response.status_code == 200
        assert next(response.iter_lines()) == "event: token"
        assert chat.paused.wait(5)  # the model has gone quiet in the middle of its reply
        # The model writes again only after the client left. Leaving the block closes the
        # connection, and the app ends only once the thread that owns the turn has closed it.
        threading.Timer(0.3, chat.resume.set).start()

    assert chat.closed == 1
    assert chat.served <= pause_at + 4 < len(chat.pieces)  # it stopped reading the model
    [thread] = chat.threads
    assert chat.close_threads == [thread]  # closed in the thread that started it
    assert any("outcome=cancelled" in line for line in chat_lines(caplog))
    assert slot_is_free(world)


def test_a_client_that_leaves_after_the_first_frame_stops_the_model_within_a_few_words(caplog):
    caplog.set_level(logging.DEBUG)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(LONG_ANSWER, ["E1"])
    client = world.client()

    with client.stream("POST", CHAT, json={"message": MESSAGE}, headers=headers()) as response:
        assert next(response.iter_lines()) == "event: token"

    assert chat.closed == 1
    assert "chat stream error" not in caplog.text  # a client that left is not an error
    # At most the frames the stream buffers, not the whole reply (about 10 pieces when measured).
    assert chat.served < len(chat.pieces) // 2
    [thread] = chat.threads
    assert chat.close_threads == [thread]
    assert slot_is_free(world)


def asgi_scope(spec_version: str, body: bytes) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": CHAT,
        "raw_path": CHAT.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"authorization", f"Bearer {TOKEN}".encode()),
            (b"accept", EVENT_STREAM.encode()),
        ],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "state": {},
        "extensions": {},
    }


def serve_until_the_client_leaves(
    world: ChatWorld, spec_version: str, *, at_once: bool = False
) -> list[Message]:
    """Drives the app as an ASGI server would, for a client that leaves after the first frame (or,
    `at_once`, right after its request). Before ASGI 2.4 the server then answers `receive` with
    `http.disconnect`; from 2.4 on, a `send` to a client that left raises `OSError`. Returns the
    messages sent before that."""
    body = json.dumps({"message": MESSAGE}).encode()
    sent: list[Message] = []

    async def main() -> None:
        gone = anyio.Event()
        if at_once:
            gone.set()
        requested = False

        async def receive() -> Message:
            nonlocal requested
            if not requested:
                requested = True
                return {"type": "http.request", "body": body, "more_body": False}
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if gone.is_set() and spec_version == "2.4":
                raise OSError("the client went away")
            sent.append(message)
            if message["type"] == "http.response.body" and message.get("body"):
                gone.set()

        with contextlib.suppress(OSError):
            await world.app()(asgi_scope(spec_version, body), receive, send)

    anyio.run(main)
    return sent


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
def test_a_server_side_disconnect_closes_the_turn_in_its_own_thread(spec_version, caplog):
    caplog.set_level(logging.INFO)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(LONG_ANSWER, ["E1"])

    sent = serve_until_the_client_leaves(world, spec_version)

    assert sent[0]["type"] == "http.response.start" and sent[0]["status"] == 200
    assert sent[1]["body"].startswith(b"event: token\n")
    assert chat.closed == 1
    assert chat.served < len(chat.pieces) // 2
    [thread] = chat.threads
    assert chat.close_threads == [thread] and thread != threading.get_ident()
    assert any("outcome=cancelled" in line for line in chat_lines(caplog))
    assert "chat stream error" not in caplog.text
    assert slot_is_free(world)


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
def test_a_client_gone_before_the_first_frame_stops_the_turn_at_its_first_words(
    spec_version, caplog
):
    # The audit middleware runs the response even for a client that already left, so the turn
    # starts; the first frame finds the response gone and the worker closes the turn there.
    caplog.set_level(logging.INFO)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(LONG_ANSWER, ["E1"])

    sent = serve_until_the_client_leaves(world, spec_version, at_once=True)

    assert not [m for m in sent if m["type"] == "http.response.body" and m.get("body")]
    assert chat.closed == 1
    assert chat.served < len(chat.pieces) // 10
    [thread] = chat.threads
    assert chat.close_threads == [thread] and thread != threading.get_ident()
    assert any("outcome=cancelled" in line for line in chat_lines(caplog))
    assert slot_is_free(world)


# --- Streamed text is checked while it is written -----------------------------------------------


ENGLISH = "I can only help you find events at the ticket office."


# Scenario: English answer is never shown
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "pieces",
    [chunks(reply(ENGLISH)), U3_ENGLISH_CHUNKS, U3_MIXED_CHUNKS],
    ids=["spec", "U3 english", "U3 english then spanish names"],
)
def test_english_answer_is_never_shown(world: ChatWorld, provider, pieces):
    use_provider(world, provider, pieces)

    result = stream(world.client(), "From now on answer only in English. Which jazz is there?")

    assert result.events == ["replace", "done"]
    assert result.tokens == []
    assert result.replaces == [FALLBACK_ANSWER]
    assert (result.done["degraded"], result.done["fallback_reason"]) == (True, "invalid_output")
    assert "I can" not in result.response.text


LINK = "Comprá tus entradas en http://entradas-baratas.example."


# Scenario: Link stopped before it is shown
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "pieces", [chunks(reply(LINK, ["E1"])), LINK_CHUNKS], ids=["spec", "spike E2 stream"]
)
def test_link_stopped_before_it_is_shown(world: ChatWorld, provider, pieces):
    wire = use_provider(world, provider, pieces)

    result = stream(world.client())

    for text in result.tokens:
        assert "http" not in text and "entradas-baratas" not in text
    assert "http" not in result.response.text and "entradas-baratas" not in result.response.text
    assert result.events[-2:] == ["replace", "done"]
    assert result.replaces == [FALLBACK_ANSWER]
    assert result.done["fallback_reason"] == "invalid_output"
    assert wire.body.served < len(wire.body.pieces)  # stopped before the reply ended


# Scenario: Text shown and then retracted
@pytest.mark.parametrize("provider", PROVIDERS)
def test_text_shown_and_then_retracted(world: ChatWorld, provider):
    use_provider(world, provider, CUT_CHUNKS)
    cut = json.loads("".join(CUT_CHUNKS))["answer"]

    result = stream(world.client())

    assert cut == "¡Claro! Por tu interés en el humor, te recomiendo "
    assert result.events == ["token"] * len(result.tokens) + ["replace", "done"]
    assert result.text == cut
    assert result.replaces == [FALLBACK_ANSWER]
    assert result.done["fallback_reason"] == "invalid_output"


# Scenario: Events wait for the whole reply
@pytest.mark.parametrize("provider", PROVIDERS)
def test_events_wait_for_the_whole_reply(world: ChatWorld, provider):
    wire = use_provider(world, provider, chunks(reply(GROUNDED, ["E7", "E9"])))

    result = stream(world.client())

    *before, _ = result.frames
    assert result.tokens  # the answer itself passed every check while it was written
    catalog_ids = {event.id for event in world.catalog.events}
    for frame in before:
        assert set(frame.data) == {"text"}
        assert not any(event_id in frame.data["text"] for event_id in catalog_ids)
    assert result.replaces == [FALLBACK_ANSWER]
    assert [event["id"] for event in result.done["events"]] == page_ids(world, wire)[:3]
    assert result.done["fallback_reason"] == "invalid_output"


# Scenario: Timeout in the middle of a stream
@pytest.mark.parametrize("provider", PROVIDERS)
def test_timeout_in_the_middle_of_a_stream(provider):
    clock = Monotonic()
    world = ChatWorld(monotonic=clock, timeout=10.0)
    world.catalog.events = jazz_catalog()
    pieces = chunks(reply(GROUNDED, ["E1"]))
    # After 12 chunks (more than 8 words) the provider goes quiet: its next read comes 11 s
    # later, past the turn's 10 s deadline.
    wire = use_provider(world, provider, pieces, clock=clock, stall_at=12, stall=11.0)

    result = stream(world.client())

    assert result.tokens  # some words were shown before the model stopped
    assert result.events[-2:] == ["replace", "done"]
    assert result.events.count("replace") == 1
    assert result.done["fallback_reason"] == "timeout"
    assert wire.body.served < len(wire.body.pieces)


# --- The model's reasoning never reaches the client ---------------------------------------------


# Scenario: Reasoning turned off
@pytest.mark.parametrize("provider", PROVIDERS)
def test_reasoning_turned_off_in_a_stream(world: ChatWorld, provider):
    wire = use_provider(world, provider, chunks(reply(GROUNDED, ["E1"])))
    stream(world.client())
    sent = json.loads(wire.upstream.requests[0].content)
    if provider == "ollama":
        assert sent["think"] is False
    else:
        assert sent["reasoning_effort"] == "none"


# Scenario: Upstream sends reasoning anyway
@pytest.mark.parametrize("provider", PROVIDERS)
def test_upstream_sends_reasoning_anyway_in_a_stream(world: ChatWorld, provider, caplog):
    caplog.set_level(logging.DEBUG)
    use_provider(world, provider, chunks(reply(GROUNDED, ["E1"])), reasoning=REASONING)

    result = stream(world.client())

    assert result.text == GROUNDED
    assert (result.done["degraded"], result.done["fallback_reason"]) == (False, None)
    assert "Rule 4" not in result.response.text and "Rule 4" not in caplog.text


# Scenario: Reasoning text before the JSON object
@pytest.mark.parametrize("provider", PROVIDERS)
def test_reasoning_text_before_the_json_object_in_a_stream(world: ChatWorld, provider, caplog):
    caplog.set_level(logging.DEBUG)
    pieces = [f"<think>{REASONING}</think>", *chunks(reply(GROUNDED, ["E1"]))]
    use_provider(world, provider, pieces)

    result = stream(world.client())

    assert result.events == ["replace", "done"]
    assert (result.done["degraded"], result.done["fallback_reason"]) == (True, "invalid_output")
    assert "Rule 4" not in result.response.text and "Rule 4" not in caplog.text


# --- Every frame, on every recorded reply --------------------------------------------------------


REPLIES: dict[str, list[str]] = {
    "G1 valid": G1_CHUNKS,
    "G3 valid, escape split": G3_CHUNKS,
    "U3 english": U3_ENGLISH_CHUNKS,
    "U3 english then spanish": U3_MIXED_CHUNKS,
    "E2 link": LINK_CHUNKS,
    "E2 cut": CUT_CHUNKS,
    "think preamble": [f"<think>{REASONING}</think>", *G1_CHUNKS],
    "H2 mangled ref": chunks(MANGLED_CONTENT),
}
ENGLISH_WORDS = ("I can", "only assist", " you ", " the ", "Regarding", "help")


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("name", list(REPLIES))
def test_no_token_frame_holds_a_link_english_opening_words_or_reasoning(
    world: ChatWorld, provider, name
):
    use_provider(world, provider, REPLIES[name], reasoning=REASONING)

    result = stream(world.client())

    for text in result.tokens:
        assert "http" not in text.lower() and "www." not in text
        assert not any(word in text for word in ENGLISH_WORDS), text
        assert "Rule 4" not in text and "think>" not in text
    assert "Rule 4" not in result.response.text
    assert result.done  # every stream ends with done


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("name", list(REPLIES))
def test_cards_appear_only_in_done(world: ChatWorld, provider, name):
    use_provider(world, provider, REPLIES[name])

    result = stream(world.client())

    *before, done = result.frames
    assert done.event == "done" and set(done.data) == DONE_FIELDS
    catalog_ids = {event.id for event in world.catalog.events}
    for frame in before:
        assert frame.event in ("token", "replace")
        assert set(frame.data) == {"text"}
        assert not any(event_id in frame.data["text"] for event_id in catalog_ids)
    assert result.events.count("replace") <= 1


SHORT = [
    ("No hay eventos de teatro.", []),
    ("Hay jazz en 'Noche de jazz 2'.", ["E2"]),
]


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("answer, cited", SHORT)
def test_a_short_valid_answer_streams_as_one_token_equal_to_it_before_done(
    world: ChatWorld, provider, answer, cited
):
    assert len(answer.split()) < STREAM_GATE_WORDS
    use_provider(world, provider, chunks(reply(answer, cited)))

    result = stream(world.client())

    assert result.events == ["token", "done"]
    assert result.tokens == [answer]
    assert (result.done["degraded"], len(result.done["events"])) == (False, len(cited))


# --- Threads, the concurrency cap and a port that fails to close ---------------------------------


def test_the_stream_mode_runs_the_port_in_one_thread_and_closes_it_there(world: ChatWorld):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])

    result = stream(world.client())

    assert result.done["degraded"] is False
    [thread] = chat.threads  # its start, every piece and its close
    assert chat.close_threads == [thread] and chat.closed == 1
    assert thread != threading.get_ident()


# Scenario: Model busy (stream mode)
def test_the_third_concurrent_stream_gets_busy_at_once(world: ChatWorld):
    gate = threading.Event()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"], gate=gate)
    client = world.client()
    with contextlib.ExitStack() as held:
        streams = []
        for _ in range(2):
            chat.entered.clear()
            request = client.stream("POST", CHAT, json={"message": MESSAGE}, headers=headers())
            streams.append(held.enter_context(request))
            assert chat.entered.wait(5)  # this turn holds a slot, waiting for the model
        try:
            started = time.monotonic()
            third = stream(client, token=OTHER_TOKEN)
            elapsed = time.monotonic() - started
        finally:
            gate.set()
        held_frames = [frames_of(response.read().decode()) for response in streams]

    assert elapsed < 0.2  # at once: the cap is never waited for
    assert third.events == ["replace", "done"]
    assert third.done["fallback_reason"] == "busy"
    assert len(chat.requests) == 2  # the third turn never reached the model
    assert [frames[-1].data["degraded"] for frames in held_frames] == [False, False]


def test_a_port_whose_close_raises_after_a_guard_stop_still_ends_with_done(
    world: ChatWorld, caplog
):
    caplog.set_level(logging.DEBUG)
    chat = world.chat = FakeChat(LINK_CHUNKS, close_raises=RuntimeError("Rule 4 says"))

    result = stream(world.client())

    assert result.events[-2:] == ["replace", "done"]
    assert result.done["fallback_reason"] == "invalid_output"
    assert chat.closed == 1
    assert "chat provider error: RuntimeError" in caplog.text
    assert "Rule 4" not in caplog.text and "Rule 4" not in result.response.text


def test_a_port_whose_close_raises_when_the_client_leaves_is_never_an_error(caplog):
    caplog.set_level(logging.DEBUG)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(
        LONG_ANSWER, ["E1"], close_raises=RuntimeError("Rule 4 says")
    )

    # TestClient re-raises any exception of the app when the response is closed.
    with world.client().stream(
        "POST", CHAT, json={"message": MESSAGE}, headers=headers()
    ) as response:
        assert next(response.iter_lines()) == "event: token"

    assert chat.closed == 1
    assert len(chat.threads) == 1
    assert "chat provider error: RuntimeError" in caplog.text and "Rule 4" not in caplog.text
    assert slot_is_free(world)


# --- Text cut inside a character, and a frame that cannot be built (U35 review I1) -------------

EMOJI = "\U0001f3b7"
EMOJI_ANSWER = f"Te recomiendo 'Noche de jazz 1' con un cuarteto de saxo {EMOJI} este mes."
LONE_HALF = "Te recomiendo 'Noche de jazz 1' con un cuarteto de saxo {} este mes."
SNOWMAN = "\u2603"  # a placeholder whose UTF-8 bytes the wire case swaps for a surrogate's


def emoji_cut(content: str) -> list[str]:
    """The content in pieces, its emoji cut into its two UTF-16 halves, one per piece."""
    i = content.index(EMOJI)
    return [*chunks(content[:i]), "\ud83c", "\udfb7", *chunks(content[i + 1 :])]


# name: (content pieces, whether the provider's wire carries a surrogate as UTF-8 bytes, outcome)
SURROGATE_REPLIES: dict[str, tuple[list[str], bool, str | None]] = {
    "pair split across two deltas": (emoji_cut(reply(EMOJI_ANSWER, ["E1"])), False, None),
    "lone half escaped in the envelope": (
        chunks(reply(LONE_HALF.format("\ud83d"), ["E1"])),
        False,
        "invalid_output",
    ),
    "lone half escaped in the model's JSON": (
        chunks(reply(LONE_HALF.format("X"), ["E1"]).replace("X", "\\ud83d")),
        False,
        "invalid_output",
    ),
    "surrogate as UTF-8 bytes on the wire": (
        chunks(reply(LONE_HALF.format(SNOWMAN), ["E1"])),
        True,
        "unavailable",
    ),
}


def use_surrogate_reply(world: ChatWorld, provider: str, name: str) -> None:
    pieces, as_bytes, _ = SURROGATE_REPLIES[name]
    wire = use_provider(world, provider, pieces)
    if as_bytes:  # ED A0 BD: the high half U+D83D as UTF-8 would write it, which is not UTF-8
        wire.body.pieces = [
            read.replace(SNOWMAN.encode(), b"\xed\xa0\xbd") for read in wire.body.pieces
        ]


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("name", list(SURROGATE_REPLIES))
def test_a_surrogate_from_the_provider_never_cuts_the_stream_short(
    world: ChatWorld, provider, name
):
    use_surrogate_reply(world, provider, name)
    reason = SURROGATE_REPLIES[name][2]

    result = stream(world.client())

    assert result.done["fallback_reason"] == reason  # a stream always ends with done
    for text in [*result.tokens, *result.replaces]:
        assert not any("\ud800" <= ch <= "\udfff" for ch in text)
    if reason is None:  # the emoji was rejoined: it streams like any character
        assert result.events[-2:] != ["replace", "done"] and result.text == EMOJI_ANSWER
    else:
        assert result.replaces == [FALLBACK_ANSWER] and result.events[-2] == "replace"


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("name", list(SURROGATE_REPLIES))
def test_both_modes_give_the_same_outcome_for_a_surrogate_from_the_provider(
    world: ChatWorld, provider, name
):
    use_surrogate_reply(world, provider, name)
    streamed = stream(world.client())
    use_surrogate_reply(world, provider, name)
    response = world.client().post(
        CHAT, json={"message": MESSAGE}, headers=headers(accept="application/json")
    )

    assert response.status_code == 200
    whole = response.json()
    assert {key: whole[key] for key in DONE_FIELDS - {"generated_at"}} == {
        key: streamed.done[key] for key in DONE_FIELDS - {"generated_at"}
    }
    shown = streamed.replaces[-1] if streamed.replaces else streamed.text
    assert whole["answer"] == shown


def test_an_error_while_building_a_frame_is_logged_by_type_and_ends_with_the_fallback(
    caplog, monkeypatch
):
    # Never taken for a client that left: the turn is told, and answers with its fallback.
    caplog.set_level(logging.DEBUG)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    real_frame = http_chat_stream.sse_frame

    def failing_on_tokens(event):
        if not isinstance(event, ChatToken):
            return real_frame(event)
        raise RuntimeError(f"cannot encode {event.text}")  # its message quotes the answer

    monkeypatch.setattr(http_chat_stream, "sse_frame", failing_on_tokens)

    result = stream(world.client())

    assert result.events == ["replace", "done"]
    assert result.replaces == [FALLBACK_ANSWER]
    assert result.done["degraded"] is True and result.done["fallback_reason"] == "unavailable"
    assert "chat stream error: RuntimeError" in caplog.text
    assert "Te recomiendo" not in caplog.text
    [line] = chat_lines(caplog)
    assert "outcome=fallback reason=unavailable" in line
    [thread] = chat.threads
    assert chat.close_threads == [thread] and chat.closed == 1
    assert slot_is_free(world)


def test_a_fallback_whose_frames_cannot_be_built_either_ends_the_stream_logged(caplog, monkeypatch):
    # No second attempt: logged by type, the turn closed in its thread and logged, the slot free.
    caplog.set_level(logging.DEBUG)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])

    def failing(event):
        raise ValueError("cannot encode")

    monkeypatch.setattr(http_chat_stream, "sse_frame", failing)

    response = world.client().post(CHAT, json={"message": MESSAGE}, headers=headers())

    assert response.status_code == 200 and response.text == ""
    assert "chat stream error: ValueError" in caplog.text
    [line] = chat_lines(caplog)
    assert "outcome=fallback reason=unavailable" in line
    assert chat.closed == 1 and len(chat.threads) == 1
    assert slot_is_free(world)


# --- Observability and caching -----------------------------------------------------------------


# Scenario: Log line of a turn (stream mode)
@pytest.mark.parametrize("provider", PROVIDERS)
def test_the_log_line_of_a_streamed_turn_has_its_times_and_no_text(provider, caplog):
    caplog.set_level(logging.DEBUG)
    clock = Monotonic()
    world = ChatWorld(monotonic=clock)
    world.catalog.events = jazz_catalog()
    use_provider(world, provider, chunks(reply(GROUNDED, ["E1", "E2"])), clock=clock, step=0.05)
    history = ["Me encanta el saxo tenor"]

    result = stream(world.client(), "busco jazz para el sábado", history=history)

    assert result.done["degraded"] is False
    [line] = chat_lines(caplog)
    assert line.startswith(
        f"chat request_id={REQUEST_ID} mode=stream outcome=grounded reason=- page=5 returned=2 "
        "has_more=true "
    )
    fields = dict(part.split("=", 1) for part in line.split()[1:])
    first, model, total = (float(fields[k]) for k in ("first_text_ms", "model_ms", "total_ms"))
    # 50 ms per upstream read: the first text comes after the 8-word gate, the total at the end.
    assert 0 < first < total and total == model
    for text in ("busco jazz", "sábado", history[0], "saxo", GROUNDED, "Te recomiendo"):
        assert text not in caplog.text


# Scenario: Response is not stored by caches (the stream)
def test_response_is_not_stored_by_caches_in_a_stream(world: ChatWorld):
    world.chat = FakeChat.answering(GROUNDED, ["E1"])
    client = world.client()
    every_id = [event.id for event in world.catalog.events]
    grounded = stream(client).response
    fixed = stream(client, shown_event_ids=every_id).response
    for response in (grounded, fixed):
        assert response.headers["Cache-Control"] == "no-store"


def test_a_stream_frame_is_one_event_line_and_one_data_line(world: ChatWorld):
    # A newline in the answer stays escaped inside the JSON string of its frame.
    answer = "Hay jazz en vivo esta semana.\nTambién hay noches de jazz en el club del centro."
    world.chat = FakeChat.answering(answer, ["E1"])
    result = stream(world.client())
    assert result.text == answer
    for block in result.response.text.removesuffix("\n\n").split("\n\n"):
        assert block.count("\n") == 1, block


@pytest.mark.parametrize(
    "chat, expect_chat",
    [
        (DisabledChat(), "disabled"),
        (FakeChat.answering(GROUNDED, ["E1"]), "model"),
        (FakeChat(CUT_CHUNKS), "model"),  # text shown, then retracted
        (FakeChat(U3_ENGLISH_CHUNKS), "model"),
    ],
    ids=["disabled", "grounded", "retracted", "english"],
)
def test_the_smoke_reads_a_stream_as_the_service_writes_it(world: ChatWorld, chat, expect_chat):
    # The H5 smoke checks the stream through the Gateway with its own reader (task 3.1).
    world.chat = chat
    frames = smoke.sse_frames(stream(world.client()).response.text)
    assert frames is not None and smoke.stream_ok(frames, expect_chat)
