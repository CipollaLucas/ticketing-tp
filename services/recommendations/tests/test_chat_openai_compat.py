"""`OpenAiCompatChat` (`POST {base}/chat/completions`, streamed as server-sent events), through a
fake provider on httpx.MockTransport. CI never contacts a model or a paid provider.

The fake streams `data: <chunk>` events shaped like Ollama's `/v1` and OpenAI's, then
`data: [DONE]`. The content pieces of the main cases are real `gemma4:e4b` replies.
"""

import json
import logging
import secrets

import httpx
import pytest
from chat_fixtures import G1_CHUNKS, G3_CHUNKS
from chat_upstream import (
    MESSAGE,
    TIMEOUT,
    Body,
    Monotonic,
    Upstream,
    chat_request,
    events,
    raising,
    split_bytes,
    streaming,
    texts,
)
from fakes import CUSTOMER, TOKEN
from pydantic import SecretStr

from recommendations_service.adapters.chat_openai_compat import OpenAiCompatChat
from recommendations_service.composition import build_chat_port
from recommendations_service.domain.chat import (
    SYSTEM_PROMPT,
    AnswerExtractor,
    ChatPiece,
    ChatPort,
    fallback_reason,
    output_schema,
)
from recommendations_service.settings import Settings

MODEL = "gemma4:e4b"
BASE_URL = "http://h5-ollama:11434/v1"
REASONING = "Rule 4 says the user wants jazz; E1: 'Guitarras y jazz manouche'"


def chunk(
    content: str | None = None,
    *,
    role: str | None = None,
    finish: str | None = None,
    reasoning: str | None = None,
    reasoning_content: str | None = None,
) -> dict:
    delta: dict[str, str] = {}
    if role is not None:
        delta["role"] = role
    if content is not None:
        delta["content"] = content
    if reasoning is not None:
        delta["reasoning"] = reasoning
    if reasoning_content is not None:
        delta["reasoning_content"] = reasoning_content
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "model": MODEL,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def sse(*items: dict | str, newline: str = "\n") -> bytes:
    """One `data:` event per item, each ended by a blank line."""
    out = []
    for item in items:
        data = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        out.append(f"data: {data}{newline}{newline}")
    return "".join(out).encode("utf-8")


def reply_events(chunks: list[str], *, finish: str = "stop") -> list[dict | str]:
    return [
        chunk("", role="assistant"),
        *(chunk(piece) for piece in chunks),
        chunk(finish=finish),
        "[DONE]",
    ]


def adapter(upstream: Upstream, clock: Monotonic, **kwargs) -> OpenAiCompatChat:
    return OpenAiCompatChat(BASE_URL, MODEL, transport=upstream.transport, clock=clock, **kwargs)


def run(upstream: Upstream, clock: Monotonic, *, request_kwargs: dict | None = None,
        **kwargs) -> list[ChatPiece]:
    return list(adapter(upstream, clock, **kwargs).stream(chat_request(clock,
                                                                       **(request_kwargs or {}))))


def served(data: bytes, **body_kwargs) -> Upstream:
    return Upstream(streaming(Body([data], **body_kwargs)))


@pytest.fixture
def all_logs(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG)
    return caplog


@pytest.fixture
def secret_key() -> str:
    return "sk-test-" + secrets.token_hex(16)  # generated here, never written anywhere


def answer_of(pieces: list[ChatPiece]) -> str:
    extractor = AnswerExtractor()
    out = "".join(extractor.feed(piece.text) for piece in pieces)
    assert extractor.done and extractor.error is None
    return out


# --------------------------------------------------------------------------- the request


def test_the_adapter_satisfies_the_port_and_posts_to_chat_completions():
    chat = OpenAiCompatChat(BASE_URL + "/", MODEL)
    assert isinstance(chat, ChatPort)
    assert chat.enabled is True
    assert chat.url == "http://h5-ollama:11434/v1/chat/completions"


