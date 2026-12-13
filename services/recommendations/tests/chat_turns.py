"""Helpers for the chat-turn tests (`test_chat_use_case.py`, `test_chat_route.py`): a scripted fake
`ChatPort`, reply builders, and a world of the in-memory fakes of `fakes.py` wired into
`AnswerChat` and the routes. No network, no database, no model.
"""

import json
import threading
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from fakes import (
    FakeCache,
    FakeCatalog,
    FakeClock,
    FakeEmbedding,
    FakeEmbeddingStore,
    FakeIdentity,
    FakePreferences,
    FakeSignals,
    make_event,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from recommendations_service.application.chat import AnswerChat, ChatStart
from recommendations_service.application.preferences import ReadPreferences, SavePreferences
from recommendations_service.application.rate_limit import ChatRateLimiter
from recommendations_service.application.recommend import RecommendForCustomer
from recommendations_service.composition import Services, get_services
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.chat import (
    ChatFailure,
    ChatPiece,
    ChatPort,
    ChatRequest,
    StopReason,
)
from recommendations_service.main import create_app
from recommendations_service.settings import Settings

MODEL = "embeddinggemma:300m"


def reply(answer: str, cited: Sequence[str] = ()) -> str:
    """A reply as the model writes it: `answer` first, then the citations."""
    return json.dumps({"answer": answer, "cited_event_ids": list(cited)}, ensure_ascii=False)


def chunks(text: str, size: int = 7) -> list[str]:
    """The reply cut into pieces of `size` characters, as a stream delivers it."""
    return [text[i : i + size] for i in range(0, len(text), size)]


class FakeChat:
    """A chat port that streams scripted pieces, then a last piece with `stop` or `failure`.

    It records each request, how many pieces it served, whether its generator was closed, and the
    threads it ran in: `threads` holds the thread of its start, of every piece and of its end or
    close, and `close_threads` the thread of each end or close alone. It keeps every generator it
    returned, so garbage collection cannot close one: `closed` counts only an explicit `close()`
    or a stream that ran to its end. `raises` is raised before the piece at `raise_at`;
    `close_raises` is raised when the generator is closed before its end (a port whose close
    fails). With `gate`, the stream signals `entered` and then waits for the gate before its first
    piece (a generation still in progress). With `pause_at`, it signals `paused` before that piece
    and waits for `resume` (a model that goes quiet in the middle of its reply); once `resume` is
    set, no stream pauses again.
    """

    def __init__(
        self,
        pieces: Sequence[str] = (),
        *,
        stop: StopReason | None = "stop",
        failure: ChatFailure | None = None,
        raises: Exception | None = None,
        raise_at: int = 0,
        gate: threading.Event | None = None,
        enabled: bool = True,
        close_raises: Exception | None = None,
        pause_at: int | None = None,
    ) -> None:
        self.pieces = list(pieces)
        self.stop = stop
        self.failure = failure
        self.raises = raises
        self.raise_at = raise_at
        self.gate = gate
        self.entered = threading.Event()
        self.enabled = enabled
        self.close_raises = close_raises
        self.pause_at = pause_at
        self.paused = threading.Event()
        self.resume = threading.Event()
        self.requests: list[ChatRequest] = []
        self.served = 0
        self.closed = 0
        self.threads: set[int] = set()
        self.close_threads: list[int] = []
        self.generators: list[Generator[ChatPiece, None, None]] = []

    @classmethod
    def answering(cls, answer: str, cited: Sequence[str] = (), **kwargs) -> "FakeChat":
        return cls(chunks(reply(answer, cited)), **kwargs)

    def stream(self, request: ChatRequest) -> Generator[ChatPiece, None, None]:
        self.requests.append(request)
        generator = self._pieces()
        self.generators.append(generator)
        return generator

    def _pieces(self) -> Generator[ChatPiece, None, None]:
        try:
            self.threads.add(threading.get_ident())
            self.entered.set()
            if self.gate is not None:
                self.gate.wait(10)
            for index, text in enumerate(self.pieces):
                if self.raises is not None and index == self.raise_at:
                    raise self.raises
                if index == self.pause_at and not self.resume.is_set():
                    self.paused.set()
                    self.resume.wait(10)
                self.threads.add(threading.get_ident())
                self.served += 1
                yield ChatPiece(text=text)
            if self.raises is not None and self.raise_at >= len(self.pieces):
                raise self.raises
            if self.failure is not None:
                yield ChatPiece(failure=self.failure)
            elif self.stop is not None:
                yield ChatPiece(stop=self.stop)
        except GeneratorExit:
            if self.close_raises is not None:
                raise self.close_raises from None
            raise
        finally:
            self.threads.add(threading.get_ident())
            self.close_threads.append(threading.get_ident())
            self.closed += 1

    @property
    def called(self) -> bool:
        return bool(self.requests)

    def payload(self, index: int = -1) -> dict:
        """The JSON user message of a request, decoded."""
        return json.loads(self.requests[index].user)

    def page_names(self, index: int = -1) -> list[str]:
        return [event["nombre"] for event in self.payload(index)["eventos"]]


class RecordingAnswerChat(AnswerChat):
    """The real use case, keeping every `ChatStart` it returned. A turn the code under test leaves
    open therefore stays open (with its concurrency slot) instead of being closed by the garbage
    collector, in whatever thread drops the last reference."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.starts: list[ChatStart] = []

    def __call__(self, *args: Any, **kwargs: Any) -> ChatStart:
        start = super().__call__(*args, **kwargs)
        self.starts.append(start)
        return start


@dataclass
class ChatWorld:
    """The fakes behind a chat turn. `answer_chat` is built on first use, so a test sets the port,
    the catalog and the limits first; it is then kept, like the one the app builds at startup."""

    chat: ChatPort = field(default_factory=FakeChat)
    clock: FakeClock = field(default_factory=FakeClock)
    identity: FakeIdentity = field(default_factory=FakeIdentity)
    catalog: FakeCatalog = field(default_factory=FakeCatalog)
    signals: FakeSignals = field(default_factory=FakeSignals)
    embedding: FakeEmbedding = field(default_factory=FakeEmbedding)
    store: FakeEmbeddingStore = field(default_factory=FakeEmbeddingStore)
    page_size: int = 5
    max_tokens: int = 256
    timeout: float = 10.0
    max_concurrent: int = 2
    rate_limit: int = 20
    window: int = 600
    monotonic: Callable[[], float] | None = None  # a fake shared with an adapter; None: real
    preferences: FakePreferences = field(init=False)
    cache: FakeCache = field(init=False)

    def __post_init__(self) -> None:
        self.preferences = FakePreferences(self.clock)
        self.cache = FakeCache(self.clock)

    @cached_property
    def recommend(self) -> RecommendForCustomer:
        return RecommendForCustomer(
            identity=self.identity,
            catalog=self.catalog,
            signals=self.signals,
            preferences=self.preferences,
            embeddings=self.embedding,
            embedding_store=self.store,
            cache=self.cache,
            model=MODEL,
            clock=self.clock,
        )

    @cached_property
    def answer_chat(self) -> "RecordingAnswerChat":
        extra = {} if self.monotonic is None else {"monotonic": self.monotonic}
        return RecordingAnswerChat(
            identity=self.identity,
            recommend=self.recommend,
            chat=self.chat,
            limiter=ChatRateLimiter(
                self.cache, limit=self.rate_limit, window_seconds=self.window, clock=self.clock
            ),
            page_size=self.page_size,
            max_tokens=self.max_tokens,
            timeout_seconds=self.timeout,
            max_concurrent=self.max_concurrent,
            clock=self.clock,
            **extra,
        )

    def services(self) -> Services:
        return Services(
            recommend=self.recommend,
            read_preferences=ReadPreferences(identity=self.identity, store=self.preferences),
            save_preferences=SavePreferences(
                identity=self.identity, store=self.preferences, cache=self.cache
            ),
            cache=self.cache,
            chat=self.chat,
            answer_chat=self.answer_chat,
        )

    def app(self, **settings: object) -> FastAPI:
        app = create_app(Settings(chat_enabled=True, **settings))  # type: ignore[arg-type]
        app.dependency_overrides[get_services] = self.services
        return app

    def client(self, **settings: object) -> TestClient:
        return TestClient(self.app(**settings))

    def nothing_retrieved(self) -> bool:
        return (
            self.catalog.list_calls == []
            and self.signals.purchase_calls == []
            and self.signals.popularity_calls == []
            and self.embedding.calls == []
        )


def jazz_catalog(count: int = 8) -> list[EventInfo]:
    """Upcoming jazz nights, then a football match and a theatre play, all distinct."""
    events = [
        make_event(n, f"Noche de jazz {n}", venue=f"Club {n}", description="Jazz en vivo.", days=n)
        for n in range(1, count + 1)
    ]
    events.append(make_event(90, "Partido de fútbol", venue="Estadio", days=3))
    events.append(make_event(91, "Obra de teatro", venue="Teatro La Parra", days=4))
    return events
