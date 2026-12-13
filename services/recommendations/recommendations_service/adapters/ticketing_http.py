"""Ticketing adapter (design D3): the private purchase signals, over httpx.

The credential goes only in `X-Internal-Service-Token`. Limits are clamped to what the
Ticketing routes accept, so a caller can never trigger a 422.
"""

from uuid import UUID

import httpx

from recommendations_service.adapters._remote import (
    DEFAULT_TIMEOUT_SECONDS,
    Reply,
    aware_datetime,
    build_headers,
    get,
    log_failure,
    new_client,
)
from recommendations_service.application.ports import PopularityResult, PurchasesResult
from recommendations_service.domain.profile import Purchase

SERVICE = "ticketing"
SIGNALS_PATH = "/api/v1/internal/recommendation-signals"
MAX_PURCHASES_LIMIT = 200
MAX_DAYS = 365
MAX_POPULARITY_LIMIT = 1000
# The purchases are optional but are asked BEFORE the required catalog. Within a request deadline
# they leave this much of it for the catalog call, so a hung Ticketing degrades the answer (200)
# instead of leaving the catalog no time (503). Popularity comes after the catalog: no reserve.
CATALOG_RESERVE_SECONDS = 1.0


def _clamp(value: int, high: int) -> int:
    return max(1, min(value, high))


class HttpPurchaseSignals:
    def __init__(
        self,
        base_url: str,
        service_token: str,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
        catalog_reserve_seconds: float = CATALOG_RESERVE_SECONDS,
    ) -> None:
        self._catalog_reserve = catalog_reserve_seconds
        self._base = base_url.rstrip("/") + SIGNALS_PATH
        self._service_token = service_token
        self._timeout = timeout_seconds
        self._transport = transport

    def customer_purchases(
        self, customer_id: str, request_id: str | None, limit: int = 50
    ) -> PurchasesResult:
        try:
            safe_id = str(UUID(customer_id))
        except ValueError:
            return PurchasesResult("unavailable")
        rows = self._rows(
            f"{self._base}/customers/{safe_id}/purchases",
            {"limit": _clamp(limit, MAX_PURCHASES_LIMIT)},
            request_id,
            reserve=self._catalog_reserve,
        )
        if rows is None:
            return PurchasesResult("unavailable")
        purchases = [_purchase(row) for row in rows]
        if any(purchase is None for purchase in purchases):
            log_failure(SERVICE, "malformed_response")
            return PurchasesResult("unavailable")
        return PurchasesResult("ok", tuple(p for p in purchases if p is not None))

    def popularity(
        self, request_id: str | None, days: int = 90, limit: int = 500
    ) -> PopularityResult:
        rows = self._rows(
            f"{self._base}/popularity",
            {"days": _clamp(days, MAX_DAYS), "limit": _clamp(limit, MAX_POPULARITY_LIMIT)},
            request_id,
        )
        if rows is None:
            return PopularityResult("unavailable")
        popular = [_popular(row) for row in rows]
        if any(pair is None for pair in popular):
            log_failure(SERVICE, "malformed_response")
            return PopularityResult("unavailable")
        return PopularityResult("ok", dict(pair for pair in popular if pair is not None))

    def _rows(
        self,
        url: str,
        params: dict[str, str | int],
        request_id: str | None,
        reserve: float = 0.0,
    ) -> list[object] | None:
        """The JSON list the route answered, or None (already logged) for any failure."""
        if not self._service_token:
            log_failure(SERVICE, "not_configured")
            return None
        headers = build_headers(request_id, {"X-Internal-Service-Token": self._service_token})
        with new_client(self._timeout, self._transport) as client:
            reply = get(client, SERVICE, url, headers, params, reserve)
        return self._list_body(reply)

    @staticmethod
    def _list_body(reply: Reply) -> list[object] | None:
        if reply.response is None:
            return None
        if reply.response.status_code != 200:
            log_failure(SERVICE, "http_status")
            return None
        body = reply.json_or_none()
        if not isinstance(body, list):
            log_failure(SERVICE, "malformed_response")
            return None
        return body


def _purchase(item: object) -> Purchase | None:
    if not isinstance(item, dict):
        return None
    tickets = item.get("tickets")
    try:
        if not isinstance(tickets, int) or isinstance(tickets, bool) or tickets < 1:
            return None
        return Purchase(
            event_id=str(UUID(item["event_id"])),
            tickets=tickets,
            last_purchased_at=aware_datetime(item["last_purchased_at"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _popular(item: object) -> tuple[str, int] | None:
    if not isinstance(item, dict):
        return None
    tickets = item.get("tickets")
    try:
        if not isinstance(tickets, int) or isinstance(tickets, bool) or tickets < 1:
            return None
        return str(UUID(item["event_id"])), tickets
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
