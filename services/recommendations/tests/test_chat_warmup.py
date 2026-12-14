"""The chat warm-up CLI (`stage-ii-event-chat` task 2.9) on fake ports: no network and no model.

`python -m recommendations_service.chat_warmup` sends one full-size call through the configured
provider: the real instruction, five demo events and the same `num_ctx`, with a 180 s deadline. It
prints the load time and exits 0, or exits 1 with the failure reason, and never prints the reply,
the prompt or a secret. The real run against Ollama is task 5.2.
"""

import io
import json
import logging
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
from chat_fixtures import G1_CHUNKS
from chat_turns import FakeChat
from chat_upstream import Body, Upstream, streaming

from demo import dataset
from recommendations_service import chat_warmup
from recommendations_service.adapters.chat_ollama import OllamaChat
from recommendations_service.adapters.chat_openai_compat import OpenAiCompatChat
from recommendations_service.composition import build_chat_port
from recommendations_service.domain.chat import DESCRIPTION_MAX_CHARS, SYSTEM_PROMPT, ChatPort
from recommendations_service.settings import Settings

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
ANSWER_TEXT = "Te recomiendo 'Noche de jazz con cuarteto', un plan ideal"


def answering() -> FakeChat:
    return FakeChat.answering(ANSWER_TEXT + ".", ["E1"])


def ticks(*values: float) -> Iterator[float]:
    """A monotonic clock that returns the given readings, then keeps the last one."""
    yield from values
    while True:
        yield values[-1]


def warm(port: ChatPort, *, start: float = 100.0, end: float = 114.92, max_tokens: int = 256):
    out, err = io.StringIO(), io.StringIO()
    clock = ticks(start, end)
    code = chat_warmup.run(
        port,
        max_tokens=max_tokens,
        clock=lambda: NOW,
        monotonic=lambda: next(clock),
        out=out,
        err=err,
    )
    return code, out.getvalue(), err.getvalue()


# --------------------------------------------------------------------------- success


def test_a_full_size_call_prints_the_load_time_and_exits_0() -> None:
    code, out, err = warm(answering())
    assert code == 0
    assert out == "chat warm-up: the model is ready, load time 14.92 s\n"
    assert err == ""


def test_the_call_is_full_size_with_the_real_instruction_and_five_demo_events() -> None:
    port = answering()
    warm(port, max_tokens=99)
    (request,) = port.requests
    assert request.system == SYSTEM_PROMPT
    assert request.refs == ("E1", "E2", "E3", "E4", "E5")
    assert request.max_tokens == 99
    payload = json.loads(request.user)
    assert [event["nombre"] for event in payload["eventos"]] == [
        event.name for event in dataset.EVENTS[:5]
    ]
    assert all(event["descripcion"] for event in payload["eventos"])
    assert payload["pregunta"] == chat_warmup.WARMUP_MESSAGE
    assert payload["historial"] == []


def test_the_deadline_is_180_seconds_after_the_call_starts() -> None:
    port = answering()
    warm(port, start=500.0)
    assert port.requests[0].deadline == 500.0 + 180.0
    assert chat_warmup.WARMUP_TIMEOUT_SECONDS == 180.0


def test_the_warmup_events_are_the_first_five_of_the_demo_dataset() -> None:
    # Copied, not imported: the service never imports the demo package.
    assert chat_warmup.WARMUP_EVENTS == tuple(
        (event.name, event.venue, event.description, event.starts_in_days)
        for event in dataset.EVENTS[:5]
    )
    assert all(len(event[2]) <= DESCRIPTION_MAX_CHARS for event in chat_warmup.WARMUP_EVENTS)


def test_the_warmup_events_start_in_the_future_at_the_demo_hour() -> None:
    events = chat_warmup.warmup_events(NOW)
    assert len(events) == 5 and len({event.id for event in events}) == 5
    assert all(event.start_at > NOW and event.start_at.hour == 21 for event in events)
    assert all(event.end_at is not None and event.end_at > event.start_at for event in events)


def test_a_reply_cut_by_the_output_cap_still_counts_as_warm() -> None:
    code, out, _ = warm(FakeChat(['{"answer": "Te recomiendo'], stop="length"))
    assert code == 0
    assert "load time" in out


def test_the_reply_text_is_never_printed() -> None:
    code, out, err = warm(answering())
    assert code == 0
    assert "recomiendo" not in out + err and "Noche de jazz" not in out + err


def test_the_port_is_closed_when_the_reply_ends() -> None:
    port = answering()
    warm(port)
    assert port.closed == 1


# --------------------------------------------------------------------------- failures


@pytest.mark.parametrize(
    "failure", ["timeout", "transport_error", "http_status", "malformed_response"]
)
def test_a_failed_call_exits_1_with_the_reason_and_no_text(failure) -> None:
    port = FakeChat(['{"answer": "Te recomiendo '], failure=failure)
    code, out, err = warm(port)
    assert code == 1
    assert out == ""
    assert err == f"chat warm-up failed: {failure} after 14.92 s\n"
    assert port.closed == 1


