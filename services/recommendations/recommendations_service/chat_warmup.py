"""Chat warm-up CLI (`stage-ii-event-chat` design D2, D11): `python -m recommendations_service.chat_warmup`.

A cold chat model is slow: a fresh container took 82-113 s to load `gemma4:e4b`, and even after a
tiny warm-up call the first full-size prompt paid about 15 s of prompt evaluation (spike U30). A
chat turn has at most `CHAT_TIMEOUT_SECONDS` (30 s at most), so the first customer would get the
`timeout` fallback. Before a demo this command sends ONE full-size call through the configured
provider (`CHAT_PROVIDER`, built by the same `build_chat_port` as the service):

- the real fixed instruction and five events of the synthetic demo dataset, with their
  descriptions, laid out as every chat turn is (`build_chat_request`);
- the same `num_ctx` and `keep_alive` as every chat call (a different `num_ctx` reloads the model)
  and the same output cap (`CHAT_MAX_TOKENS`);
- a 180 s deadline instead of the per-turn `CHAT_TIMEOUT_SECONDS`.

Output: one line on stdout with the load time, the wall time from sending the call until the reply
ended, and exit 0. A reply stopped by the output cap still counts: the model was loaded and
answered. Any failure exits 1 with one line on stderr: the provider is disabled, the port's failure
(`timeout`, `transport_error`, `http_status`, `malformed_response`), a reply that ended without its
last piece, invalid settings, or the type of an unexpected exception. Nothing else is printed: never
the reply, the prompt, the base URL or the API key.
"""

import argparse
import logging
import sys
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import TextIO
from uuid import UUID

from recommendations_service.application.recommend import Clock, utc_now
from recommendations_service.composition import build_chat_port
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.chat import ChatPiece, ChatPort, ChatRequest, build_chat_request
from recommendations_service.settings import Settings

EXIT_OK = 0
EXIT_FAILED = 1
WARMUP_TIMEOUT_SECONDS = 180.0
# The spike's first grounded case (G1), a question the five events answer.
WARMUP_MESSAGE = "Quiero ir a escuchar jazz este mes, ¿qué me recomendás?"
# The first five events of the synthetic demo dataset (`demo/dataset.py`): name, venue, description
# and days from now. Copied, not imported, because the service never imports the demo package; a
# test keeps them equal to the dataset. Each starts at 21:00 UTC and lasts 3 hours, as there.
WARMUP_EVENTS: tuple[tuple[str, str, str, int], ...] = (
    (
        "Noche de jazz con cuarteto",
        "Sala Los Cedros",
        (
            "Un cuarteto toca standards en una sala íntima. Concierto de jazz en vivo con saxo, piano "
            "e improvisación."
        ),
        7,
    ),
    (
        "Big band de jazz de domingo",
        "Club de Jazz La Esquina",
        (
            "Una big band de dieciséis músicos toca swing para bailar. Concierto de jazz en vivo con "
            "saxo, piano e improvisación."
        ),
        14,
    ),
    (
        "Trío de bossa nova y jazz",
        "Café Cultural Riachuelo",
        (
            "Un trío mezcla bossa nova con jazz moderno. Concierto de jazz en vivo con saxo, piano e "
            "improvisación."
        ),
        9,
    ),
    (
        "Blues y jazz en el club",
        "Club de Jazz La Esquina",
        (
            "Una banda local y músicos invitados tocan blues. Concierto de jazz en vivo con saxo, "
            "piano e improvisación."
        ),
        21,
    ),
    (
        "Festival de jazz latino",
        "Anfiteatro del Parque Norte",
        (
            "Un festival al aire libre con tres bandas y percusión. Concierto de jazz en vivo con "
            "saxo, piano e improvisación."
        ),
        40,
    ),
)
_START_HOUR = 21
_DURATION = timedelta(hours=3)
_OWNER = str(UUID(int=0))


def warmup_events(now: datetime) -> tuple[EventInfo, ...]:
    """The five events as the catalog would hold them on `now`'s run."""
    events = []
    for number, (name, venue, description, days) in enumerate(WARMUP_EVENTS, start=1):
        start = (now + timedelta(days=days)).replace(
            hour=_START_HOUR, minute=0, second=0, microsecond=0
        )
        events.append(
            EventInfo(
                id=str(UUID(int=number)),
                name=name,
                venue=venue,
                description=description,
                owner_id=_OWNER,
                start_at=start,
                end_at=start + _DURATION,
            )
        )
    return tuple(events)


def warmup_request(*, now: datetime, max_tokens: int, deadline: float) -> ChatRequest:
    """A chat turn's request on the five events: the size of a real one."""
    return build_chat_request(
        now=now,
        events=warmup_events(now),
        history=(),
        message=WARMUP_MESSAGE,
        max_tokens=max_tokens,
        deadline=deadline,
    )


def _last_piece(port: ChatPort, request: ChatRequest) -> ChatPiece | None:
    """Read the reply to its last piece (`stop` or `failure`) and close the port's stream."""
    pieces = port.stream(request)
    try:
        for piece in pieces:
            if piece.failure is not None or piece.stop is not None:
                return piece
        return None
    finally:
        pieces.close()


def run(
    port: ChatPort,
    *,
    max_tokens: int,
    timeout_seconds: float = WARMUP_TIMEOUT_SECONDS,
    clock: Clock = utc_now,
    monotonic: Callable[[], float] = time.monotonic,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Send the one full-size call through `port`; print the load time or why it failed."""
    out = out or sys.stdout
    err = err or sys.stderr
    if not port.enabled:
        print("chat warm-up failed: the chat provider is disabled", file=err)
        return EXIT_FAILED
    started = monotonic()
    request = warmup_request(now=clock(), max_tokens=max_tokens, deadline=started + timeout_seconds)
    try:
        last = _last_piece(port, request)
    except Exception as error:  # noqa: BLE001 - only the type: a message could quote the reply
        print(f"chat warm-up failed: {type(error).__name__}", file=err)
        return EXIT_FAILED
    elapsed = monotonic() - started
    if last is None:
        print(
            f"chat warm-up failed: the reply ended without its last piece after {elapsed:.2f} s",
            file=err,
        )
        return EXIT_FAILED
    if last.failure is not None:
        print(f"chat warm-up failed: {last.failure} after {elapsed:.2f} s", file=err)
        return EXIT_FAILED
    print(f"chat warm-up: the model is ready, load time {elapsed:.2f} s", file=out)
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="python -m recommendations_service.chat_warmup",
        description="Load the chat model with one full-size call so the first chat turn is fast.",
    ).parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        settings = Settings()
    except ValueError as error:  # the validation message could quote a value
        print(f"chat warm-up failed: invalid settings: {type(error).__name__}", file=sys.stderr)
        return EXIT_FAILED
    try:
        port = build_chat_port(settings)
    except ValueError as error:  # a fixed message that never repeats the URL
        print(f"chat warm-up failed: {error}", file=sys.stderr)
        return EXIT_FAILED
    return run(port, max_tokens=settings.chat_max_tokens)


if __name__ == "__main__":
    raise SystemExit(main())