def test_the_body_streams_with_reasoning_off_the_cap_and_the_pages_schema():
    clock = Monotonic()
    upstream = served(sse(*reply_events(G1_CHUNKS)))
    request = chat_request(clock, max_tokens=200)
    list(adapter(upstream, clock).stream(request))

    (sent,) = upstream.requests
    assert sent.method == "POST"
    assert str(sent.url) == "http://h5-ollama:11434/v1/chat/completions"
    body = json.loads(sent.content)
    assert set(body) == {
        "model", "stream", "reasoning_effort", "temperature", "max_tokens", "response_format",
        "messages",
    }
    assert body["model"] == MODEL
    assert body["stream"] is True
    assert body["reasoning_effort"] == "none"
    assert body["temperature"] == 0
    assert body["max_tokens"] == 200
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "chat_answer",
            "strict": True,
            "schema": output_schema(("E1", "E2", "E3", "E4", "E5")),
        },
    }
    enum = body["response_format"]["json_schema"]["schema"]["properties"]["cited_event_ids"]
    assert enum["items"]["enum"] == ["E1", "E2", "E3", "E4", "E5"]
    assert body["messages"] == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": request.user},
    ]


def test_without_json_schema_support_the_body_has_no_response_format():
    clock = Monotonic()
    upstream = served(sse(*reply_events(G1_CHUNKS)))
    run(upstream, clock, json_schema=False)

    body = json.loads(upstream.requests[0].content)
    assert "response_format" not in body
    assert set(body) == {
        "model", "stream", "reasoning_effort", "temperature", "max_tokens", "messages",
    }
    assert body["reasoning_effort"] == "none"


def test_no_authorization_header_without_a_key():
    clock = Monotonic()
    upstream = served(sse(*reply_events(G1_CHUNKS)))
    run(upstream, clock)
    assert "authorization" not in upstream.requests[0].headers


def test_the_key_goes_only_in_the_authorization_header(secret_key: str):
    clock = Monotonic()
    upstream = served(sse(*reply_events(G1_CHUNKS)))
    run(upstream, clock, api_key=secret_key)

    (sent,) = upstream.requests
    assert sent.headers["authorization"] == f"Bearer {secret_key}"
    assert secret_key not in sent.content.decode("utf-8")
    assert secret_key not in str(sent.url)


def test_a_remote_provider_receives_the_message_and_public_event_fields_only():
    clock = Monotonic()
    upstream = served(sse(*reply_events(G1_CHUNKS)))
    chat = OpenAiCompatChat("https://llm.example.com/v1", MODEL, transport=upstream.transport,
                            clock=clock)
    list(chat.stream(chat_request(clock)))

    (sent,) = upstream.requests
    assert sent.url.host == "llm.example.com"
    raw = sent.content.decode("utf-8")
    assert CUSTOMER not in raw and TOKEN not in raw
    payload = json.loads(json.loads(raw)["messages"][1]["content"])
    assert payload["pregunta"] == MESSAGE
    page = events()
    assert [event["nombre"] for event in payload["eventos"]] == [event.name for event in page]
    assert all(event.id not in raw and event.owner_id not in raw for event in page)
    assert set(payload["eventos"][0]) == {"ref", "nombre", "lugar", "inicio", "descripcion"}


# --------------------------------------------------------------------------- the reply


def test_a_valid_reply_split_across_reads_and_inside_an_escape_gives_the_json_loads_answer():
    clock = Monotonic()
    data = sse(*reply_events(G3_CHUNKS))  # G3 splits its escaped newline: '!\\' then 'n'
    pieces = run(Upstream(streaming(Body(split_bytes(data, 5)))), clock)

    assert texts(pieces) == "".join(G3_CHUNKS)
    assert answer_of(pieces) == json.loads("".join(G3_CHUNKS))["answer"]
    assert pieces[-1] == ChatPiece(stop="stop")


