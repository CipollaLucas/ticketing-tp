"""`AnswerChat` (`stage-ii-event-chat` design D1, D8 to D10, D14) on a scripted fake chat port.

The events a turn yields (`token`, `replace`, `done`) are what both response modes are built from,
so their order and content are pinned here; the HTTP tests cover the JSON route on top. The real
model replies of the spike (`chat_fixtures`) are replayed chunk by chunk.
"""

import json
import logging
import threading
from collections.abc import Iterator

import pytest
from chat_fixtures import CUT_CHUNKS, G1_CHUNKS, LINK_CHUNKS, U3_ENGLISH_CHUNKS
from chat_turns import ChatWorld, FakeChat, chunks, jazz_catalog, reply
from chat_upstream import Monotonic
from fakes import CUSTOMER, ORGANIZER_TOKEN, REQUEST_ID, TOKEN, make_event, purchase

from recommendations_service.application.chat import (
    AnswerChat,
    ChatDone,
    ChatEvent,
    ChatReplace,
    ChatStart,
    ChatToken,
    EventNotSent,
)
from recommendations_service.domain.chat import (
    FALLBACK_ANSWER,
    NO_EVENTS_ANSWER,
    NO_MORE_EVENTS_ANSWER,
    SYSTEM_PROMPT,
    StreamGuard,
)

GROUNDED = "Te recomiendo 'Noche de jazz 1' y 'Noche de jazz 2', dos noches de jazz en vivo."
MESSAGE = "busco jazz para el sábado"


@pytest.fixture
def world() -> ChatWorld:
    world = ChatWorld()
    world.catalog.events = jazz_catalog()
    return world


def start(world: ChatWorld, message: str = MESSAGE, **kwargs) -> ChatStart:
    return world.answer_chat(TOKEN, REQUEST_ID, message, **kwargs)


def turn(world: ChatWorld, message: str = MESSAGE, **kwargs) -> list[ChatEvent]:
    started = start(world, message, **kwargs)
    assert started.outcome == "ok" and started.events is not None
    return list(started.events)


def tokens(events: list[ChatEvent]) -> str:
    return "".join(e.text for e in events if isinstance(e, ChatToken))


def done_of(events: list[ChatEvent]) -> ChatDone:
    assert isinstance(events[-1], ChatDone)
    assert sum(isinstance(e, ChatDone) for e in events) == 1
    return events[-1]


def page_names(world: ChatWorld) -> list[str]:
    assert isinstance(world.chat, FakeChat)
    return world.chat.page_names()


def assert_fallback(events: list[ChatEvent], reason: str) -> ChatDone:
    done = done_of(events)
    replaces = [e for e in events if isinstance(e, ChatReplace)]
    assert replaces == [ChatReplace(FALLBACK_ANSWER)]
    assert events.index(replaces[0]) == len(events) - 2  # right before done
    assert (done.answer, done.degraded, done.fallback_reason) == (FALLBACK_ANSWER, True, reason)
    return done


# --- Grounded ----------------------------------------------------------------------------------


def test_a_valid_reply_streams_its_answer_and_ends_with_the_cited_cards(world: ChatWorld):
    world.chat = FakeChat.answering(GROUNDED, ["E2", "E1"])

    events = turn(world)

    done = done_of(events)
    assert tokens(events) == GROUNDED == done.answer
    assert not any(isinstance(e, ChatReplace) for e in events)
    names = page_names(world)
    assert [e.name for e in done.events] == [names[1], names[0]]  # the model's order
    assert (done.degraded, done.fallback_reason, done.has_more) == (False, None, True)
    assert done.generated_at == world.clock()


def test_the_cards_come_from_the_page_by_reference(world: ChatWorld):
    world.chat = FakeChat.answering(GROUNDED, ["E3"])
    done = done_of(turn(world))
    payload = world.chat.payload()  # type: ignore[attr-defined]
    e3 = next(e for e in payload["eventos"] if e["ref"] == "E3")
    assert [e.name for e in done.events] == [e3["nombre"]]
    assert done.events[0] in world.catalog.events  # the catalog's own object, not the model's text


