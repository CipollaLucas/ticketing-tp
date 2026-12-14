"""The stream mode of `POST /api/v1/me/chat` (`stage-ii-event-chat` design D9 to D11).

A request that accepts `text/event-stream` gets the turn's events as server-sent events:

    event: token
    data: {"text": "¡Claro! Para escuchar jazz este mes te recomiendo "}

    event: replace
    data: {"text": "No pude preparar una respuesta automática en este momento. ..."}

    event: done
    data: {"events": [...], "degraded": true, "fallback_reason": "invalid_output", ...}

`token` carries answer text that passed the stream guard, `replace` (at most once, only on a
fallback) the text that replaces everything sent before it, and `done` (always last, exactly once)
the cards, `degraded`, `fallback_reason`, `has_more` and `generated_at`. Cards appear only in
`done`. There is no `id:` and no `retry:`: a turn is not resumable.

Threads. The use case's events come from a sync generator that drives the chat port's generator
(and its httpx stream), and both must be consumed in ONE thread, from start to close (design
implementation notes). Starlette's `StreamingResponse` over a sync iterator would call `next()`
from whichever threadpool worker is free, one item at a time, and leave the generator to the
garbage collector when the client leaves. So here one worker thread per turn
(`anyio.to_thread.run_sync`) starts the generator, hands each frame to the response through a
bounded memory channel, and closes the generator itself, whatever ends the stream:
- the turn ends: the last frame is `done`, the generator finishes, and the channel closes;
- the client leaves or the response is cancelled (a disconnect seen by Starlette, a `send` that
  fails, a server shutting down): the async side sets a stop flag and closes its end of the
  channel. The worker notices at its next event (the flag, or the hand-off failing), closes the
  generator in its own thread, which closes the port's generator and its upstream connection
  and releases the concurrency slot in the use case's `finally`, and returns. A read blocked
  inside the adapter ends at the latest at the whole-turn deadline, through its watchdog.
The response waits for the worker (`abandon_on_cancel=False`), so when it ends the turn has been
closed. Only those "response is gone" errors of the hand-off end the stream quietly. A frame that
cannot be built is our own error, never taken for a client that left: it is logged by its type
(never its text), and the worker throws `EventNotSent` into the turn, which ends with the
`unavailable` fallback, so the stream still ends with `replace` and `done`.
"""

import concurrent.futures
import json
import logging
import threading
from collections.abc import Generator, Mapping
from datetime import UTC, datetime
from typing import Any

import anyio
import anyio.from_thread
import anyio.to_thread
from anyio.streams.memory import MemoryObjectSendStream
from starlette.responses import StreamingResponse
from starlette.types import Send

from recommendations_service.application.chat import (
    ChatDone,
    ChatEvent,
    ChatReplace,
    EventNotSent,
)
from recommendations_service.domain.catalog import EventInfo

logger = logging.getLogger("recommendations.chat")

EVENT_STREAM = "text/event-stream"
# `X-Accel-Buffering: no` keeps NGINX from buffering the stream even where `proxy_buffering off`
# is missing (design D12). The content type is set whole, without a charset: SSE is UTF-8 only.
STREAM_HEADERS = {
    "Content-Type": EVENT_STREAM,
    "Cache-Control": "no-store",
    "X-Accel-Buffering": "no",
}
# Frames the worker may write ahead of the client. A reply is about 30 to 100 frames, one per
# word, so a client that stops reading stops the model after a few words, not at the deadline.
BUFFERED_FRAMES = 16


def wants_event_stream(accept: str | None) -> bool:
    """Whether the `Accept` header asks for the stream: a media range `text/event-stream` with a
    quality above 0. Anything else (no header, `application/json`, `*/*`, `text/*`) gets the JSON
    mode, the default (design D9)."""
    if not accept:
        return False
    for media_range in accept.split(","):
        kind, *parameters = (part.strip() for part in media_range.split(";"))
        if kind.lower() == EVENT_STREAM and _quality(parameters) > 0:
            return True
    return False


def _quality(parameters: list[str]) -> float:
    for parameter in parameters:
        name, _, value = parameter.partition("=")
        if name.strip().lower() == "q":
            try:
                return float(value.strip())
            except ValueError:
                return 0.0  # an unreadable quality accepts nothing
    return 1.0


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _card(event: EventInfo) -> dict[str, Any]:
    """An event card, from the catalog copy: never the model's text."""
    return {
        "id": event.id,
        "name": event.name,
        "venue": event.venue,
        "start_at": _iso(event.start_at),
        "end_at": _iso(event.end_at) if event.end_at is not None else None,
    }


