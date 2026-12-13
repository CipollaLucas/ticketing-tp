"""Composition root (design D1, D11): the adapters and the store built from `Settings`.

Nothing here connects: the SQLAlchemy engine opens connections on first use, the Redis client
too, and the HTTP adapters open one per call. So building the services needs no database, no
cache and no network, and `/health` stays dependency free (`/ready` is the check that probes). A misconfiguration (an unknown embedding
provider) raises `ValueError` here, which stops the app at startup.

Tests replace `get_services` through `app.dependency_overrides`.
"""

import threading
from dataclasses import dataclass, field
from typing import Literal

import sqlalchemy as sa
from fastapi import Request
from sqlalchemy.engine import Engine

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
from recommendations_service.application.ports import CachePort
from recommendations_service.application.preferences import ReadPreferences, SavePreferences
from recommendations_service.application.recommend import RecommendForCustomer
from recommendations_service.settings import Settings

_build_lock = threading.Lock()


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
    except ValueError:
        engine.dispose()
        raise
    return Services(
        recommend=RecommendForCustomer(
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
        ),
        read_preferences=ReadPreferences(identity=identity, store=preferences),
        save_preferences=SavePreferences(identity=identity, store=preferences, cache=cache),
        cache=cache,
        engine=engine,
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
