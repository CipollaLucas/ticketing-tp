"""recommend_for_customer (design D2, D4, D5, D9): the ports and the pure domain, nothing else.

One request:
1. the limit (1 to 20) and Identity; any failure there computes nothing;
2. the customer's purchases from Ticketing, fresh on every request, and their preferences;
3. the catalog copy and the popularity figures, from the cache or from their owners;
4. the ranking of the domain.

A remote or store failure never raises out of here. Identity fails closed; a missing catalog
with no copy is `unavailable` (503, no invented events); every other failure degrades its signal
and the result says which.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Literal

from recommendations_service.application.auth import authenticate
from recommendations_service.application.cache import (
    CATALOG_KEY,
    CATALOG_TTL_SECONDS,
    EVENT_TTL_SECONDS,
    LIST_TTL_SECONDS,
    POPULARITY_KEY,
    POPULARITY_TTL_SECONDS,
    QUERY_EMBEDDING_TTL_SECONDS,
    CacheStatus,
    RequestCache,
    event_key,
    list_key,
    query_embedding_key,
)
from recommendations_service.application.codec import (
    CacheValueError,
    canonical,
    catalog_digest,
    catalog_from_json,
    catalog_to_json,
    digest,
    event_from_json,
    event_to_json,
    loads,
    popularity_digest,
    popularity_from_json,
    popularity_to_json,
    purchases_digest_input,
    recommendation_from_json,
    recommendation_to_json,
    vector_from_json,
    vector_to_json,
)
from recommendations_service.application.embedding_keys import content_sha256, event_document
from recommendations_service.application.ports import (
    CachePort,
    CatalogPort,
    EmbeddingKey,
    EmbeddingRow,
    EmbeddingStorePort,
    IdentityPort,
    PreferenceRecord,
    PreferencesStorePort,
    PreferencesUnavailable,
    PurchaseSignalsClientPort,
)
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.embedding import (
    DOCUMENT,
    MAX_BATCH_SIZE,
    QUERY,
    EmbeddingPort,
    EmbeddingResult,
)
from recommendations_service.domain.profile import Purchase, purchase_weights, weighted_centroid
from recommendations_service.domain.ranking import (
    DenseSignal,
    Recommendation,
    Strategy,
    eligible_candidates,
    recommend,
)

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 10
MAX_LIMIT = 20
PURCHASES_LIMIT = 50  # within Ticketing's 1..200 (design D3)
POPULARITY_DAYS = 90
POPULARITY_LIMIT = 500
# Bump when a change to the ranking (domain/) or to the cached list format must drop every list.
ALGORITHM_VERSION = "rec-v1-rrf-mmr"

SignalStatus = Literal["ok", "unavailable"]
SemanticStatus = Literal["ok", "unavailable", "disabled"]
RecommendOutcome = Literal["ok", "invalid_limit", "unauthenticated", "denied", "unavailable"]
Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Signals:
    """What took part in the ranking. `disabled` is the provider switched off by configuration."""

    semantic: SemanticStatus = "ok"
    lexical: SignalStatus = "ok"
    history: SignalStatus = "ok"
    popularity: SignalStatus = "ok"
    preferences: SignalStatus = "ok"

    def _values(self) -> tuple[str, ...]:
        return (self.semantic, self.lexical, self.history, self.popularity, self.preferences)

    @property
    def degraded(self) -> bool:
        return any(value != "ok" for value in self._values())


@dataclass(frozen=True)
class RecommendationResult:
    """The outcome, and for `ok` the items of the domain with what the response must report."""

    outcome: RecommendOutcome
    items: tuple[Recommendation, ...] = ()
    strategy: Strategy | None = None
    signals: Signals | None = None
    generated_at: datetime | None = None
    cache: CacheStatus | None = None

    @property
    def degraded(self) -> bool:
        return self.signals is not None and self.signals.degraded


@dataclass(frozen=True)
class _Copy:
    """A catalog copy or popularity figures, with the sha256 that enters the fingerprint."""

    sha256: str
    events: tuple[EventInfo, ...] = ()
    sales: Mapping[str, int] | None = None


class _StoreFailed(Exception):
    """The embedding store failed; the semantic signal is unavailable for this request."""


def _store_call[T](call: Callable[[], T]) -> T:
    """Run one embedding-store call. Its contract raises ValueError or an SQLAlchemy error;
    this layer does not import SQLAlchemy, so any exception from the call means "store
    unavailable". Only the exception type is logged: never its message or parameters."""
    try:
        return call()
    except Exception as error:  # noqa: BLE001 - see the docstring
        logger.warning("embedding store unavailable: %s", type(error).__name__)
        raise _StoreFailed from None


def _semantic_status(result: EmbeddingResult) -> SemanticStatus:
    return "disabled" if result.reason == "disabled" else "unavailable"