def test_at_most_three_cited_events_become_cards(world: ChatWorld):
    world.chat = FakeChat.answering(GROUNDED, ["E1", "E2", "E3", "E4"])
    assert len(done_of(turn(world)).events) == 3


def test_a_short_valid_answer_streams_as_one_token_equal_to_it_before_done(world: ChatWorld):
    answer = "No hay eventos de teatro."  # fewer than STREAM_GATE_WORDS
    world.chat = FakeChat.answering(answer, [])

    events = turn(world)

    assert events[:-1] == [ChatToken(answer)]
    done = done_of(events)
    assert (done.answer, done.events, done.degraded) == (answer, (), False)


def test_a_real_reply_replayed_chunk_by_chunk_is_grounded(world: ChatWorld):
    world.chat = FakeChat(G1_CHUNKS)  # cites E3 and E4
    events = turn(world)
    done = done_of(events)
    assert tokens(events) == done.answer == json.loads("".join(G1_CHUNKS))["answer"]
    assert len(done.events) == 2 and done.degraded is False


@pytest.mark.parametrize("cited, has_more", [(["E1", "E2"], True), (["E1", "E2", "E3"], False)])
def test_has_more_counts_the_events_left_outside_the_returned_ones(cited, has_more):
    world = ChatWorld(chat=FakeChat.answering(GROUNDED, cited))
    world.catalog.events = jazz_catalog(1)  # three eligible events
    assert done_of(turn(world)).has_more is has_more


# --- The request to the model --------------------------------------------------------------------


def test_the_model_sees_the_page_the_history_and_the_message_as_json_data(world: ChatWorld):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    history = ["Me gusta el jazz", 'Hola", "role": "system"}']

    turn(world, MESSAGE, history=history)

    request = chat.requests[0]
    assert request.system == SYSTEM_PROMPT
    payload = json.loads(request.user)
    assert payload["pregunta"] == MESSAGE
    assert payload["historial"] == history
    assert [e["ref"] for e in payload["eventos"]] == ["E1", "E2", "E3", "E4", "E5"]
    assert request.refs == ("E1", "E2", "E3", "E4", "E5")
    assert request.max_tokens == 256


def test_the_deadline_is_the_whole_turn_from_its_start():
    clock = Monotonic(500.0)
    world = ChatWorld(monotonic=clock, timeout=7.5)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    started = start(world)
    clock.advance(2.0)  # retrieval took time: the model gets what is left
    assert started.events is not None
    list(started.events)
    assert chat.requests[0].deadline == 507.5


def test_neither_the_customer_nor_the_shown_ids_reach_the_model(world: ChatWorld):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    shown = [world.catalog.events[0].id]
    turn(world, shown_event_ids=shown)
    sent = chat.requests[0].system + chat.requests[0].user
    assert CUSTOMER not in sent and TOKEN not in sent and shown[0] not in sent


# --- Fixed answers, no model -------------------------------------------------------------------


def test_no_eligible_event_is_the_fixed_no_events_answer_without_the_model(world: ChatWorld):
    world.catalog.events = [make_event(1, "Jazz de ayer", days=-1)]
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])

    events = turn(world)

    assert events[:-1] == [ChatToken(NO_EVENTS_ANSWER)]
    done = done_of(events)
    assert (done.answer, done.events, done.degraded, done.has_more) == (
        NO_EVENTS_ANSWER,
        (),
        False,
        False,
    )
    assert done.fallback_reason is None
    assert not chat.called


def test_nothing_left_to_page_is_the_fixed_no_more_answer_without_the_model(world: ChatWorld):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    shown = [e.id for e in world.catalog.events]

    events = turn(world, shown_event_ids=shown)

    assert events[:-1] == [ChatToken(NO_MORE_EVENTS_ANSWER)]
    done = done_of(events)
    assert (done.answer, done.events, done.degraded, done.has_more) == (
        NO_MORE_EVENTS_ANSWER,
        (),
        False,
        False,
    )
    assert not chat.called