def test_a_disabled_provider_exits_1_without_calling_it() -> None:
    port = FakeChat(enabled=False)
    code, out, err = warm(port)
    assert code == 1
    assert out == ""
    assert err == "chat warm-up failed: the chat provider is disabled\n"
    assert port.requests == []


def test_a_reply_that_ends_without_its_last_piece_exits_1() -> None:
    port = FakeChat(['{"answer": "Te recomiendo '], stop=None)
    code, out, err = warm(port)
    assert code == 1
    assert out == ""
    assert err == "chat warm-up failed: the reply ended without its last piece after 14.92 s\n"


def test_a_port_that_raises_exits_1_with_the_exception_type_only() -> None:
    port = FakeChat(["x"], raises=RuntimeError("sk-leaked-key and the reply text"))
    code, out, err = warm(port)
    assert code == 1
    assert err == "chat warm-up failed: RuntimeError\n"
    assert "sk-leaked" not in out + err
    assert port.closed == 1


# --------------------------------------------------------------------------- main(), real adapters


def ollama_lines(chunks: list[str]) -> list[bytes]:
    lines = [
        {"message": {"role": "assistant", "content": chunk}, "done": False} for chunk in chunks
    ]
    lines.append(
        {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"}
    )
    return [json.dumps(line, ensure_ascii=False).encode("utf-8") + b"\n" for line in lines]


def through(monkeypatch: pytest.MonkeyPatch, upstream: Upstream) -> list[Settings]:
    """main() builds the configured provider with `build_chat_port`; only its transport is swapped
    for the fake upstream. Returns the settings main() used."""
    seen: list[Settings] = []

    def build(settings: Settings) -> ChatPort:
        seen.append(settings)
        port = build_chat_port(settings)
        assert isinstance(port, OllamaChat | OpenAiCompatChat)
        port._transport = upstream.transport
        return port

    monkeypatch.setattr(chat_warmup, "build_chat_port", build)
    return seen


def test_main_calls_ollama_with_the_same_num_ctx_keep_alive_and_cap_as_a_chat_turn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHAT_PROVIDER", "ollama")
    monkeypatch.setenv("CHAT_BASE_URL", "http://ollama.test:11434")
    monkeypatch.setenv("CHAT_NUM_CTX", "2048")
    monkeypatch.setenv("CHAT_KEEP_ALIVE", "45m")
    monkeypatch.setenv("CHAT_MAX_TOKENS", "99")
    upstream = Upstream(streaming(Body(ollama_lines(G1_CHUNKS))))
    through(monkeypatch, upstream)

    code = chat_warmup.main([])

    captured = capsys.readouterr()
    assert code == 0
    assert captured.out.startswith("chat warm-up: the model is ready, load time ")
    (sent,) = upstream.requests
    assert str(sent.url) == "http://ollama.test:11434/api/chat"
    body = json.loads(sent.content)
    assert body["options"]["num_ctx"] == 2048
    assert body["options"]["num_predict"] == 99
    assert body["keep_alive"] == "45m"
    assert body["think"] is False
    assert body["messages"][0]["content"] == SYSTEM_PROMPT
    assert len(json.loads(body["messages"][1]["content"])["eventos"]) == 5
    # The deadline is the warm-up's 180 s, not CHAT_TIMEOUT_SECONDS (at most 30).
    assert sent.extensions["timeout"]["read"] == pytest.approx(180.0, abs=1.0)
    assert "Noche de jazz" not in captured.out + captured.err


def test_main_never_prints_the_api_key_even_when_the_provider_echoes_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    key = f"sk-test-{secrets.token_hex(16)}"
    monkeypatch.setenv("CHAT_PROVIDER", "openai_compat")
    monkeypatch.setenv("CHAT_BASE_URL", "http://provider.test/v1")
    monkeypatch.setenv("CHAT_API_KEY", key)
    upstream = Upstream(lambda request: httpx.Response(401, json={"error": f"invalid key {key}"}))
    through(monkeypatch, upstream)

    code = chat_warmup.main([])

    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.splitlines()[-1].startswith("chat warm-up failed: http_status after ")
    assert upstream.requests[0].headers["authorization"] == f"Bearer {key}"
    assert key not in captured.out + captured.err + caplog.text


def test_main_with_the_disabled_provider_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHAT_PROVIDER", "disabled")
    assert chat_warmup.main([]) == 1
    assert "the chat provider is disabled" in capsys.readouterr().err


def test_main_with_invalid_settings_exits_1_without_the_value(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHAT_PROVIDER", "secret-looking-provider")
    assert chat_warmup.main([]) == 1
    err = capsys.readouterr().err
    assert err == "chat warm-up failed: invalid settings: ValidationError\n"


def test_main_with_a_base_url_that_is_not_http_exits_1_without_the_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHAT_PROVIDER", "ollama")
    monkeypatch.setenv("CHAT_BASE_URL", "ftp://user:hunter2@ollama.test")
    assert chat_warmup.main([]) == 1
    captured = capsys.readouterr()
    assert "CHAT_BASE_URL must be an http(s) URL with a host" in captured.err
    assert "hunter2" not in captured.out + captured.err
