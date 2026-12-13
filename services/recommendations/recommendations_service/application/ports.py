"""Outbound ports to Identity, Events and Ticketing (design D2, D3), to the own store (D6) and
to the cache (D9).

Every call takes the sanitized correlation ID and never raises for a remote problem: the
outcome says what happened, so the caller can answer 401/403 or degrade a signal.

- `ok`: the remote answered and the body is usable.
- `unauthenticated`: Identity rejected the access token (invalid, expired or revoked).
- `denied`: Identity knows the account, but it is not a customer.
- `not_found`: Events has no such event.
- `unavailable`: timeout, transport error, 5xx, an unexpected status or a malformed body.

The store ports (preferences and embeddings) answer from Recommendations' own database. Event
and customer IDs are the canonical lowercase UUID strings of the other services.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.profile import Purchase

Outcome = Literal["ok", "unauthenticated", "denied", "not_found", "unavailable"]


@dataclass(frozen=True)
class IdentityResult:
    outcome: Outcome
    customer_id: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome == "ok"


@dataclass(frozen=True)
class CatalogResult:
    outcome: Outcome
    events: tuple[EventInfo, ...] = ()


@dataclass(frozen=True)
class EventDetailResult:
    outcome: Outcome
    event: EventInfo | None = None


@dataclass(frozen=True)
class PurchasesResult:
    outcome: Outcome
    purchases: tuple[Purchase, ...] = ()


@dataclass(frozen=True)
class PopularityResult:
    outcome: Outcome
    sales: Mapping[str, int] = field(default_factory=dict)


@runtime_checkable
class IdentityPort(Protocol):
    def introspect(self, access_token: str, request_id: str | None) -> IdentityResult:
        """ok with the customer ID, unauthenticated, denied (not a customer) or unavailable."""
        ...


@runtime_checkable
class CatalogPort(Protocol):
    def list_events(self, request_id: str | None) -> CatalogResult:
        """The public catalog, up to 500 events. Unavailable unless every page was read."""
        ...

    def get_event(self, event_id: str, request_id: str | None) -> EventDetailResult:
        """One public event: ok, not_found or unavailable."""
        ...


@runtime_checkable
class PurchaseSignalsClientPort(Protocol):
    def customer_purchases(
        self, customer_id: str, request_id: str | None, limit: int = 50
    ) -> PurchasesResult:
        """The customer's purchased events, newest first."""
        ...

    def popularity(
        self, request_id: str | None, days: int = 90, limit: int = 500
    ) -> PopularityResult:
        """Tickets sold per event over the last days, most sold first."""
        ...


MAX_PREFERENCE_CHARS = 500

SaveOutcome = Literal["saved", "too_long", "invalid"]


class PreferencesUnavailable(Exception):
    """Preference storage failed. The message is fixed and carries no text, statement or
    parameters, because the driver errors it replaces would hold the customer's preference text."""

    def __init__(self) -> None:
        super().__init__("preference storage is unavailable")


@dataclass(frozen=True)
class PreferenceRecord:
    text: str = field(repr=False)  # never in a repr, so never in a log line or a traceback
    updated_at: datetime


@dataclass(frozen=True)
class PreferenceSaveResult:
    """`saved` with the save time, or nothing stored: `too_long` (over 500 characters) or
    `invalid` (text the database cannot hold, such as a NUL character)."""

    outcome: SaveOutcome
    updated_at: datetime | None = None

    @property
    def ok(self) -> bool:
        return self.outcome == "saved"


@dataclass(frozen=True)
class EmbeddingKey:
    """An embedding is addressed by event, model and content hash; the model is passed apart."""

    event_id: str
    content_sha256: str


@dataclass(frozen=True)
class EmbeddingRow:
    key: EmbeddingKey
    vector: list[float]


@dataclass(frozen=True)
class DenseMatch:
    """Cosine similarity between a query and one stored event vector (higher is closer)."""

    event_id: str
    score: float


@runtime_checkable
class PreferencesStorePort(Protocol):
    """Customer preferences.

    Raises:
        PreferencesUnavailable: any storage failure (timeout, deadlock, shutdown, connection).
            It is the only error that leaves this port for storage problems: its message and
            chain hold no text, statement or parameters, so it may be logged and mapped to 503.
        ValueError: `save` got a customer ID that is not a UUID (`get` answers None instead).
    """

    def get(self, customer_id: str) -> PreferenceRecord | None:
        """The customer's saved preferences, or None when they never saved any."""
        ...

    def save(self, customer_id: str, text: str) -> PreferenceSaveResult:
        """Replace the preferences. `too_long` (over 500 characters) and `invalid` change nothing."""
        ...


@runtime_checkable
class EmbeddingStorePort(Protocol):
    """Event embeddings, keyed by `(event_id, model, content_sha256)`, and the dense ranking.

    Raises:
        ValueError: a vector that is not 768 finite float4 numbers, or an event ID that is not a
            UUID in `insert`. Checked before any database access. Reads treat unknown or
            non-UUID event IDs as absent.
        sqlalchemy.exc.SQLAlchemyError: the database failed (connection, timeout). These errors
            are not wrapped: their parameters are event IDs, hashes and vectors, never preference
            text. The wiring maps them to "embedding unavailable" and degrades the signal.
    """

    def existing_keys(self, model: str, keys: Sequence[EmbeddingKey]) -> frozenset[EmbeddingKey]:
        """The keys that already have a stored vector for the model."""
        ...

    def vectors(
        self, model: str, keys: Sequence[EmbeddingKey]
    ) -> Mapping[EmbeddingKey, list[float]]:
        """The stored vectors of the keys that exist (candidates and purchased events)."""
        ...

    def insert(self, model: str, rows: Sequence[EmbeddingRow]) -> int:
        """Store the vectors, leaving existing keys untouched. Returns how many were new."""
        ...

    def rank(
        self, model: str, query: Sequence[float], keys: Sequence[EmbeddingKey], limit: int
    ) -> tuple[DenseMatch, ...]:
        """Cosine ranking over those keys only: score descending, then event ID ascending."""
        ...


class CacheUnavailable(Exception):
    """The cache backend failed: refused connection, timeout or protocol error.

    The message is fixed: the driver error it replaces could quote a key or a value.
    """

    def __init__(self) -> None:
        super().__init__("cache is unavailable")


@runtime_checkable
class CachePort(Protocol):
    """Cache-aside strings with a TTL per key (design D9). Keys and TTLs: `application.cache`.

    The use cases own the value format (JSON); a missing or expired key reads as None.

    Raises:
        CacheUnavailable: any backend failure. It is the only error that leaves this port; the
            use case then skips the cache for the rest of the request and reports BYPASS.
    """

    def get(self, key: str) -> str | None:
        """The stored value, or None when the key is missing or expired."""
        ...

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        """Store the value for at most `ttl_seconds`."""
        ...

    def delete(self, key: str) -> None:
        """Remove the key; a missing key is not an error."""
        ...

    def increment(self, key: str, ttl_ms: int) -> int:
        """Add 1 to the counter at `key` (a missing or expired one starts at 0) and make it expire
        `ttl_ms` milliseconds from now, atomically; return the new count. The chat's message
        counter (`stage-ii-event-chat` design D10), which must end with its window to the
        millisecond."""
        ...