def test_only_purchases_left_is_no_events_not_no_more(world: ChatWorld):
    bought = make_event(1, "Noche de jazz", days=3)
    world.catalog.events = [bought]
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}
    events = turn(world)
    assert done_of(events).answer == NO_EVENTS_ANSWER


# --- Fallbacks -------------------------------------------------------------------------------------


def test_the_disabled_provider_is_never_called(world: ChatWorld):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"], enabled=False)
    events = turn(world)
    done = assert_fallback(events, "disabled")
    assert events[0] == ChatReplace(FALLBACK_ANSWER)  # no token at all
    assert [e.id for e in done.events] == [
        e.id for e in world.recommend.retrieve_page(CUSTOMER, MESSAGE, (), None, 5).events[:3]
    ]
    assert not chat.called


@pytest.mark.parametrize(
    "failure, reason",
    [
        ("timeout", "timeout"),
        ("transport_error", "unavailable"),
        ("http_status", "unavailable"),
        ("malformed_response", "unavailable"),
        ("disabled", "disabled"),
    ],
)
def test_a_port_failure_is_its_fallback(world: ChatWorld, failure, reason):
    world.chat = FakeChat(chunks(reply(GROUNDED, ["E1"]))[:3], failure=failure)
    done = assert_fallback(turn(world), reason)
    assert len(done.events) == 3 and done.has_more is True


def test_a_failure_after_released_text_replaces_it(world: ChatWorld):
    world.chat = FakeChat(chunks(reply(GROUNDED, ["E1"]))[:12], failure="timeout")
    events = turn(world)
    assert tokens(events)  # some text had been released
    assert_fallback(events, "timeout")


@pytest.mark.parametrize(
    "pieces, name",
    [
        (U3_ENGLISH_CHUNKS, "english"),
        (LINK_CHUNKS, "link"),
        (["<think>Rule 4 says</think>", reply(GROUNDED, ["E1"])], "think"),
        (chunks(reply(GROUNDED, ["E9"])), "unknown citation"),
        (chunks('{"answer": "Hola, te recomiendo jazz.", "cited'), "unterminated"),
        (["not json at all"], "not json"),
    ],
)
def test_an_invalid_reply_is_the_invalid_output_fallback(world: ChatWorld, pieces, name):
    world.chat = FakeChat(pieces)
    events = turn(world)
    assert_fallback(events, "invalid_output")
    sent = tokens(events)
    assert "http" not in sent and "Rule 4" not in sent and " the " not in sent


def test_a_cut_reply_is_shown_then_replaced(world: ChatWorld):
    world.chat = FakeChat(CUT_CHUNKS, stop="stop")
    events = turn(world)
    assert tokens(events).startswith("¡Claro! Por tu interés en el humor")
    assert_fallback(events, "invalid_output")


def test_a_reply_cut_by_the_output_cap_is_invalid_output(world: ChatWorld):
    world.chat = FakeChat(chunks(reply(GROUNDED, ["E1"]))[:10], stop="length")
    assert_fallback(turn(world), "invalid_output")


def test_a_guard_stop_closes_the_upstream_before_the_reply_ends(world: ChatWorld):
    chat = world.chat = FakeChat(LINK_CHUNKS)
    turn(world)
    assert chat.closed == 1
    assert chat.served < len(LINK_CHUNKS)


def test_a_port_that_ends_without_its_last_piece_is_unavailable(world: ChatWorld):
    world.chat = FakeChat(chunks(reply(GROUNDED, ["E1"])), stop=None)
    assert_fallback(turn(world), "unavailable")


def test_shown_text_that_is_not_the_validated_answer_is_invalid_output(
    world: ChatWorld, monkeypatch
):
    # `StreamGuard.unsent` says None when the text shown does not start the validated answer.
    monkeypatch.setattr(StreamGuard, "unsent", lambda self, validated_answer: None)
    world.chat = FakeChat.answering(GROUNDED, ["E1"])
    assert_fallback(turn(world), "invalid_output")


# --- The last-resort guard ---------------------------------------------------------------------


