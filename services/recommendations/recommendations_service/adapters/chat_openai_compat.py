"""`OpenAiCompatChat` (`stage-ii-event-chat` design D4): an OpenAI-compatible chat provider,
streamed, no vendor SDK.

`POST {CHAT_BASE_URL}/chat/completions` works with Ollama's own `/v1` and most hosted providers.
No paid provider is exercised by this project: CI uses a fake server, and the local run uses
Ollama's `/v1`. With a `CHAT_BASE_URL` outside the platform, the customer's messages and the page's
public event fields leave the machine, and nothing else (the request carries nothing else).
"""

import time
from collections.abc import Generator
from typing import Any

import httpx

from recommendations_service.adapters._chat_stream import (
    Clock,
    MalformedStream,
    json_object,
    optional_text,
    stop_reason,
    stream_chat,
)
from recommendations_service.domain.chat import ChatPiece, ChatRequest, StopReason, output_schema


class _ServerSentEvents:
    """Server-sent events: `data:` lines joined until a blank line, comments and other fields
    ignored; `data: [DONE]` or a `finish_reason` ends the reply. Only `choices[0].delta.content`
    is copied: `delta.reasoning`, `delta.reasoning_content` and every other field are never read."""

    def __init__(self) -> None:
        self._data: list[str] = []

    def line(self, line: str) -> tuple[str, StopReason | None]:
        if line == "":
            return self._dispatch()
        if line.startswith(":"):
            return "", None
        name, _, value = line.partition(":")
        if name == "data":
            self._data.append(value.removeprefix(" "))
        return "", None

    def end(self) -> tuple[str, StopReason | None]:
        return self._dispatch()  # an event the body ended without its blank line

    def _dispatch(self) -> tuple[str, StopReason | None]:
        if not self._data:
            return "", None
        data, self._data = "\n".join(self._data), []
        if data.strip() == "[DONE]":
            return "", "stop"
        chunk = json_object(data)
        choices = chunk.get("choices")
        if not choices:  # absent or empty: a usage-only chunk
            return "", None
        if not isinstance(choices, list) or not isinstance(choices[0], dict):
            raise MalformedStream
        choice = choices[0]
        delta = choice.get("delta")
        text = ""
        if delta is not None:
            if not isinstance(delta, dict):
                raise MalformedStream
            text = optional_text(delta.get("content"))
        finish = choice.get("finish_reason")
        return text, None if finish is None else stop_reason(finish)


class OpenAiCompatChat:
    """`stream: true`, reasoning off (`reasoning_effort: "none"`), `max_tokens` as the output cap,
    temperature 0 and, when `json_schema` is on, a strict `response_format` whose enum is the
    page's references. `Authorization: Bearer` is sent only when a key is set. A non-200 status
    (401, 429 and 5xx included), a refused connection or a malformed chunk is a failure piece
    (`unavailable`), a passed deadline is `timeout`; nothing is retried, so a turn costs at most
    one generation, and the provider's error body is never read."""

    enabled = True

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str = "",
        json_schema: bool = True,
        transport: httpx.BaseTransport | None = None,
        clock: Clock = time.monotonic,
    ) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._json_schema = json_schema
        self._transport = transport
        self._clock = clock

    def stream(self, request: ChatRequest) -> Generator[ChatPiece, None, None]:
        return stream_chat(
            provider="openai_compat",
            url=self.url,
            body=self._body(request),
            headers=self._headers,
            request=request,
            parser=_ServerSentEvents(),
            clock=self._clock,
            transport=self._transport,
        )

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "stream": True,
            "reasoning_effort": "none",
            "temperature": 0,
            "max_tokens": request.max_tokens,
        }
        if self._json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "chat_answer",
                    "strict": True,
                    "schema": output_schema(request.refs),
                },
            }
        body["messages"] = [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.user},
        ]
        return body
