"""AnswerChat: one chat turn (`stage-ii-event-chat` design D1, D6 to D10, D14), for both modes.

Calling the use case decides everything that comes before a response starts, in this order:
1. the customer behind the bearer (Identity, fails closed): `unauthenticated`, `denied` or
   `unavailable`;
2. the customer's message limit: `rate_limited`, with the seconds to wait;
3. the retrieval query (decision 3) and one page of events: `unavailable` when there is no
   catalog and no copy of it.

Only `ok` carries `events`: a generator that runs the rest of the turn when it is iterated, and
yields the events both response modes are built from:
- `ChatToken`: answer text that passed the stream guard (zero or more);
- `ChatReplace`: the fallback text, which replaces everything sent before it (at most once, and
  only on a fallback);
- `ChatDone`: always last, exactly once, with the whole answer, the cards, `degraded`,
  `fallback_reason` and `has_more`.

After the page come: the fixed "no encontré" / "no tengo más" answers without the model; the
`disabled` provider; the concurrency cap (a non-blocking `BoundedSemaphore`, `busy`); then the call,
the stream guard, the final validation and the fallback. Trouble with the chat model never raises
out of here: a port that raises anyway is the `unavailable` fallback. So is an error of the turn's
own code, and an event its consumer could not send (the consumer throws `EventNotSent` into the
generator): the turn closes what it was doing and ends with the `unavailable` fallback.

The generator drives the chat port's generator and closes it in its `finally`, so it must be
consumed and closed in ONE thread (design implementation notes). One line per turn is logged on
`recommendations.chat`, without the message, the history, the answer or the reasoning.
"""

import contextlib
import logging
import threading
import time
from collections.abc import Callable, Collection, Generator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from recommendations_service.application.auth import authenticate
from recommendations_service.application.ports import IdentityPort
from recommendations_service.application.rate_limit import ChatRateLimiter
from recommendations_service.application.recommend import (
    Clock,
    EventPage,
    RecommendForCustomer,
    utc_now,
)
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.chat import (
    FALLBACK_ANSWER,
    MAX_CITED_EVENTS,
    NO_EVENTS_ANSWER,
    NO_MORE_EVENTS_ANSWER,
    AnswerExtractor,
    ChatPiece,
    ChatPort,
    FallbackReason,
    StreamGuard,
    SurrogateJoiner,
    build_chat_request,
    chat_query,
    fallback_reason,
    validate_reply,
)

logger = logging.getLogger("recommendations.chat")

ChatMode = Literal["json", "stream"]
StartOutcome = Literal["ok", "unauthenticated", "denied", "unavailable", "rate_limited"]
TurnOutcome = Literal["grounded", "fallback", "fixed", "rate_limited", "refused", "cancelled"]


@dataclass(frozen=True)
class ChatToken:
    """Answer text that passed the stream guard; joined, the tokens of a grounded turn are its
    answer."""

    text: str = field(repr=False)


@dataclass(frozen=True)
class ChatReplace:
    """The fallback text: it replaces everything sent before it."""

    text: str


@dataclass(frozen=True)
class ChatDone:
    """The end of a turn. `answer` is what the customer is left with: the validated reply, a fixed
    answer or the fallback text; the JSON mode answers with it, never with released text alone.
    `events` come from the catalog copy: the cited ones, or the first 3 of the page."""

    answer: str = field(repr=False)
    events: tuple[EventInfo, ...]
    degraded: bool
    fallback_reason: FallbackReason | None
    has_more: bool
    generated_at: datetime


ChatEvent = ChatToken | ChatReplace | ChatDone


class EventNotSent(Exception):
    """Thrown into a turn's events by a consumer that could not send the event it was given (a
    frame that cannot be built), never for a client that left: the turn then ends with the
    `unavailable` fallback. The consumer logs why."""


@dataclass(frozen=True)
class ChatStart:
    """What was decided before a response starts. `events` is set only for `ok`."""

    outcome: StartOutcome
    retry_after: int = 0
    events: Generator[ChatEvent, None, None] | None = None


@dataclass(frozen=True)
class _Turn:
    request_id: str | None
    mode: ChatMode
    message: str = field(repr=False)
    history: tuple[str, ...] = field(repr=False)
    page: EventPage
    now: datetime
    started: float  # monotonic, when the turn began
    deadline: float  # monotonic, after which the chat port stops reading


@dataclass
class _Stats:
    """What the turn's log line reports. Counts and times only, never text."""

    outcome: TurnOutcome = "cancelled"
    reason: str = "-"
    returned: int = 0
    has_more: bool = False
    first_text: float | None = None
    model_ms: float | None = None