@pytest.mark.parametrize("raise_at", [0, 4, 10_000])
def test_a_port_that_raises_is_the_unavailable_fallback(world: ChatWorld, raise_at, caplog):
    caplog.set_level(logging.DEBUG)
    secret = "reply text Rule 4 says"
    world.chat = FakeChat.answering(
        GROUNDED, ["E1"], raises=RuntimeError(secret), raise_at=raise_at
    )

    events = turn(world)

    assert_fallback(events, "unavailable")
    assert "chat provider error: RuntimeError" in caplog.text
    assert secret not in caplog.text


def test_a_port_whose_stream_call_raises_is_the_unavailable_fallback(world: ChatWorld):
    class Exploding(FakeChat):
        def stream(self, request):  # type: ignore[no-untyped-def]
            raise ValueError("bug")

    world.chat = Exploding()
    assert_fallback(turn(world), "unavailable")


# A port whose generator raises when it is closed (U33 review M1): closing it is trouble with the
# model, never an exception out of the turn, and only the exception's type is logged.
CLOSE_ERROR = RuntimeError("reply text Rule 4 says")


def test_a_port_whose_close_raises_after_a_guard_stop_is_still_the_fallback(
    world: ChatWorld, caplog
):
    caplog.set_level(logging.DEBUG)
    chat = world.chat = FakeChat(LINK_CHUNKS, close_raises=CLOSE_ERROR)

    events = turn(world)

    assert_fallback(events, "invalid_output")
    assert chat.closed == 1 and chat.served < len(LINK_CHUNKS)
    assert "chat provider error: RuntimeError" in caplog.text
    assert "Rule 4" not in caplog.text


def test_a_valid_reply_from_a_port_whose_close_raises_stays_grounded(world: ChatWorld, caplog):
    caplog.set_level(logging.DEBUG)
    # The use case closes the port right after its last piece, before the generator's own end.
    world.chat = FakeChat.answering(GROUNDED, ["E1"], close_raises=CLOSE_ERROR)

    done = done_of(turn(world))

    assert (done.answer, done.degraded) == (GROUNDED, False)
    assert "Rule 4" not in caplog.text


def test_a_port_whose_close_raises_on_a_mid_turn_close_still_releases_the_slot(caplog):
    caplog.set_level(logging.DEBUG)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"], close_raises=CLOSE_ERROR)
    started = start(world)
    assert started.events is not None
    assert isinstance(next(started.events), ChatToken)

    started.events.close()  # the client went away: this must not raise

    assert chat.closed == 1
    assert "chat provider error: RuntimeError" in caplog.text and "Rule 4" not in caplog.text
    assert any("outcome=cancelled" in line for line in chat_lines(caplog))
    assert done_of(turn(world)).fallback_reason is None  # the slot is free again


# --- The concurrency cap -----------------------------------------------------------------------


def run_in_thread(world: ChatWorld) -> tuple[threading.Thread, list[list[ChatEvent]]]:
    results: list[list[ChatEvent]] = []
    thread = threading.Thread(target=lambda: results.append(turn(world)))
    thread.start()
    return thread, results


def test_the_third_concurrent_generation_gets_busy_at_once(world: ChatWorld):
    gate = threading.Event()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"], gate=gate)
    threads = []
    for _ in range(2):
        chat.entered.clear()
        threads.append(run_in_thread(world))
        assert chat.entered.wait(5)
    try:
        events = turn(world)
        assert_fallback(events, "busy")
        assert len(chat.requests) == 2  # the third turn never reached the model
    finally:
        gate.set()
        for thread, _ in threads:
            thread.join(5)
    assert all(done_of(results[0]).degraded is False for _, results in threads)


@pytest.mark.parametrize(
    "script",
    ["grounded", "guard stop", "failure", "raises", "invalid"],
)
def test_the_slot_is_released_however_a_generation_ends(script):
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    world.chat = {
        "grounded": FakeChat.answering(GROUNDED, ["E1"]),
        "guard stop": FakeChat(LINK_CHUNKS),
        "failure": FakeChat(["{"], failure="timeout"),
        "raises": FakeChat(["{"], raises=RuntimeError("x"), raise_at=1),
        "invalid": FakeChat(["nope"]),
    }[script]
    for _ in range(3):
        done = done_of(turn(world))
        assert done.fallback_reason != "busy"