def test_a_unicode_escape_split_across_deltas_is_decoded():
    clock = Monotonic()
    content = json.dumps({"answer": "Mañana hay jazz 😀.", "cited_event_ids": ["E1"]})
    cut = content.index("\\u00f1") + 4  # inside "ñ"
    pieces = run(served(sse(*reply_events([content[:cut], content[cut:]]))), clock)

    assert answer_of(pieces) == json.loads(content)["answer"] == "Mañana hay jazz 😀."


# A provider that counts UTF-16 code units can cut an emoji between two deltas; a broken one can
# send a lone half. Either travels as an escape of the event's JSON (U35 review I1).
SURROGATE_CONTENTS = ['{"answer": "jazz ', "\ud83c", "\udfb7", ' y \ud83d."}']


def test_a_surrogate_escaped_in_a_delta_reaches_the_turn_as_text_and_never_raises():
    # The turn rejoins the pair and rejects the lone half; the adapter only passes them on.
    clock = Monotonic()
    data = b"".join(b"data: " + json.dumps(chunk(c)).encode() + b"\n\n" for c in SURROGATE_CONTENTS)
    pieces = run(served(data + sse(chunk(finish="stop"), "[DONE]")), clock)

    assert [piece.text for piece in pieces[:-1]] == SURROGATE_CONTENTS
    assert pieces[-1] == ChatPiece(stop="stop")


def test_a_surrogate_written_as_utf8_bytes_is_a_malformed_response(all_logs):
    # UTF-8 cannot encode a surrogate: the bytes ED A0 BD are not text.
    clock = Monotonic()
    bad = sse(chunk("\u2603")).replace("\u2603".encode(), b"\xed\xa0\xbd")
    body = Body([sse(chunk("Hola")), bad, sse(chunk(" che."), "[DONE]")])
    pieces = run(Upstream(streaming(body)), clock)

    assert pieces == [ChatPiece("Hola"), ChatPiece(failure="malformed_response")]


def test_a_real_reply_streams_as_its_content_pieces():
    clock = Monotonic()
    pieces = run(served(sse(*reply_events(G1_CHUNKS))), clock)

    assert [piece.text for piece in pieces[:-1]] == G1_CHUNKS
    assert pieces[-1] == ChatPiece(stop="stop")


@pytest.mark.parametrize(("finish", "stop"), [("stop", "stop"), ("length", "length"),
                                              ("content_filter", "stop")])
def test_finish_reason_becomes_the_last_pieces_stop(finish, stop):
    clock = Monotonic()
    pieces = run(served(sse(*reply_events(G1_CHUNKS[:10], finish=finish))), clock)
    assert pieces[-1] == ChatPiece(stop=stop)


def test_done_without_a_finish_reason_is_a_stop():
    clock = Monotonic()
    pieces = run(served(sse(chunk("Hola."), "[DONE]")), clock)
    assert pieces == [ChatPiece("Hola."), ChatPiece(stop="stop")]


def test_nothing_after_the_end_of_the_reply_is_read():
    clock = Monotonic()
    pieces = run(served(sse(chunk("Hola."), "[DONE]", chunk("extra"))), clock)
    assert texts(pieces) == "Hola."
    pieces = run(served(sse(chunk("Hola.", finish="stop"), chunk("extra"), "[DONE]")), clock)
    assert texts(pieces) == "Hola."


def test_comments_other_fields_crlf_usage_chunks_and_role_deltas_are_skipped():
    clock = Monotonic()
    data = (
        b": keep-alive\r\n\r\n"
        b"event: message\r\nid: 1\r\ndata:" + json.dumps(chunk(role="assistant")).encode()
        + b"\r\n\r\n"
        + sse(chunk("Hola"), newline="\r\n")
        + sse({"id": "x", "choices": [], "usage": {"completion_tokens": 3}})
        + sse(chunk(" che."), chunk(finish="stop"), "[DONE]")
    )
    pieces = run(served(data), clock)
    assert pieces == [ChatPiece("Hola"), ChatPiece(" che."), ChatPiece(stop="stop")]


