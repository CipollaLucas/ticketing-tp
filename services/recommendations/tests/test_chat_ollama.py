"""`OllamaChat` (native `POST /api/chat`, streamed) and `DisabledChat`, through httpx.MockTransport.

The upstream bodies are NDJSON lines shaped like Ollama 0.32's: one `message.content` piece per
line and a final `done` line. The content pieces of the main case are a real `gemma4:e4b` reply.
"""

import json
import logging

import httpx
import pytest
from chat_fixtures import G1_CHUNKS
from chat_upstream import (
    MESSAGE,
    TIMEOUT,
    Body,
    Monotonic,
    Upstream,
    chat_request,
    raising,
    split_bytes,
    streaming,
    texts,
)
from fakes import CUSTOMER, TOKEN

from recommendations_service.adapters.chat_ollama import DisabledChat, OllamaChat
from recommendations_service.domain.chat import SYSTEM_PROMPT, ChatPiece, ChatPort, output_schema

MODEL = "gemma4:e4b"
BASE_URL = "http://ollama.test:11434"
REASONING = "Rule 4 says the user wants jazz; E1: 'Guitarras y jazz manouche'"


def line(content: str, *, thinking: str | None = None, done: bool = False,
         done_reason: str = "stop") -> bytes:
    message: dict[str, str] = {"role": "assistant", "content": content}
    if thinking is not None:
        message["thinking"] = thinking
    chunk: dict[str, object] = {"model": MODEL, "message": message, "done": done}
    if done:
        chunk["done_reason"] = done_reason
        chunk["eval_count"] = 84
    return json.dumps(chunk, ensure_ascii=False).encode("utf-8") + b"\n"


def reply_lines(chunks: list[str], *, done_reason: str = "stop") -> list[bytes]:
    return [line(chunk) for chunk in chunks] + [line("", done=True, done_reason=done_reason)]


def adapter(upstream: Upstream, clock: Monotonic, **kwargs) -> OllamaChat:
    return OllamaChat(BASE_URL, MODEL, transport=upstream.transport, clock=clock, **kwargs)


def run(upstream: Upstream, clock: Monotonic, **kwargs) -> list[ChatPiece]:
    return list(adapter(upstream, clock).stream(chat_request(clock, **kwargs)))


@pytest.fixture
def all_logs(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG)
    return caplog


# --------------------------------------------------------------------------- the request


def test_both_adapters_satisfy_the_port():
    assert isinstance(OllamaChat(BASE_URL, MODEL), ChatPort)
    assert isinstance(DisabledChat(), ChatPort)
    assert OllamaChat(BASE_URL, MODEL).enabled is True
    assert DisabledChat().enabled is False


def test_disabled_chat_yields_one_disabled_failure_and_calls_nothing():
    clock = Monotonic()
    assert list(DisabledChat().stream(chat_request(clock))) == [ChatPiece(failure="disabled")]


def test_the_request_holds_only_the_model_the_two_messages_the_schema_and_the_options():
    clock = Monotonic()
    upstream = Upstream(streaming(Body(reply_lines(G1_CHUNKS))))
    request = chat_request(clock, max_tokens=200)
    list(adapter(upstream, clock).stream(request))

    (sent,) = upstream.requests
    assert sent.method == "POST"
    assert str(sent.url) == "http://ollama.test:11434/api/chat"
    body = json.loads(sent.content)
    assert set(body) == {"model", "stream", "think", "keep_alive", "format", "options", "messages"}
    assert body["model"] == MODEL
    assert body["stream"] is True
    assert body["think"] is False
    assert body["keep_alive"] == "30m"
    assert body["format"] == output_schema(("E1", "E2", "E3", "E4", "E5"))
    assert body["options"] == {"temperature": 0, "num_ctx": 4096, "num_predict": 200}
    assert body["messages"] == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": request.user},
    ]


def test_keep_alive_and_num_ctx_come_from_the_settings_and_a_trailing_slash_is_tolerated():
    clock = Monotonic()
    upstream = Upstream(streaming(Body(reply_lines(G1_CHUNKS))))
    chat = OllamaChat(BASE_URL + "/", MODEL, keep_alive="60m", num_ctx=2048,
                      transport=upstream.transport, clock=clock)
    list(chat.stream(chat_request(clock)))

    body = json.loads(upstream.requests[0].content)
    assert str(upstream.requests[0].url) == "http://ollama.test:11434/api/chat"
    assert body["keep_alive"] == "60m"
    assert body["options"]["num_ctx"] == 2048


def test_the_request_holds_no_customer_identity_token_or_credentials():
    clock = Monotonic()
    upstream = Upstream(streaming(Body(reply_lines(G1_CHUNKS))))
    run(upstream, clock)

    (sent,) = upstream.requests
    raw = sent.content.decode("utf-8")
    assert CUSTOMER not in raw and TOKEN not in raw
    assert "authorization" not in sent.headers
    assert MESSAGE in json.loads(json.loads(raw)["messages"][1]["content"])["pregunta"]