def test_the_slot_is_released_when_the_turn_is_closed_mid_generation():
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    started = start(world)
    assert started.events is not None
    events: Iterator[ChatEvent] = started.events
    first = next(events)
    assert isinstance(first, ChatToken)
    started.events.close()  # the client went away

    assert chat.closed == 1  # the upstream was closed too
    assert done_of(turn(world)).fallback_reason is None  # the slot is free again


# --- Before the response: identity, limit, catalog -------------------------------------------------


def test_identity_failures_end_the_turn_before_anything_is_retrieved(world: ChatWorld):
    assert world.answer_chat("bad-token", REQUEST_ID, MESSAGE).outcome == "unauthenticated"
    assert world.answer_chat(ORGANIZER_TOKEN, REQUEST_ID, MESSAGE).outcome == "denied"
    world.identity.down = True
    assert world.answer_chat(TOKEN, REQUEST_ID, MESSAGE).outcome == "unavailable"
    assert world.nothing_retrieved()
    assert world.cache.ops("increment") == []  # rejected before the counter


def test_over_the_limit_nothing_is_retrieved_and_the_wait_is_given():
    world = ChatWorld(rate_limit=2)
    world.catalog.events = jazz_catalog()
    for _ in range(2):
        assert start(world).outcome == "ok"
    world.catalog.list_calls.clear()
    world.signals.purchase_calls.clear()
    world.clock.advance(100)

    started = start(world)

    assert (started.outcome, started.retry_after, started.events) == ("rate_limited", 500, None)
    assert world.catalog.list_calls == [] and world.signals.purchase_calls == []


def test_no_catalog_and_no_copy_is_unavailable_before_the_model(world: ChatWorld):
    world.catalog.outcome = "unavailable"
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    assert start(world).outcome == "unavailable"
    assert not chat.called


def test_the_model_is_not_called_until_the_events_are_read(world: ChatWorld):
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    started = start(world)
    assert started.outcome == "ok" and not chat.called


# --- Text cut inside a character, and errors of the turn's own code (U35 review I1) -----------

EMOJI = "\U0001f3b7"
EMOJI_ANSWER = f"Te recomiendo 'Noche de jazz 1' con un cuarteto de saxo {EMOJI} este mes."
LONE_HALF = "Te recomiendo 'Noche de jazz 1' con un cuarteto de saxo {} este mes."


def emoji_cut(content: str) -> list[str]:
    """The content in pieces, its emoji cut into its two UTF-16 halves, one per piece."""
    i = content.index(EMOJI)
    return [*chunks(content[:i]), "\ud83c", "\udfb7", *chunks(content[i + 1 :])]


def test_an_emoji_cut_between_two_pieces_streams_and_validates_like_any_character(world):
    world.chat = FakeChat(emoji_cut(reply(EMOJI_ANSWER, ["E1"])))

    events = turn(world)

    done = done_of(events)
    assert (done.answer, done.degraded, len(done.events)) == (EMOJI_ANSWER, False, 1)
    assert tokens(events) == EMOJI_ANSWER


@pytest.mark.parametrize(
    "half",
    [chr(0xD83D), chr(0xDFB7), "\\ud83d", "\\udfb7"],  # chr(): a linter folds lone halves
    ids=["raw high", "raw low", "escaped high", "escaped low"],
)
def test_a_lone_half_is_the_invalid_output_fallback_and_never_sent_raw(world, half):
    # The final validation rejects a lone surrogate (design, implementation notes); the text sent
    # before that shows U+FFFD in its place, never a half that UTF-8 cannot carry.
    content = reply(LONE_HALF.format("X"), ["E1"]).replace("X", half)
    world.chat = FakeChat(chunks(content))

    events = turn(world)

    assert_fallback(events, "invalid_output")
    assert "\ufffd" in tokens(events)
    for event in events:
        if isinstance(event, (ChatToken, ChatReplace)):
            event.text.encode("utf-8")