def test_reasoning_deltas_yield_none_of_their_text_and_are_not_logged(all_logs):
    clock = Monotonic()
    items: list[dict | str] = [
        chunk(role="assistant", reasoning=REASONING[:30]),
        chunk(reasoning_content=REASONING[30:]),
    ]
    items += [chunk(piece, reasoning="Rule 4 says") for piece in G1_CHUNKS]
    items += [chunk(finish="stop", reasoning_content="Rule 4 says"), "[DONE]"]
    pieces = run(served(sse(*items)), clock)

    assert texts(pieces) == "".join(G1_CHUNKS)
    assert pieces[-1] == ChatPiece(stop="stop")
    for fragment in ("Rule 4", "Guitarras", "manouche"):
        assert all(fragment not in piece.text for piece in pieces)
        assert fragment not in all_logs.text


# --------------------------------------------------------------------------- failures


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_an_error_status_is_unavailable_after_one_call_and_its_body_is_never_logged(
    status, all_logs
):
    clock = Monotonic()
    body = Body([b'{"error": {"message": "quota exceeded, Rule 4 says"}}'])
    upstream = Upstream(streaming(body, status=status))
    pieces = run(upstream, clock)

    assert pieces == [ChatPiece(failure="http_status")]
    assert fallback_reason("http_status") == "unavailable"
    assert len(upstream.requests) == 1  # no retry
    assert str(status) in all_logs.text
    assert "quota" not in all_logs.text and "Rule 4" not in all_logs.text


def test_a_refused_connection_is_unavailable_after_one_call():
    clock = Monotonic()
    upstream = Upstream(raising(httpx.ConnectError("[Errno 111] Connection refused")))
    assert run(upstream, clock) == [ChatPiece(failure="transport_error")]
    assert fallback_reason("transport_error") == "unavailable"
    assert len(upstream.requests) == 1


def test_a_slow_drip_past_the_deadline_is_a_timeout_after_one_call():
    clock = Monotonic()
    data = sse(*reply_events(G1_CHUNKS))
    body = Body(split_bytes(data, 40), clock=clock, step=0.5)
    upstream = Upstream(streaming(body))
    pieces = run(upstream, clock)

    assert pieces[-1] == ChatPiece(failure="timeout")
    assert fallback_reason("timeout") == "timeout"
    assert len(upstream.requests) == 1
    assert body.served == int(TIMEOUT / 0.5)  # the read that reached the deadline is dropped
    assert body.served < len(body.pieces)
    assert body.closed is True


def test_a_provider_that_stops_sending_is_a_timeout():
    clock = Monotonic()
    body = Body(split_bytes(sse(*reply_events(G1_CHUNKS)), 64), fail_at=6,
                error=httpx.ReadTimeout("read timed out"))
    pieces = run(Upstream(streaming(body)), clock)
    assert pieces[-1] == ChatPiece(failure="timeout")


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        json.dumps({"error": {"message": "overloaded", "type": "server_error"}}),
        json.dumps(["a list"]),
        json.dumps({"choices": ["not an object"]}),
        json.dumps({"choices": [{"delta": "not an object"}]}),
        json.dumps({"choices": [{"delta": {"content": 5}}]}),
        json.dumps({"choices": {"0": {}}}),
    ],
)
def test_a_malformed_chunk_is_unavailable(bad, all_logs):
    clock = Monotonic()
    pieces = run(served(sse(chunk("Hola"), bad, chunk(" che."), "[DONE]")), clock)

    assert pieces == [ChatPiece("Hola"), ChatPiece(failure="malformed_response")]
    assert fallback_reason("malformed_response") == "unavailable"
    assert "overloaded" not in all_logs.text and "not json" not in all_logs.text


def test_a_body_that_ends_before_the_reply_does_is_malformed():
    clock = Monotonic()
    pieces = run(served(sse(*(chunk(piece) for piece in G1_CHUNKS[:8]))), clock)
    assert texts(pieces) == "".join(G1_CHUNKS[:8])
    assert pieces[-1] == ChatPiece(failure="malformed_response")