def test_httpx_gets_a_2_s_connect_timeout_and_the_time_left_for_the_rest():
    clock = Monotonic()
    upstream = Upstream(streaming(Body(reply_lines(G1_CHUNKS))))
    request = chat_request(clock)
    clock.advance(3.0)  # 7 s left when the call starts
    list(adapter(upstream, clock).stream(request))

    timeout = upstream.requests[0].extensions["timeout"]
    assert timeout["connect"] == 2.0
    assert timeout["read"] == pytest.approx(TIMEOUT - 3.0)


# --------------------------------------------------------------------------- the reply


def test_content_pieces_are_copied_in_order_and_end_with_a_stop_piece():
    clock = Monotonic()
    pieces = run(Upstream(streaming(Body(reply_lines(G1_CHUNKS)))), clock)

    assert texts(pieces) == "".join(G1_CHUNKS)
    assert [piece.text for piece in pieces[:-1]] == [chunk for chunk in G1_CHUNKS if chunk]
    assert pieces[-1] == ChatPiece(stop="stop")
    assert all(piece.failure is None for piece in pieces)


def test_a_reply_stopped_by_the_output_cap_ends_with_a_length_piece():
    clock = Monotonic()
    pieces = run(Upstream(streaming(Body(reply_lines(G1_CHUNKS[:20], done_reason="length")))),
                 clock)
    assert pieces[-1] == ChatPiece(stop="length")


def test_lines_and_characters_split_across_reads_are_reassembled():
    clock = Monotonic()
    data = b"".join(reply_lines(G1_CHUNKS))
    pieces = run(Upstream(streaming(Body(split_bytes(data, 7)))), clock)  # cuts "í", "é", "¡"

    assert texts(pieces) == "".join(G1_CHUNKS)
    assert pieces[-1].stop == "stop"


# A provider that counts UTF-16 code units can cut an emoji between two pieces; a broken one can
# send a lone half. Either travels as an escape of the line's JSON (U35 review I1).
SURROGATE_CONTENTS = ['{"answer": "jazz ', "\ud83c", "\udfb7", ' y \ud83d."}']


def test_a_surrogate_escaped_in_a_line_reaches_the_turn_as_text_and_never_raises():
    # The turn rejoins the pair and rejects the lone half; the adapter only passes them on.
    clock = Monotonic()
    data = [
        json.dumps(
            {"model": MODEL, "message": {"role": "assistant", "content": c}, "done": False}
        ).encode()
        + b"\n"
        for c in SURROGATE_CONTENTS
    ]
    pieces = run(Upstream(streaming(Body([*data, line("", done=True)]))), clock)

    assert [piece.text for piece in pieces[:-1]] == SURROGATE_CONTENTS
    assert pieces[-1] == ChatPiece(stop="stop")


def test_a_surrogate_written_as_utf8_bytes_is_a_malformed_response(all_logs):
    # UTF-8 cannot encode a surrogate: the bytes ED A0 BD are not text.
    clock = Monotonic()
    bad = line("\u2603").replace("\u2603".encode(), b"\xed\xa0\xbd")
    body = Body([line("Hola"), bad, line(" che."), line("", done=True)])
    pieces = run(Upstream(streaming(body)), clock)

    assert pieces == [ChatPiece("Hola"), ChatPiece(failure="malformed_response")]


def test_thinking_is_never_yielded_nor_logged(all_logs):
    clock = Monotonic()
    body = [line("", thinking=REASONING[:20]), line("", thinking=REASONING[20:])]
    body += [line(chunk, thinking="Rule 4 says") for chunk in G1_CHUNKS]
    body.append(line("", thinking="Rule 4 says", done=True))
    pieces = run(Upstream(streaming(Body(body))), clock)

    assert texts(pieces) == "".join(G1_CHUNKS)
    assert pieces[-1].stop == "stop"
    for fragment in ("Rule 4", "Guitarras", "manouche"):
        assert all(fragment not in piece.text for piece in pieces)
        assert fragment not in all_logs.text


def test_blank_lines_are_skipped():
    clock = Monotonic()
    body = [b"\n", line("Hola"), b"\r\n", line("", done=True)]
    assert run(Upstream(streaming(Body(body))), clock) == [ChatPiece("Hola"), ChatPiece(stop="stop")]


# --------------------------------------------------------------------------- failures


def test_a_timeout_before_the_stream_is_a_timeout_piece(all_logs):
    clock = Monotonic()
    upstream = Upstream(raising(httpx.ConnectTimeout("connect timed out")))
    assert run(upstream, clock) == [ChatPiece(failure="timeout")]
    assert len(upstream.requests) == 1
    assert "timeout" in all_logs.text


def test_a_read_timeout_before_the_first_chunk_is_a_timeout_piece():
    clock = Monotonic()
    body = Body(reply_lines(G1_CHUNKS), fail_at=0, error=httpx.ReadTimeout("read timed out"))
    assert run(Upstream(streaming(body)), clock) == [ChatPiece(failure="timeout")]