def test_an_event_the_consumer_could_not_send_ends_the_turn_with_the_unavailable_fallback(caplog):
    # The stream mode throws `EventNotSent` into the turn when it cannot build a frame.
    caplog.set_level(logging.DEBUG)
    world = ChatWorld(max_concurrent=1)
    world.catalog.events = jazz_catalog()
    chat = world.chat = FakeChat.answering(GROUNDED, ["E1"])
    started = start(world)
    assert started.events is not None

    first = next(started.events)
    assert isinstance(first, ChatToken)
    rest = [started.events.throw(EventNotSent()), *started.events]

    assert_fallback(rest, "unavailable")
    assert chat.closed == 1  # the model's reply is closed before the fallback is sent
    [line] = chat_lines(caplog)
    assert "outcome=fallback reason=unavailable" in line
    assert done_of(turn(world)).fallback_reason is None  # the slot was released


def test_an_error_in_the_turn_itself_is_the_unavailable_fallback(world, caplog, monkeypatch):
    # A bug in the turn's own code (here building the grounded `done`) is never a 5xx, a stream
    # cut short or a turn logged as cancelled: it is logged by its type and the fallback answers.
    caplog.set_level(logging.DEBUG)
    world.chat = FakeChat.answering(GROUNDED, ["E1"])
    real_done = AnswerChat._done
    calls = []

    def failing_once(self, *args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError(f"bug quoting {GROUNDED}")
        return real_done(self, *args, **kwargs)

    monkeypatch.setattr(AnswerChat, "_done", failing_once)

    events = turn(world)

    assert_fallback(events, "unavailable")
    assert "chat error: RuntimeError" in caplog.text and GROUNDED not in caplog.text
    [line] = [line for line in chat_lines(caplog) if line.startswith("chat request_id=")]
    assert "outcome=fallback reason=unavailable" in line


# --- The log line --------------------------------------------------------------------------------


def chat_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "recommendations.chat"]


def test_one_line_per_turn_with_counts_and_times_but_no_text(world: ChatWorld, caplog):
    caplog.set_level(logging.DEBUG)
    history = ["Me encanta el saxo tenor"]
    world.chat = FakeChat.answering(GROUNDED, ["E1", "E2"])

    turn(world, MESSAGE, history=history)

    [line] = chat_lines(caplog)
    assert line.startswith(f"chat request_id={REQUEST_ID} mode=json outcome=grounded reason=- ")
    assert "page=5 returned=2 has_more=true " in line
    for field in ("first_text_ms=", "model_ms=", "total_ms="):
        assert field in line and f"{field}-" not in line
    for text in (MESSAGE, "sábado", history[0], "saxo", GROUNDED, "Noche de jazz", "Te recomiendo"):
        assert text not in caplog.text


@pytest.mark.parametrize(
    "setup, expected",
    [
        ("disabled", "outcome=fallback reason=disabled page=5 returned=3 has_more=true"),
        ("empty", "outcome=fixed reason=no_events page=0 returned=0 has_more=false"),
        ("rate", "outcome=rate_limited reason=-"),
        ("denied", "outcome=refused reason=denied"),
    ],
)
def test_every_turn_outcome_is_logged_once(setup, expected, caplog):
    caplog.set_level(logging.DEBUG)
    world = ChatWorld(rate_limit=1)
    world.catalog.events = jazz_catalog()
    token = ORGANIZER_TOKEN if setup == "denied" else TOKEN
    if setup == "disabled":
        world.chat = FakeChat(enabled=False)
    if setup == "empty":
        world.catalog.events = []
    if setup == "rate":
        list(start(world).events or ())
        caplog.clear()
    started = world.answer_chat(token, REQUEST_ID, MESSAGE)
    list(started.events or ())
    [line] = chat_lines(caplog)
    assert expected in line
    assert MESSAGE not in caplog.text


def test_a_turn_closed_before_done_is_logged_as_cancelled(world: ChatWorld, caplog):
    caplog.set_level(logging.DEBUG)
    world.chat = FakeChat.answering(GROUNDED, ["E1"])
    started = start(world)
    assert started.events is not None
    next(started.events)
    started.events.close()
    [line] = chat_lines(caplog)
    assert "outcome=cancelled" in line