class RecommendForCustomer:
    def __init__(
        self,
        *,
        identity: IdentityPort,
        catalog: CatalogPort,
        signals: PurchaseSignalsClientPort,
        preferences: PreferencesStorePort,
        embeddings: EmbeddingPort,
        embedding_store: EmbeddingStorePort,
        cache: CachePort,
        model: str,
        clock: Clock = utc_now,
    ) -> None:
        self._identity = identity
        self._catalog = catalog
        self._signals = signals
        self._preferences = preferences
        self._embeddings = embeddings
        self._store = embedding_store
        self._cache = cache
        self._model = model
        self._clock = clock

    def __call__(
        self, access_token: str, request_id: str | None, limit: int = DEFAULT_LIMIT
    ) -> RecommendationResult:
        if not 1 <= limit <= MAX_LIMIT:
            return RecommendationResult("invalid_limit")
        customer_id, failure = authenticate(self._identity, access_token, request_id)
        if customer_id is None:
            return RecommendationResult(failure or "unavailable")

        now = self._clock()
        cache = RequestCache(self._cache)
        purchases = self._purchases(customer_id, request_id)
        record, preferences_status = self._read_preferences(customer_id)
        catalog = self._catalog_copy(cache, request_id)
        if catalog is None:
            return RecommendationResult("unavailable", cache=cache.status())
        # Ticketing just failed for the purchases: do not wait on it again for the figures.
        popularity = self._popularity(cache, request_id, ask_ticketing=purchases is not None)

        # A list is cached only from complete inputs: with a signal missing the answer is
        # degraded, and a cached list could hide a recovery (design D9).
        fingerprint = None
        if purchases is not None and popularity is not None and preferences_status == "ok":
            fingerprint = self._fingerprint(
                purchases,
                record,
                catalog,
                popularity,
                limit,  # type: ignore[arg-type]
            )
            hit = self._cached_list(cache, customer_id, fingerprint, now)
            if hit is not None:
                return hit

        purchased, history_complete = self._purchased_events(
            cache, purchases or [], catalog.events, request_id, now
        )
        preference_text = record.text if record is not None and record.text.strip() else None
        dense, semantic = self._dense_signal(
            cache, catalog.events, purchases or [], purchased, preference_text, now
        )
        signals = Signals(
            semantic=semantic,
            history="ok" if purchases is not None and history_complete else "unavailable",
            popularity="ok" if popularity is not None else "unavailable",
            preferences=preferences_status,
        )
        ranking = recommend(
            events=catalog.events,
            now=now,
            limit=limit,
            purchases=purchases,
            purchased_events=purchased,
            sales=popularity.sales if popularity is not None else None,
            preference_text=preference_text,
            dense=dense,
        )
        if fingerprint is not None and not signals.degraded:
            self._store_list(
                cache, customer_id, fingerprint, ranking.items, ranking.strategy, signals, now
            )
        return RecommendationResult(
            "ok",
            items=ranking.items,
            strategy=ranking.strategy,
            signals=signals,
            generated_at=now,
            cache=cache.status(),
        )

    # --- The customer's list cache ---------------------------------------------------------

    def _fingerprint(
        self,
        purchases: Sequence[Purchase],
        record: PreferenceRecord | None,
        catalog: _Copy,
        popularity: _Copy,
        limit: int,
    ) -> str:
        """What the list was computed from; any change makes the cached one unusable."""
        return digest(
            [
                ALGORITHM_VERSION,
                self._model,
                limit,
                purchases_digest_input(purchases),
                record.updated_at.isoformat() if record is not None else None,
                catalog.sha256,
                popularity.sha256,
            ]
        )

    def _cached_list(
        self, cache: RequestCache, customer_id: str, fingerprint: str, now: datetime
    ) -> RecommendationResult | None:
        """The cached list if its fingerprint matches and no item has started; else None."""
        raw = cache.get(list_key(customer_id))
        if raw is None:
            return None
        try:
            entry = loads(raw)
            if not isinstance(entry, dict) or entry.get("fingerprint") != fingerprint:
                return None
            body = entry["body"]
            items = tuple(recommendation_from_json(i) for i in body["items"])
            strategy = body["strategy"]
            if strategy not in ("hybrid", "popularity"):
                raise CacheValueError("unknown strategy")
            generated_at = datetime.fromisoformat(body["generated_at"])
            if generated_at.utcoffset() is None:
                raise CacheValueError("a time needs a zone")
        except (CacheValueError, KeyError, TypeError, ValueError):
            return None  # a stale or corrupt entry is a miss, never an error
        if any(item.event.start_at <= now for item in items):
            return None
        return RecommendationResult(
            "ok",
            items=items,
            strategy=strategy,
            signals=Signals(),
            generated_at=generated_at,
            cache=cache.status(hit=True),
        )

    def _store_list(
        self,
        cache: RequestCache,
        customer_id: str,
        fingerprint: str,
        items: Sequence[Recommendation],
        strategy: Strategy,
        signals: Signals,
        now: datetime,
    ) -> None:
        body = {
            "items": [recommendation_to_json(i) for i in items],
            "strategy": strategy,
            "generated_at": now.isoformat(),
        }
        try:
            value = canonical({"fingerprint": fingerprint, "body": body})
        except ValueError:  # a non-finite score: nothing worth caching
            return
        cache.set(list_key(customer_id), value, LIST_TTL_SECONDS)

    # --- Inputs ---------------------------------------------------------------------------

    def _purchases(self, customer_id: str, request_id: str | None) -> list[Purchase] | None:
        """Always fresh from Ticketing: a purchase made a moment ago must be excluded."""
        result = self._signals.customer_purchases(customer_id, request_id, PURCHASES_LIMIT)
        return list(result.purchases) if result.outcome == "ok" else None

    def _read_preferences(self, customer_id: str) -> tuple[PreferenceRecord | None, SignalStatus]:
        try:
            return self._preferences.get(customer_id), "ok"
        except PreferencesUnavailable:
            logger.warning("preferences unavailable: ranking without them")
            return None, "unavailable"

    def _catalog_copy(self, cache: RequestCache, request_id: str | None) -> _Copy | None:
        """The cached copy (60 s), else the catalog from Events; None when neither exists."""
        raw = cache.get(CATALOG_KEY)
        if raw is not None:
            try:
                events, sha = catalog_from_json(raw)
                return _Copy(sha, events=events)
            except CacheValueError:
                pass
        result = self._catalog.list_events(request_id)
        if result.outcome != "ok":
            return None
        sha = catalog_digest(result.events)
        cache.set(CATALOG_KEY, catalog_to_json(result.events, sha), CATALOG_TTL_SECONDS)
        return _Copy(sha, events=result.events)

    def _popularity(
        self, cache: RequestCache, request_id: str | None, ask_ticketing: bool
    ) -> _Copy | None:
        """The cached figures (5 min), else Ticketing's; None when neither is available."""
        raw = cache.get(POPULARITY_KEY)
        if raw is not None:
            try:
                sales, sha = popularity_from_json(raw)
                return _Copy(sha, sales=sales)
            except CacheValueError:
                pass
        if not ask_ticketing:
            return None
        result = self._signals.popularity(request_id, POPULARITY_DAYS, POPULARITY_LIMIT)
        if result.outcome != "ok":
            return None
        sales = dict(result.sales)
        sha = popularity_digest(sales)
        cache.set(POPULARITY_KEY, popularity_to_json(sales, sha), POPULARITY_TTL_SECONDS)
        return _Copy(sha, sales=sales)

    def _purchased_events(
        self,
        cache: RequestCache,
        purchases: Sequence[Purchase],
        catalog: Sequence[EventInfo],
        request_id: str | None,
        now: datetime,
    ) -> tuple[dict[str, EventInfo], bool]:
        """The public detail of the latest 50 purchased events, and whether all could be read.

        From the catalog copy, else `rec:v1:event:{id}` (10 min), else Events. A 404 (deleted
        or back to draft) is skipped. After one unavailable answer Events is not asked again in
        this request, and the history is reported incomplete.
        """
        in_catalog = {e.id: e for e in catalog}
        found: dict[str, EventInfo] = {}
        complete = True
        for item, _ in purchase_weights(purchases, now):
            event_id = item.event_id
            if event_id in in_catalog:
                found[event_id] = in_catalog[event_id]
                continue
            cached = cache.get(event_key(event_id))
            if cached is not None:
                try:
                    found[event_id] = event_from_json(loads(cached))
                    continue
                except CacheValueError:
                    pass
            if not complete:
                continue
            detail = self._catalog.get_event(event_id, request_id)
            if detail.outcome == "ok" and detail.event is not None:
                found[event_id] = detail.event
                cache.set(
                    event_key(event_id), canonical(event_to_json(detail.event)), EVENT_TTL_SECONDS
                )
            elif detail.outcome != "not_found":
                complete = False
        return found, complete

    # --- The semantic signal ---------------------------------------------------------------

    def _dense_signal(
        self,
        cache: RequestCache,
        catalog: Sequence[EventInfo],
        purchases: Sequence[Purchase],
        purchased: Mapping[str, EventInfo],
        preference_text: str | None,
        now: datetime,
    ) -> tuple[DenseSignal | None, SemanticStatus]:
        """Dense scores of the candidates (design D4, D6), or None and why.

        A provider disabled by configuration turns the signal off even when vectors are
        stored: `disabled` is a rollback switch (design D5). An empty `embed` call is free:
        the disabled adapter answers `disabled`, the HTTP adapter sends nothing.
        """
        probe = self._embeddings.embed([], QUERY)
        if not probe.available and probe.reason == "disabled":
            return None, "disabled"
        if not purchased and preference_text is None:
            return None, "ok"  # no profile: nothing to compare with
        candidates = eligible_candidates(catalog, {p.event_id for p in purchases}, now)
        if not candidates:
            return None, "ok"
        try:
            return self._dense_from_store(
                cache, candidates, purchases, purchased, preference_text, now
            )
        except _StoreFailed:
            return None, "unavailable"

    def _dense_from_store(
        self,
        cache: RequestCache,
        candidates: Sequence[EventInfo],
        purchases: Sequence[Purchase],
        purchased: Mapping[str, EventInfo],
        preference_text: str | None,
        now: datetime,
    ) -> tuple[DenseSignal | None, SemanticStatus]:
        model = self._model
        documents = {e.id: event_document(e) for e in [*candidates, *purchased.values()]}
        keys = {i: EmbeddingKey(i, content_sha256(model, text)) for i, text in documents.items()}
        failed = self._embed_missing(keys, documents)
        if failed is not None:
            return None, failed
        query: list[float] | None = None
        if preference_text is not None:
            query, failed = self._query_vector(cache, preference_text)
            if failed is not None:
                return None, failed

        purchased_keys = [keys[i] for i in purchased]
        stored = (
            _store_call(lambda: self._store.vectors(model, purchased_keys))
            if purchased_keys
            else {}
        )
        history = {k.event_id: list(v) for k, v in stored.items()}
        centroid = weighted_centroid(
            (history[p.event_id], w)
            for p, w in purchase_weights(purchases, now)
            if p.event_id in history
        )
        candidate_keys = [keys[e.id] for e in candidates]
        parts: dict[str, list[float]] = {}
        for vector in (centroid, query):
            if vector is None:
                continue
            matches = _store_call(
                partial(self._store.rank, model, vector, candidate_keys, len(candidate_keys))
            )
            for match in matches:
                parts.setdefault(match.event_id, []).append(match.score)
        if not parts:
            return None, "ok"
        scores = {i: sum(values) / len(values) for i, values in parts.items()}
        # The MMR pool is the top 30 by FUSED score, not by dense score: an event that enters
        # through the lexical or popularity ranking needs its vector too, or MMR would mix dense
        # and lexical similarity inside one request. So every candidate with a vector is loaded
        # (at most 500 rows, one query).
        loaded = _store_call(lambda: self._store.vectors(model, candidate_keys))
        vectors = {**history, **{k.event_id: list(v) for k, v in loaded.items()}}
        return DenseSignal(scores=scores, vectors=vectors), "ok"

    def _embed_missing(
        self, keys: Mapping[str, EmbeddingKey], documents: Mapping[str, str]
    ) -> SemanticStatus | None:
        """Embed and store only the vectors that are missing, in batches of at most 64.

        Nothing is retried: the first failed batch stops, and what was stored stays.
        """
        model = self._model
        wanted = list(dict.fromkeys(keys.values()))
        existing = _store_call(lambda: self._store.existing_keys(model, wanted))
        texts = {keys[i]: documents[i] for i in keys}
        missing = [k for k in wanted if k not in existing]
        for start in range(0, len(missing), MAX_BATCH_SIZE):
            batch = missing[start : start + MAX_BATCH_SIZE]
            result = self._embeddings.embed([texts[k] for k in batch], DOCUMENT)
            if not result.available or len(result.vectors) != len(batch):
                logger.warning("semantic signal unavailable: %s", result.reason or "count")
                return _semantic_status(result)
            rows = [EmbeddingRow(k, v) for k, v in zip(batch, result.vectors, strict=True)]
            _store_call(partial(self._store.insert, model, rows))
        return None

    def _query_vector(
        self, cache: RequestCache, text: str
    ) -> tuple[list[float] | None, SemanticStatus | None]:
        """The preference query vector, cached 24 h under a hash of the text (never the text)."""
        key = query_embedding_key(self._model, content_sha256(self._model, text))
        cached = cache.get(key)
        if cached is not None:
            try:
                return vector_from_json(cached), None
            except CacheValueError:
                pass
        result = self._embeddings.embed([text], QUERY)
        if not result.available or len(result.vectors) != 1:
            logger.warning("semantic signal unavailable: %s", result.reason or "count")
            return None, _semantic_status(result)
        vector = list(result.vectors[0])
        cache.set(key, vector_to_json(vector), QUERY_EMBEDDING_TTL_SECONDS)
        return vector, None