def test_a_timeout_during_the_stream_ends_with_a_timeout_piece():
    clock = Monotonic()
    body = Body(reply_lines(G1_CHUNKS), fail_at=10, error=httpx.ReadTimeout("read timed out"))
    pieces = run(Upstream(streaming(body)), clock)

    assert texts(pieces) == "".join(G1_CHUNKS[:10])
    assert pieces[-1] == ChatPiece(failure="timeout")
    assert body.closed is True


def test_a_refused_connection_is_a_transport_error_piece():
    clock = Monotonic()
    upstream = Upstream(raising(httpx.ConnectError("[Errno 111] Connection refused")))
    assert run(upstream, clock) == [ChatPiece(failure="transport_error")]


def test_a_connection_reset_during_the_stream_is_a_transport_error_piece():
    clock = Monotonic()
    body = Body(reply_lines(G1_CHUNKS), fail_at=5, error=httpx.RemoteProtocolError("peer closed"))
    pieces = run(Upstream(streaming(body)), clock)
    assert pieces[-1] == ChatPiece(failure="transport_error")


@pytest.mark.parametrize("status", [400, 404, 429, 500, 503])
def test_a_non_200_status_is_an_http_status_piece_and_its_body_is_never_logged(status, all_logs):
    clock = Monotonic()
    body = Body([b'{"error": "model gemma4:e4b not found; Rule 4 says hi"}'])
    upstream = Upstream(streaming(body, status=status))
    assert run(upstream, clock) == [ChatPiece(failure="http_status")]
    assert len(upstream.requests) == 1
    assert str(status) in all_logs.text
    assert "Rule 4" not in all_logs.text and "not found" not in all_logs.text
    assert body.closed is True


@pytest.mark.parametrize(
    "bad",
    [
        b"this is not json\n",
        b'{"error": "unexpected EOF"}\n',
        b'["a list"]\n',
        b'{"message": "not an object", "done": false}\n',
        b'{"message": {"role": "assistant", "content": 5}, "done": false}\n',
        b'{"message": {"content": "\\ud83d"\n',  # cut JSON; whole surrogate lines: below
    ],
)
def test_a_malformed_chunk_is_a_malformed_response_piece(bad, all_logs):
    clock = Monotonic()
    body = Body([line('{"answer": "Ho'), bad, line('la."}'), line("", done=True)])
    pieces = run(Upstream(streaming(body)), clock)

    assert pieces == [ChatPiece('{"answer": "Ho'), ChatPiece(failure="malformed_response")]
    assert "unexpected EOF" not in all_logs.text and "not json" not in all_logs.text


def test_invalid_utf8_from_the_upstream_is_a_malformed_response_piece():
    clock = Monotonic()
    body = Body([line("Hola"), b'{"message": {"content": "\xff\xfe"}}\n', line("", done=True)])
    assert run(Upstream(streaming(body)), clock)[-1] == ChatPiece(failure="malformed_response")


def test_a_body_that_ends_before_done_is_a_malformed_response_piece():
    clock = Monotonic()
    pieces = run(Upstream(streaming(Body([line(chunk) for chunk in G1_CHUNKS[:8]]))), clock)
    assert texts(pieces) == "".join(G1_CHUNKS[:8])
    assert pieces[-1] == ChatPiece(failure="malformed_response")


def test_an_endless_line_is_a_malformed_response_piece():
    clock = Monotonic()
    body = Body([b'{"message": {"content": "' + b"a" * 70_000, b'"}}\n'])
    assert run(Upstream(streaming(body)), clock) == [ChatPiece(failure="malformed_response")]


def test_a_slow_drip_upstream_stops_at_the_deadline():
    clock = Monotonic()
    data = reply_lines(G1_CHUNKS)
    body = Body(data, clock=clock, step=0.75)  # each read arrives well within the read timeout
    pieces = run(Upstream(streaming(body)), clock)

    assert pieces[-1] == ChatPiece(failure="timeout")
    assert body.served == int(TIMEOUT / 0.75) + 1  # the read that passed the deadline is dropped
    assert body.served < len(data)
    assert texts(pieces) == "".join(G1_CHUNKS[: body.served - 1])
    assert body.closed is True


def test_a_deadline_already_passed_calls_nothing():
    clock = Monotonic()
    upstream = Upstream(streaming(Body(reply_lines(G1_CHUNKS))))
    request = chat_request(clock)
    clock.advance(TIMEOUT)
    assert list(adapter(upstream, clock).stream(request)) == [ChatPiece(failure="timeout")]
    assert upstream.requests == []


def test_closing_the_iterator_closes_the_upstream_stream():
    clock = Monotonic()
    body = Body(reply_lines(G1_CHUNKS))
    stream = adapter(Upstream(streaming(body)), clock).stream(chat_request(clock))

    assert next(stream) == ChatPiece(G1_CHUNKS[0])
    stream.close()
    assert body.closed is True
    assert body.served < len(body.pieces)


def test_text_that_cannot_be_encoded_is_a_transport_error_and_never_raises():
    clock = Monotonic()
    upstream = Upstream(streaming(Body(reply_lines(G1_CHUNKS))))
    pieces = run(upstream, clock, message="jazz \ud800")  # a lone surrogate cannot be UTF-8
    assert pieces == [ChatPiece(failure="transport_error")]
