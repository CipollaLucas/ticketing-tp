"""Composition root (design D1, D11): the adapters and the store built from `Settings`.

Nothing here connects: the SQLAlchemy engine opens connections on first use, and the HTTP
adapters open one per call. So building the services needs no database, no cache and no
network, and `/health` stays dependency free. A misconfiguration (an unknown embedding
provider) raises `ValueError` here, which stops the app at startup.

Tests replace `get_services` through `app.dependency_overrides`.
"""

import threading
from dataclasses import dataclass

import sqlalchemy as sa
from fastapi import Request
from sqlalchemy.engine import Engine

from recommendations_service.adapters.embedding import build_embedding_port
from recommendations_service.adapters.events_http import HttpCatalog
from recommendations_service.adapters.identity_http import HttpIdentity
from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.adapters.pg_store import PgEmbeddingStore, PgPreferencesStore
from recommendations_service.adapters.ticketing_http import HttpPurchaseSignals
from recommendations_service.application.preferences import ReadPreferences, SavePreferences
from recommendations_service.application.recommend import RecommendForCustomer
from recommendations_service.settings import Settings

_build_lock = threading.Lock()


@dataclass(frozen=True)
class Services:
    """What the routes call. `distributed_cache` is False while the cache is the null cache:
    the routes then report `X-Recommendations-Cache: BYPASS`, because no list is ever stored."""

    recommend: RecommendForCustomer
    read_preferences: ReadPreferences
    save_preferences: SavePreferences
    distributed_cache: bool = True
    engine: Engine | None = None

    def close(self) -> None:
        if self.engine is not None:
            self.engine.dispose()


def build_engine(settings: Settings) -> Engine:
    """The database engine. It connects on first use, never here."""
    return sa.create_engine(settings.database_url, pool_pre_ping=True)


def build_catalog(settings: Settings) -> HttpCatalog:
    """The Events catalog client; shared with the reindex warm-up (`reindex.py`)."""
    return HttpCatalog(settings.events_service_url, settings.upstream_timeout_seconds)


def build_services(settings: Settings) -> Services:
    engine = build_engine(settings)
    preferences = PgPreferencesStore(engine)
    # The Redis adapter is a later task (design D9): until then there is no distributed cache.
    cache = NullCache()
    identity = HttpIdentity(
        settings.identity_service_url,
        settings.identity_service_token,
        settings.upstream_timeout_seconds,
    )
    try:
        embeddings = build_embedding_port(settings)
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
        distributed_cache=False,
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
