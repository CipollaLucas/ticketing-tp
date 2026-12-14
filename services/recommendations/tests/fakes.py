"""In-memory fakes of the application ports, for the use-case tests. No network, no database.

Each fake records its calls, so a test can assert what was (or was not) asked of a dependency,
and can be told to fail the way its real adapter does.
"""

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from recommendations_service.application.ports import (
    CacheUnavailable,
    CatalogResult,
    DenseMatch,
    EmbeddingKey,
    EmbeddingRow,
    EventDetailResult,
    IdentityResult,
    Outcome,
    PopularityResult,
    PreferenceRecord,
    PreferenceSaveResult,
    PreferencesUnavailable,
    PurchasesResult,
)
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.embedding import EmbeddingKind, EmbeddingResult, Reason
from recommendations_service.domain.profile import Purchase

DIMENSIONS = 768
CUSTOMER = "11111111-1111-4111-8111-111111111111"
OTHER_CUSTOMER = "44444444-4444-4444-8444-444444444444"
OWNER = "33333333-3333-4333-8333-333333333333"
TOKEN = "customer-token-abc"
OTHER_TOKEN = "other-customer-token"
ORGANIZER_TOKEN = "organizer-token"
REQUEST_ID = "req-u9"
START = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, now: datetime = START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeCache:
    """A string cache with TTLs on the shared clock. `fail = True` makes every call raise."""

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self.entries: dict[str, tuple[str, datetime]] = {}
        self.ttls: dict[str, int] = {}
        self.counter_ttls_ms: dict[str, int] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail = False

    def _check(self, op: str, key: str) -> None:
        self.calls.append((op, key))
        if self.fail:
            raise CacheUnavailable

    def get(self, key: str) -> str | None:
        self._check("get", key)
        entry = self.entries.get(key)
        if entry is None or entry[1] <= self._clock():
            return None
        return entry[0]

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._check("set", key)
        self.entries[key] = (value, self._clock() + timedelta(seconds=ttl_seconds))
        self.ttls[key] = ttl_seconds

    def delete(self, key: str) -> None:
        self._check("delete", key)
        self.entries.pop(key, None)

    def increment(self, key: str, ttl_ms: int) -> int:
        """INCR then PEXPIRE, as Redis runs them in one MULTI: a counter that expired restarts."""
        self._check("increment", key)
        entry = self.entries.get(key)
        count = 1 if entry is None or entry[1] <= self._clock() else int(entry[0]) + 1
        self.entries[key] = (str(count), self._clock() + timedelta(milliseconds=ttl_ms))
        self.counter_ttls_ms[key] = ttl_ms
        return count

    def expires_at(self, key: str) -> datetime:
        return self.entries[key][1]

    def ops(self, op: str) -> list[str]:
        return [key for name, key in self.calls if name == op]


class FakeIdentity:
    def __init__(self) -> None:
        self.principals: dict[str, IdentityResult] = {
            TOKEN: IdentityResult("ok", CUSTOMER),
            OTHER_TOKEN: IdentityResult("ok", OTHER_CUSTOMER),
            ORGANIZER_TOKEN: IdentityResult("denied"),
        }
        self.down = False
        self.calls: list[tuple[str, str | None]] = []

    def introspect(self, access_token: str, request_id: str | None) -> IdentityResult:
        self.calls.append((access_token, request_id))
        if self.down:
            return IdentityResult("unavailable")
        return self.principals.get(access_token, IdentityResult("unauthenticated"))


class FakeCatalog:
    def __init__(self, events: Sequence[EventInfo] = ()) -> None:
        self.events: list[EventInfo] = list(events)
        self.details: dict[str, EventInfo] = {}
        self.outcome: Outcome = "ok"
        self.detail_outcome: Outcome | None = None
        self.list_calls: list[str | None] = []
        self.detail_calls: list[str] = []

    def list_events(self, request_id: str | None) -> CatalogResult:
        self.list_calls.append(request_id)
        if self.outcome != "ok":
            return CatalogResult(self.outcome)
        return CatalogResult("ok", tuple(self.events))

    def get_event(self, event_id: str, request_id: str | None) -> EventDetailResult:
        self.detail_calls.append(event_id)
        if self.detail_outcome is not None:
            return EventDetailResult(self.detail_outcome)
        event = self.details.get(event_id) or next(
            (e for e in self.events if e.id == event_id), None
        )
        return EventDetailResult("ok", event) if event else EventDetailResult("not_found")


class FakeSignals:
    def __init__(self) -> None:
        self.purchases: dict[str, list[Purchase]] = {}
        self.sales: dict[str, int] = {}
        self.purchases_outcome: Outcome = "ok"
        self.popularity_outcome: Outcome = "ok"
        self.purchase_calls: list[tuple[str, str | None, int]] = []
        self.popularity_calls: list[tuple[str | None, int, int]] = []

    def customer_purchases(
        self, customer_id: str, request_id: str | None, limit: int = 50
    ) -> PurchasesResult:
        self.purchase_calls.append((customer_id, request_id, limit))
        if self.purchases_outcome != "ok":
            return PurchasesResult(self.purchases_outcome)
        return PurchasesResult("ok", tuple(self.purchases.get(customer_id, [])))

    def popularity(
        self, request_id: str | None, days: int = 90, limit: int = 500
    ) -> PopularityResult:
        self.popularity_calls.append((request_id, days, limit))
        if self.popularity_outcome != "ok":
            return PopularityResult(self.popularity_outcome)
        return PopularityResult("ok", dict(self.sales))


