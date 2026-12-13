"""Events adapter (design D2): the public catalog and one event, over httpx. No credential."""

from uuid import UUID

import httpx

from recommendations_service.adapters._remote import (
    DEFAULT_TIMEOUT_SECONDS,
    aware_datetime,
    build_headers,
    get,
    log_failure,
    new_client,
)
from recommendations_service.application.ports import CatalogResult, EventDetailResult
from recommendations_service.domain.catalog import EventInfo

SERVICE = "events"
EVENTS_PATH = "/api/v1/events"
PAGE_SIZE = 100  # The most Events accepts per page.
MAX_EVENTS = 500


class HttpCatalog:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + EVENTS_PATH
        self._timeout = timeout_seconds
        self._transport = transport

    def list_events(self, request_id: str | None) -> CatalogResult:
        """Pages of 100 until a short page or 500 events read. One bad page makes it unavailable.

        An event that a concurrent publication pushed onto the next page is kept once.
        """
        headers = build_headers(request_id)
        events: dict[str, EventInfo] = {}
        offset = 0
        with new_client(self._timeout, self._transport) as client:
            while offset < MAX_EVENTS:
                page = self._page(client, headers, offset=offset)
                if page is None:
                    return CatalogResult("unavailable")
                for event in page:
                    events.setdefault(event.id, event)
                offset += len(page)
                if len(page) < PAGE_SIZE:
                    break
        return CatalogResult("ok", tuple(events.values())[:MAX_EVENTS])

    def get_event(self, event_id: str, request_id: str | None) -> EventDetailResult:
        try:
            safe_id = str(UUID(event_id))
        except ValueError:
            return EventDetailResult("not_found")
        with new_client(self._timeout, self._transport) as client:
            reply = get(client, SERVICE, f"{self._url}/{safe_id}", build_headers(request_id))
        response = reply.response
        if response is None:
            return EventDetailResult("unavailable")
        if response.status_code == 404:
            return EventDetailResult("not_found")
        if response.status_code != 200:
            log_failure(SERVICE, "http_status")
            return EventDetailResult("unavailable")
        event = _event(reply.json_or_none())
        if event is None:
            log_failure(SERVICE, "malformed_response")
            return EventDetailResult("unavailable")
        return EventDetailResult("ok", event)

    def _page(
        self, client: httpx.Client, headers: dict[str, str], offset: int
    ) -> list[EventInfo] | None:
        reply = get(client, SERVICE, self._url, headers, {"limit": PAGE_SIZE, "offset": offset})
        if reply.response is None:
            return None
        if reply.response.status_code != 200:
            log_failure(SERVICE, "http_status")
            return None
        body = reply.json_or_none()
        items = body.get("items") if isinstance(body, dict) else None
        events = [_event(item) for item in items] if isinstance(items, list) else None
        if events is None or any(event is None for event in events):
            log_failure(SERVICE, "malformed_response")
            return None
        return [event for event in events if event is not None]


def _event(item: object) -> EventInfo | None:
    """The public event as ranking needs it, or None when a field is missing or malformed."""
    if not isinstance(item, dict):
        return None
    try:
        text = [item[key] for key in ("name", "venue", "description", "status")]
        if not all(isinstance(value, str) for value in text):
            return None
        return EventInfo(
            id=str(UUID(item["id"])),
            name=item["name"],
            venue=item["venue"],
            description=item["description"],
            owner_id=str(UUID(item["owner_id"])),
            start_at=aware_datetime(item["start_at"]),
            status=item["status"],
            end_at=aware_datetime(item["end_at"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