@dataclass
class _Released:
    """The incremental decoding of one reply: the extractor, the guard, and whether the guard was
    told the answer string closed."""

    extractor: AnswerExtractor = field(default_factory=AnswerExtractor)
    guard: StreamGuard = field(default_factory=StreamGuard)
    finished: bool = False

    def feed(self, text: str) -> str:
        """The text that may be sent after this piece of the reply."""
        if not text:
            return ""
        delta = self.extractor.feed(text)
        released = self.guard.feed(delta) if delta else ""
        if self.extractor.done and not self.finished:
            self.finished = True
            released += self.guard.finish()
        return released

    @property
    def stopped(self) -> bool:
        return self.extractor.error is not None or self.guard.violation is not None


def _close(pieces: Generator[ChatPiece, None, None]) -> None:
    """Closes the chat port's generator, and with it the upstream connection. A port whose close
    raises is trouble with the model, never an exception out of the turn (a guard stop, a client
    that left): only the exception's type is logged, as for a port that raises while it streams."""
    try:
        pieces.close()
    except Exception as error:  # noqa: BLE001 - trouble with the model is never a 5xx
        logger.warning("chat provider error: %s", type(error).__name__)


class AnswerChat:
    def __init__(
        self,
        *,
        identity: IdentityPort,
        recommend: RecommendForCustomer,
        chat: ChatPort,
        limiter: ChatRateLimiter,
        page_size: int,
        max_tokens: int,
        timeout_seconds: float,
        max_concurrent: int,
        clock: Clock = utc_now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._identity = identity
        self._recommend = recommend
        self._chat = chat
        self._limiter = limiter
        self._page_size = page_size
        self._max_tokens = max_tokens
        self._timeout = timeout_seconds
        # Process-wide: the instance is built once, at startup. Acquired without blocking.
        self._slots = threading.BoundedSemaphore(max_concurrent)
        self._clock = clock
        self._monotonic = monotonic

    def __call__(
        self,
        access_token: str,
        request_id: str | None,
        message: str,
        history: Sequence[str] = (),
        shown_event_ids: Collection[str] = (),
        mode: ChatMode = "json",
    ) -> ChatStart:
        """Everything decided before the response starts (see the module docstring). The whole
        turn's deadline starts here: the chat port stops reading `timeout_seconds` after it."""
        started = self._monotonic()
        customer_id, failure = authenticate(self._identity, access_token, request_id)
        if customer_id is None:
            outcome = failure or "unavailable"
            self._log_before(request_id, mode, "refused", outcome, started)
            return ChatStart(outcome)
        decision = self._limiter.check(customer_id)
        if not decision.allowed:
            self._log_before(request_id, mode, "rate_limited", "-", started)
            return ChatStart("rate_limited", retry_after=decision.retry_after)
        earlier = tuple(history)

        def query(vocabulary: frozenset[str]) -> str:
            return chat_query(message, earlier, vocabulary)

        page = self._recommend.retrieve_page(
            customer_id, query, shown_event_ids, request_id, self._page_size
        )
        if page.outcome != "ok":
            self._log_before(request_id, mode, "refused", "catalog_unavailable", started)
            return ChatStart("unavailable")
        turn = _Turn(
            request_id=request_id,
            mode=mode,
            message=message,
            history=earlier,
            page=page,
            now=self._clock(),
            started=started,
            deadline=started + self._timeout,
        )
        return ChatStart("ok", events=self._run(turn))

    # --- The turn, as events --------------------------------------------------------------

    def _run(self, turn: _Turn) -> Generator[ChatEvent, None, None]:
        stats = _Stats()
        try:
            with contextlib.closing(self._answer(turn, stats)) as events:
                try:
                    for event in events:
                        if isinstance(event, ChatToken) and stats.first_text is None:
                            stats.first_text = self._monotonic()
                        yield event
                    return
                except EventNotSent:
                    pass  # the consumer logged why
                except Exception as error:  # noqa: BLE001 - never a 5xx, never a stream cut short
                    # Only the type: an exception message could quote the reply or the request.
                    logger.warning("chat error: %s", type(error).__name__)
            # The turn's own events are closed (the upstream, the slot); the fallback answers.
            yield from self._fallback(turn, stats, "unavailable")
        finally:
            self._log_turn(turn, stats)

    def _answer(self, turn: _Turn, stats: _Stats) -> Generator[ChatEvent, None, None]:
        page = turn.page
        if not page.events:
            text = NO_MORE_EVENTS_ANSWER if page.already_shown else NO_EVENTS_ANSWER
            stats.outcome, stats.reason = "fixed", "no_more" if page.already_shown else "no_events"
            yield ChatToken(text)
            yield self._done(stats, text, (), None, has_more=False)
            return
        if not self._chat.enabled:
            yield from self._fallback(turn, stats, "disabled")
            return
        if not self._slots.acquire(blocking=False):
            yield from self._fallback(turn, stats, "busy")
            return
        try:
            reason = yield from self._generate(turn, stats)
            if reason is not None:
                yield from self._fallback(turn, stats, reason)
        finally:
            self._slots.release()

    def _generate(
        self, turn: _Turn, stats: _Stats
    ) -> Generator[ChatEvent, None, FallbackReason | None]:
        """Call the model, send what the guard releases, and end with the grounded `done`; or
        return why the fallback must replace it."""
        page = turn.page
        called = self._monotonic()
        pieces: Generator[ChatPiece, None, None] | None = None
        try:
            request = build_chat_request(
                now=turn.now,
                events=page.events,
                history=turn.history,
                message=turn.message,
                max_tokens=self._max_tokens,
                deadline=turn.deadline,
            )
            reply = _Released()
            raw: list[str] = []
            last = None
            # The port's text enters here, once: what the stream sends and what the final
            # validation reads are the same text (a surrogate pair cut between pieces rejoined).
            joiner = SurrogateJoiner()
            pieces = self._chat.stream(request)
            for piece in pieces:
                text = joiner.feed(piece.text)
                if piece.failure is not None or piece.stop is not None:
                    text += joiner.end()
                raw.append(text)
                released = reply.feed(text)
                if released:
                    yield ChatToken(released)
                if reply.stopped:
                    return "invalid_output"  # a guard stop: the upstream is closed below
                if piece.failure is not None or piece.stop is not None:
                    last = piece
                    break
            _close(pieces)
            stats.model_ms = (self._monotonic() - called) * 1000
            if last is None:
                return "unavailable"  # the port ended without its last piece
            if last.failure is not None:
                return fallback_reason(last.failure)
            check = validate_reply("".join(raw), request.refs)
            if not check.ok:
                return "invalid_output"
            rest = reply.guard.unsent(check.answer)
            if rest is None:
                return "invalid_output"  # what was shown is not what was validated
            if rest:
                yield ChatToken(rest)
            by_ref = dict(zip(request.refs, page.events, strict=True))
            cards = tuple(by_ref[ref] for ref in check.cited)
        except Exception as error:  # noqa: BLE001 - trouble with the model is never a 5xx
            # Only the type: an exception message could quote the reply or the request.
            logger.warning("chat provider error: %s", type(error).__name__)
            return "unavailable"
        finally:
            if pieces is not None:
                _close(pieces)  # closes the upstream connection; a no-op once it ended
            if stats.model_ms is None:
                stats.model_ms = (self._monotonic() - called) * 1000
        stats.outcome = "grounded"
        yield self._done(stats, check.answer, cards, None, has_more=page.remaining > len(cards))
        return None

    def _fallback(
        self, turn: _Turn, stats: _Stats, reason: FallbackReason
    ) -> Generator[ChatEvent, None, None]:
        """The fixed answer with the first 3 events of the page, replacing whatever was sent."""
        cards = turn.page.events[:MAX_CITED_EVENTS]
        stats.outcome, stats.reason = "fallback", reason
        yield ChatReplace(FALLBACK_ANSWER)
        yield self._done(
            stats, FALLBACK_ANSWER, cards, reason, has_more=turn.page.remaining > len(cards)
        )

    def _done(
        self,
        stats: _Stats,
        answer: str,
        events: tuple[EventInfo, ...],
        reason: FallbackReason | None,
        *,
        has_more: bool,
    ) -> ChatDone:
        stats.returned, stats.has_more = len(events), has_more
        return ChatDone(
            answer=answer,
            events=events,
            degraded=reason is not None,
            fallback_reason=reason,
            has_more=has_more,
            generated_at=self._clock(),
        )

    # --- The log line: counts and times, never text ------------------------------------------

    def _log_before(
        self,
        request_id: str | None,
        mode: ChatMode,
        outcome: TurnOutcome,
        reason: str,
        started: float,
    ) -> None:
        logger.info(
            "chat request_id=%s mode=%s outcome=%s reason=%s page=0 returned=0 has_more=false "
            "first_text_ms=- model_ms=- total_ms=%.0f",
            request_id or "-",
            mode,
            outcome,
            reason,
            (self._monotonic() - started) * 1000,
        )

    def _log_turn(self, turn: _Turn, stats: _Stats) -> None:
        def ms(moment: float | None) -> str:
            return "-" if moment is None else f"{(moment - turn.started) * 1000:.0f}"

        logger.info(
            "chat request_id=%s mode=%s outcome=%s reason=%s page=%d returned=%d has_more=%s "
            "first_text_ms=%s model_ms=%s total_ms=%s",
            turn.request_id or "-",
            turn.mode,
            stats.outcome,
            stats.reason,
            len(turn.page.events),
            stats.returned,
            "true" if stats.has_more else "false",
            ms(stats.first_text),
            "-" if stats.model_ms is None else f"{stats.model_ms:.0f}",
            ms(self._monotonic()),
        )
