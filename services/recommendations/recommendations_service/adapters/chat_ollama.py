"""Chat adapters (`stage-ii-event-chat` design D3): `OllamaChat` on Ollama's native API, and
`DisabledChat`."""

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


class DisabledChat:
    """No model (CI, the preview overlay). The use case does not call it; if called, it answers
    with one `disabled` failure and contacts nothing."""

    enabled = False

    def stream(self, request: ChatRequest) -> Generator[ChatPiece, None, None]:
        yield ChatPiece(failure="disabled")


class _OllamaLines:
    """Ollama's streamed `/api/chat` body: one JSON object per line, the last with `done: true`.
    Only `message.content` is copied; `message.thinking` and every other field are never read."""

    def line(self, line: str) -> tuple[str, StopReason | None]:
        if not line.strip():
            return "", None
        chunk = json_object(line)
        message = chunk.get("message")
        text = ""
        if message is not None:
            if not isinstance(message, dict):
                raise MalformedStream
            text = optional_text(message.get("content"))
        if chunk.get("done") is True:
            return text, stop_reason(chunk.get("done_reason"))
        return text, None

    def end(self) -> tuple[str, StopReason | None]:
        return "", None  # no `done` line: the reply never ended


class OllamaChat:
    """`POST {base_url}/api/chat` with `stream: true`, reasoning off (`think: false`), the reply's
    JSON schema as `format`, a fixed `keep_alive` and `num_ctx` (a change reloads the model), the
    output cap as `num_predict`, and temperature 0. No vendor SDK, no API key, no retry."""

    enabled = True

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        keep_alive: str = "30m",
        num_ctx: int = 4096,
        transport: httpx.BaseTransport | None = None,
        clock: Clock = time.monotonic,
    ) -> None:
        self.url = base_url.rstrip("/") + "/api/chat"
        self._model = model
        self._keep_alive = keep_alive
        self._num_ctx = num_ctx
        self._transport = transport
        self._clock = clock

    def stream(self, request: ChatRequest) -> Generator[ChatPiece, None, None]:
        return stream_chat(
            provider="ollama",
            url=self.url,
            body=self._body(request),
            headers={},
            request=request,
            parser=_OllamaLines(),
            clock=self._clock,
            transport=self._transport,
        )

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        return {
            "model": self._model,
            "stream": True,
            "think": False,
            "keep_alive": self._keep_alive,
            "format": output_schema(request.refs),
            "options": {
                "temperature": 0,
                "num_ctx": self._num_ctx,
                "num_predict": request.max_tokens,
            },
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
