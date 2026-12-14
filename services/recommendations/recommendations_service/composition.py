"""Composition root (design D1, D11): the adapters and the store built from `Settings`.

Nothing here connects: the SQLAlchemy engine opens connections on first use, the Redis client
too, and the HTTP adapters open one per call. So building the services needs no database, no
cache and no network, and `/health` stays dependency free (`/ready` is the check that probes). A misconfiguration (an unknown embedding
provider, a chat base URL that is not http(s)) raises `ValueError` here, which stops the app at
startup; settings out of range already stopped it when `Settings` was read.

Tests replace `get_services` through `app.dependency_overrides`.
"""

import logging
import os
import threading
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

import httpx
import sqlalchemy as sa
from fastapi import Request
from sqlalchemy.engine import Engine

from recommendations_service.adapters.chat_ollama import DisabledChat, OllamaChat
from recommendations_service.adapters.chat_openai_compat import OpenAiCompatChat
from recommendations_service.adapters.embedding import build_embedding_port
from recommendations_service.adapters.events_http import HttpCatalog
from recommendations_service.adapters.identity_http import HttpIdentity
from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.adapters.pg_store import (
    PgEmbeddingStore,
    PgPreferencesStore,
    database_reachable,
)
from recommendations_service.adapters.redis_cache import RedisCache
from recommendations_service.adapters.ticketing_http import HttpPurchaseSignals
from recommendations_service.application.chat import AnswerChat
from recommendations_service.application.ports import CachePort, IdentityPort
from recommendations_service.application.preferences import ReadPreferences, SavePreferences
from recommendations_service.application.rate_limit import ChatRateLimiter
from recommendations_service.application.recommend import RecommendForCustomer
from recommendations_service.domain.chat import ChatPort
from recommendations_service.settings import Settings

_build_lock = threading.Lock()

# The chat lines (the start line here, one line per turn later) are operational records, emitted
# at INFO like the audit line of `http_audit`. They never hold a message, an answer or a key.
chat_logger = logging.getLogger("recommendations.chat")
chat_logger.setLevel(logging.INFO)
if not chat_logger.handlers:
    chat_logger.addHandler(logging.StreamHandler())


@dataclass(frozen=True)
class Services:
    """What the routes call, and the cache they were built with.

    `distributed_cache` is derived from that cache, not a flag kept in step by hand: it is False
    for the null cache, and the routes then report `X-Recommendations-Cache: BYPASS`, because no
    list is ever stored."""

    recommend: RecommendForCustomer
    read_preferences: ReadPreferences
    save_preferences: SavePreferences
    cache: CachePort = field(default_factory=NullCache)
    engine: Engine | None = None
    chat: ChatPort = field(default_factory=DisabledChat)
    # The chat turn: built once, because its concurrency cap and its in-process message counter
    # are process-wide. None only in tests that never call the chat route.
    answer_chat: AnswerChat | None = None

    @property
    def distributed_cache(self) -> bool:
        return not isinstance(self.cache, NullCache)

    def database_ready(self) -> bool:
        """PostgreSQL answers a cheap `SELECT 1` within a short timeout (`/ready`)."""
        return self.engine is not None and database_reachable(self.engine)

    def cache_state(self) -> Literal["disabled", "ok", "unavailable"]:
        """Informational for `/ready`: the cache is optional and never makes it fail."""
        if not self.distributed_cache:
            return "disabled"
        if isinstance(self.cache, RedisCache) and self.cache.ping():
            return "ok"
        return "unavailable"

    def close(self) -> None:
        if self.engine is not None:
            self.engine.dispose()
        if isinstance(self.cache, RedisCache):
            self.cache.close()


def build_cache(settings: Settings) -> CachePort:
    """Redis when `redis_url` is set, else the null cache. A malformed URL stops the app at
    startup (`ValueError`, without the URL in its message)."""
    if not settings.redis_url:
        return NullCache()
    return RedisCache.from_url(settings.redis_url, settings.redis_socket_timeout)


def build_engine(settings: Settings) -> Engine:
    """The database engine. It connects on first use, never here."""
    return sa.create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
    )


def build_catalog(settings: Settings) -> HttpCatalog:
    """The Events catalog client; shared with the reindex warm-up (`reindex.py`)."""
    return HttpCatalog(settings.events_service_url, settings.upstream_timeout_seconds)


