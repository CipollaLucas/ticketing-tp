"""Outbound ports to Identity, Events and Ticketing (design D2, D3).

Every call takes the sanitized correlation ID and never raises for a remote problem: the
outcome says what happened, so the caller can answer 401/403 or degrade a signal.

- `ok`: the remote answered and the body is usable.
- `unauthenticated`: Identity rejected the access token (invalid, expired or revoked).
- `denied`: Identity knows the account, but it is not a customer.
- `not_found`: Events has no such event.
- `unavailable`: timeout, transport error, 5xx, an unexpected status or a malformed body.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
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