class FakePreferences:
    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self.records: dict[str, PreferenceRecord] = {}
        self.fail = False
        self.saves: list[str] = []

    def get(self, customer_id: str) -> PreferenceRecord | None:
        if self.fail:
            raise PreferencesUnavailable
        return self.records.get(customer_id)

    def save(self, customer_id: str, text: str) -> PreferenceSaveResult:
        if self.fail:
            raise PreferencesUnavailable
        self.saves.append(customer_id)
        if len(text) > 500:
            return PreferenceSaveResult("too_long")
        self.records[customer_id] = PreferenceRecord(text, self._clock())
        return PreferenceSaveResult("saved", self._clock())


# --- Embeddings ---------------------------------------------------------------------------

# A toy semantic space: synonyms share a dimension, so "saxofón" is near "jazz" with no
# word in common, which a lexical signal cannot see.
TOPICS: dict[str, int] = {
    "jazz": 0,
    "saxofon": 0,
    "saxophone": 0,
    "trompeta": 0,
    "blues": 0,
    "football": 1,
    "futbol": 1,
    "partido": 1,
    "match": 1,
    "comedy": 2,
    "stand": 2,
    "humor": 2,
    "opera": 3,
    "lirica": 3,
    "teatro": 4,
    "theatre": 4,
}
_WORDS = re.compile(r"[a-z]+")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def toy_vector(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    for word in _WORDS.findall(_fold(text)):
        if word in TOPICS:
            vector[TOPICS[word]] += 1.0
    vector[DIMENSIONS - 1] = 0.05  # never a zero vector
    return vector


class FakeEmbedding:
    """Embeds with `toy_vector`. `reason` makes every call unavailable with that reason."""

    def __init__(self) -> None:
        self.reason: Reason | None = None
        self.fail_from_call: int | None = None  # 1-based: that call and later ones time out
        self.calls: list[tuple[list[str], EmbeddingKind]] = []

    @property
    def enabled(self) -> bool:
        """Like the adapters: only a provider switched off by configuration is not enabled."""
        return self.reason != "disabled"

    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        self.calls.append((list(texts), kind))
        if self.reason is not None:
            return EmbeddingResult.unavailable(self.reason)
        if self.fail_from_call is not None and len(self.calls) >= self.fail_from_call:
            return EmbeddingResult.unavailable("timeout")
        return EmbeddingResult.ok([toy_vector(t) for t in texts])

    def texts(self, kind: EmbeddingKind | None = None) -> list[str]:
        return [t for texts, k in self.calls if kind in (None, k) for t in texts]

    def non_empty_calls(self) -> list[tuple[list[str], EmbeddingKind]]:
        return [call for call in self.calls if call[0]]


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return float("nan")
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)


@dataclass
class FakeEmbeddingStore:
    """Keyed by (model, event_id, content_sha256), like `event_embeddings`.

    `errors` maps a method name to the exception it raises, as the PostgreSQL store does with
    ValueError or an SQLAlchemy error.
    """

    rows: dict[tuple[str, EmbeddingKey], list[float]] = field(default_factory=dict)
    errors: dict[str, Exception] = field(default_factory=dict)
    calls: list[tuple[str, int]] = field(default_factory=list)
    rank_limits: list[int] = field(default_factory=list)

    def _enter(self, name: str, size: int) -> None:
        self.calls.append((name, size))
        if name in self.errors:
            raise self.errors[name]

    def existing_keys(self, model: str, keys: Sequence[EmbeddingKey]) -> frozenset[EmbeddingKey]:
        self._enter("existing_keys", len(keys))
        return frozenset(k for k in keys if (model, k) in self.rows)

    def vectors(
        self, model: str, keys: Sequence[EmbeddingKey]
    ) -> Mapping[EmbeddingKey, list[float]]:
        self._enter("vectors", len(keys))
        return {k: self.rows[(model, k)] for k in keys if (model, k) in self.rows}

    def insert(self, model: str, rows: Sequence[EmbeddingRow]) -> int:
        self._enter("insert", len(rows))
        new = 0
        for row in rows:
            if (model, row.key) not in self.rows:
                self.rows[(model, row.key)] = list(row.vector)
                new += 1
        return new

    def rank(
        self, model: str, query: Sequence[float], keys: Sequence[EmbeddingKey], limit: int
    ) -> tuple[DenseMatch, ...]:
        self._enter("rank", len(keys))
        self.rank_limits.append(limit)
        scored = []
        for key in keys:
            vector = self.rows.get((model, key))
            if vector is None:
                continue
            score = _cosine(query, vector)
            if not math.isnan(score):
                scored.append(DenseMatch(key.event_id, score))
        scored.sort(key=lambda m: (-m.score, m.event_id))
        return tuple(scored[:limit])


# --- Data builders --------------------------------------------------------------------------


def event_id(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def make_event(
    n: int,
    name: str,
    *,
    venue: str = "Sala Uno",
    description: str = "",
    days: float = 10,
    owner: str = OWNER,
    clock_start: datetime = START,
) -> EventInfo:
    start = clock_start + timedelta(days=days)
    return EventInfo(
        id=event_id(n),
        name=name,
        venue=venue,
        description=description,
        owner_id=owner,
        start_at=start,
        end_at=start + timedelta(hours=3),
    )


def purchase(event: EventInfo | str, tickets: int = 1, days_ago: float = 5) -> Purchase:
    ident = event if isinstance(event, str) else event.id
    return Purchase(ident, tickets, START - timedelta(days=days_ago))