def test_closing_the_iterator_closes_the_upstream_stream():
    clock = Monotonic()
    body = Body(split_bytes(sse(*reply_events(G1_CHUNKS)), 64))
    stream = adapter(Upstream(streaming(body)), clock).stream(chat_request(clock))

    assert next(stream).text
    stream.close()
    assert body.closed is True
    assert body.served < len(body.pieces)


# --------------------------------------------------------------------------- the API key


def test_a_known_key_never_reaches_a_log_a_piece_or_an_exception_even_when_echoed(
    secret_key: str, all_logs
):
    clock = Monotonic()
    echo = json.dumps({"error": {"message": f"Incorrect API key provided: {secret_key}"}})
    upstream = Upstream(streaming(Body([echo.encode()]), status=401))
    settings = Settings(chat_provider="openai_compat", chat_base_url="https://llm.example.com/v1",
                        chat_api_key=SecretStr(secret_key))

    port = build_chat_port(settings)
    assert isinstance(port, OpenAiCompatChat)
    chat = OpenAiCompatChat(settings.chat_base_url, MODEL, api_key=secret_key,
                            transport=upstream.transport, clock=clock)
    pieces = list(chat.stream(chat_request(clock)))  # never raises

    assert upstream.requests[0].headers["authorization"] == f"Bearer {secret_key}"
    assert pieces == [ChatPiece(failure="http_status")]
    assert all(secret_key not in piece.text for piece in pieces)
    assert secret_key not in all_logs.text
    assert all(secret_key not in record.getMessage() for record in all_logs.records)
    assert secret_key not in repr(port) and secret_key not in repr(chat)
    assert secret_key not in repr(settings)


def test_a_key_that_cannot_be_sent_is_a_transport_error_without_the_key(all_logs):
    clock = Monotonic()
    key = "sk-clave-señal-" + secrets.token_hex(8)  # not ASCII: no header can carry it
    upstream = served(sse(*reply_events(G1_CHUNKS)))
    pieces = run(upstream, clock, api_key=key)

    assert pieces == [ChatPiece(failure="transport_error")]
    assert upstream.requests == []
    assert key not in all_logs.text


def test_the_start_line_says_only_whether_a_key_is_set(secret_key: str, all_logs):
    build_chat_port(Settings(chat_provider="openai_compat",
                             chat_base_url="https://user:pw-in-url@llm.example.com:8443/v1",
                             chat_api_key=SecretStr(secret_key)))
    build_chat_port(Settings(chat_provider="openai_compat"))

    lines = [r.getMessage() for r in all_logs.records if r.name == "recommendations.chat"]
    assert lines == [
        (
            "chat provider=openai_compat model=gemma4:e4b base_url_host=llm.example.com "
            "api_key_set=true"
        ),
        "chat provider=openai_compat model=gemma4:e4b base_url_host=h5-ollama api_key_set=false",
    ]
    assert secret_key not in all_logs.text and "pw-in-url" not in all_logs.text


def test_the_composition_passes_the_url_the_key_and_the_schema_flag(secret_key: str):
    clock = Monotonic()
    port = build_chat_port(Settings(chat_provider="openai_compat",
                                    chat_base_url="http://h5-ollama:11434/v1/",
                                    chat_model="other-model", chat_json_schema=False,
                                    chat_api_key=SecretStr(secret_key)))
    assert isinstance(port, OpenAiCompatChat)
    assert port.url == "http://h5-ollama:11434/v1/chat/completions"

    upstream = served(sse(*reply_events(G1_CHUNKS)))
    port._transport, port._clock = upstream.transport, clock  # the built port, on the fake
    list(port.stream(chat_request(clock)))
    body = json.loads(upstream.requests[0].content)
    assert body["model"] == "other-model"
    assert "response_format" not in body
    assert upstream.requests[0].headers["authorization"] == f"Bearer {secret_key}"


def test_build_services_gives_the_openai_compatible_port_when_configured():
    from recommendations_service.composition import build_services

    services = build_services(Settings(chat_provider="openai_compat"))
    try:
        assert isinstance(services.chat, OpenAiCompatChat)
    finally:
        services.close()