def _base_url_host(url: str) -> str:
    """The host of `CHAT_BASE_URL`, for the start log. Anything but an http(s) URL with a host
    stops the app; the error never repeats the URL, which may hold credentials."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port  # raises on a port that is not a number
        httpx.URL(url)
    except (ValueError, httpx.InvalidURL):
        host = None
    else:
        if parts.scheme not in ("http", "https"):
            host = None
    if not host:
        raise ValueError("CHAT_BASE_URL must be an http(s) URL with a host")
    return host


def build_chat_port(settings: Settings) -> ChatPort:
    """The chat provider of `stage-ii-event-chat` design D3, D4 and D13. Nothing connects here.
    The start line names the provider, the model and the base URL's host, never the URL itself or
    a key."""
    if settings.chat_provider == "disabled":
        chat_logger.info("chat provider=disabled")
        return DisabledChat()
    host = _base_url_host(settings.chat_base_url)
    if settings.chat_provider == "ollama":
        chat_logger.info(
            "chat provider=ollama model=%s base_url_host=%s", settings.chat_model, host
        )
        return OllamaChat(
            settings.chat_base_url,
            settings.chat_model,
            keep_alive=settings.chat_keep_alive,
            num_ctx=settings.chat_num_ctx,
        )
    if settings.chat_provider == "openai_compat":
        api_key = settings.chat_api_key.get_secret_value()
        chat_logger.info(
            "chat provider=openai_compat model=%s base_url_host=%s api_key_set=%s",
            settings.chat_model,
            host,
            "true" if api_key else "false",
        )
        return OpenAiCompatChat(
            settings.chat_base_url,
            settings.chat_model,
            api_key=api_key,
            json_schema=settings.chat_json_schema,
        )
    raise ValueError("CHAT_PROVIDER must be ollama, openai_compat or disabled")


def _web_concurrency() -> int:
    try:
        return int(os.environ.get("WEB_CONCURRENCY", "1"))
    except ValueError:
        return 1


def build_answer_chat(
    settings: Settings,
    *,
    identity: IdentityPort,
    recommend: RecommendForCustomer,
    chat: ChatPort,
    cache: CachePort,
) -> AnswerChat:
    """The chat use case of `stage-ii-event-chat` design D1, with its limits (D10, D13)."""
    workers = _web_concurrency()
    if settings.chat_enabled and workers > 1:
        # Each process keeps its own counter while Redis is down (design D10).
        chat_logger.warning(
            "chat rate limit: %d worker processes, so while Redis is down the in-process "
            "counters allow up to %d times CHAT_RATE_LIMIT",
            workers,
            workers,
        )
    return AnswerChat(
        identity=identity,
        recommend=recommend,
        chat=chat,
        limiter=ChatRateLimiter(
            cache,
            limit=settings.chat_rate_limit,
            window_seconds=settings.chat_rate_window_seconds,
        ),
        page_size=settings.chat_page_size,
        max_tokens=settings.chat_max_tokens,
        timeout_seconds=settings.chat_timeout_seconds,
        max_concurrent=settings.chat_max_concurrent,
    )


def build_services(settings: Settings) -> Services:
    engine = build_engine(settings)
    preferences = PgPreferencesStore(engine)
    identity = HttpIdentity(
        settings.identity_service_url,
        settings.identity_service_token,
        settings.upstream_timeout_seconds,
    )
    try:
        embeddings = build_embedding_port(settings)
        cache = build_cache(settings)
        chat = build_chat_port(settings)
    except ValueError:
        engine.dispose()
        raise
    recommend = RecommendForCustomer(
        identity=identity,
        catalog=build_catalog(settings),
        signals=HttpPurchaseSignals(
            settings.ticketing_service_url,
            settings.recommendations_internal_token,
            settings.upstream_timeout_seconds,
        ),
        preferences=preferences,
        embeddings=embeddings,
        embedding_store=PgEmbeddingStore(engine),
        cache=cache,
        model=settings.embedding_model,
    )
    return Services(
        recommend=recommend,
        read_preferences=ReadPreferences(identity=identity, store=preferences),
        save_preferences=SavePreferences(identity=identity, store=preferences, cache=cache),
        cache=cache,
        engine=engine,
        chat=chat,
        answer_chat=build_answer_chat(
            settings, identity=identity, recommend=recommend, chat=chat, cache=cache
        ),
    )


def ensure_services(app_state, settings: Settings) -> Services:
    """The app's services, built once (at startup, or on first use if the lifespan did not run)."""
    with _build_lock:
        services = getattr(app_state, "services", None)
        if services is None:
            services = build_services(settings)
            app_state.services = services
        return services  # type: ignore[no-any-return]


def get_services(request: Request) -> Services:
    """The FastAPI dependency of every route; override it in tests."""
    return ensure_services(request.app.state, request.app.state.settings)