def done_fields(done: ChatDone) -> dict[str, Any]:
    """What a turn ends with, in both modes: the cards, `degraded`, `fallback_reason`, `has_more`
    and `generated_at`. The JSON mode adds `answer`; the stream sent the text before."""
    return {
        "events": [_card(event) for event in done.events],
        "degraded": done.degraded,
        "fallback_reason": done.fallback_reason,
        "has_more": done.has_more,
        "generated_at": _iso(done.generated_at),
    }


def sse_frame(event: ChatEvent) -> bytes:
    """One server-sent event: an `event:` line and one `data:` line with a JSON object. JSON keeps
    any newline of the text escaped, so a frame is always exactly these two lines."""
    if isinstance(event, ChatDone):
        name, data = "done", done_fields(event)
    else:
        name = "replace" if isinstance(event, ChatReplace) else "token"
        data = {"text": event.text}
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


class ChatEventStream(StreamingResponse):
    """The 200 of the stream mode, built after everything that decides a 4xx or 5xx (design D9).
    Starlette's `StreamingResponse.__call__` is kept for what it does around the body: it cancels
    `stream_response` when the client disconnects (before ASGI 2.4) or turns a failed `send` into
    a disconnect (2.4). The body itself is the worker described in the module docstring."""

    def __init__(
        self, events: Generator[ChatEvent, None, None], headers: Mapping[str, str]
    ) -> None:
        # `StreamingResponse.__init__` is not called: it would wrap a sync iterator for the
        # threadpool, which is exactly what must not happen to this generator.
        self._events = events
        self.status_code = 200
        self.media_type = EVENT_STREAM
        self.background = None
        self.init_headers(headers)

    async def stream_response(self, send: Send) -> None:
        to_client, from_worker = anyio.create_memory_object_stream[bytes](BUFFERED_FRAMES)
        stop = threading.Event()
        # What a hand-off raises in the worker once the response is gone: its end of the channel
        # closed, or the response's task cancelled (the event loop's own cancellation class).
        gone = (
            anyio.BrokenResourceError,
            anyio.ClosedResourceError,
            concurrent.futures.CancelledError,
            anyio.get_cancelled_exc_class(),
        )
        async with anyio.create_task_group() as worker:
            worker.start_soon(self._own_turn, to_client, stop, gone)
            try:
                await send(
                    {
                        "type": "http.response.start",
                        "status": self.status_code,
                        "headers": self.raw_headers,
                    }
                )
                async with from_worker:
                    async for frame in from_worker:
                        await send({"type": "http.response.body", "body": frame, "more_body": True})
            finally:
                # However this ends (the last frame, a disconnect, a cancelled response), the
                # worker stops at its next event; the task group then waits until it has closed
                # the turn.
                stop.set()
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def _own_turn(
        self,
        to_client: MemoryObjectSendStream[bytes],
        stop: threading.Event,
        gone: tuple[type[BaseException], ...],
    ) -> None:
        with to_client:  # closing it, once the worker returned, ends the response's loop
            await anyio.to_thread.run_sync(self._drive, to_client, stop, gone)

    def _drive(
        self,
        to_client: MemoryObjectSendStream[bytes],
        stop: threading.Event,
        gone: tuple[type[BaseException], ...],
    ) -> None:
        """Runs in one worker thread: starts the turn, hands each frame over, and closes the turn
        in this same thread when it ends or when the response is gone."""
        events = self._events
        not_sent = False
        try:
            event = next(events)
            while not stop.is_set():
                try:
                    frame = sse_frame(event)
                except Exception as error:
                    if not_sent:
                        raise  # the fallback's own frame: no second attempt
                    # Our error, not a client that left: the turn answers with its fallback.
                    logger.warning("chat stream error: %s", type(error).__name__)
                    not_sent = True
                    event = events.throw(EventNotSent())
                    continue
                try:
                    anyio.from_thread.run(to_client.send, frame)
                except gone:
                    return  # the client left, or the response was cancelled
                event = next(events)
        except StopIteration:
            pass  # the turn ended with `done`
        except Exception as error:  # noqa: BLE001 - the stream ends without `done`
            logger.warning("chat stream error: %s", type(error).__name__)
        finally:
            try:
                # Here, not in the garbage collector: this closes the chat port's generator and
                # its upstream connection, releases the concurrency slot and logs the turn.
                events.close()
            except Exception as error:  # noqa: BLE001
                logger.warning("chat stream error: %s", type(error).__name__)
