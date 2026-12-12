"""Identity, Events and Ticketing adapters, exercised only through httpx.MockTransport."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from recommendations_service.adapters.events_http import HttpCatalog
from recommendations_service.adapters.identity_http import HttpIdentity
from recommendations_service.adapters.ticketing_http import HttpPurchaseSignals
from recommendations_service.application.ports import (
    CatalogPort,
    IdentityPort,
    PurchaseSignalsClientPort,
)
from recommendations_service.domain.profile import Purchase

IDENTITY_TOKEN = "identity-secret-" + "i" * 32
SIGNALS_TOKEN = "signals-secret-" + "s" * 32
ACCESS_TOKEN = "customer-access-token-abc123"
CUSTOMER = "11111111-1111-4111-8111-111111111111"
EVENT = "22222222-2222-4222-8222-222222222222"
OWNER = "33333333-3333-4333-8333-333333333333"
REQUEST_ID = "req-123_ABC"
UNSAFE_IDS = ["bad id\r\nX-Evil: 1", "x" * 65, "a/b", "", "ñandú"]

Handler = Callable[[httpx.Request], httpx.Response]


def _transport(handler: Handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _raises(error: Exception) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


def _identity(handler: Handler, token: str = IDENTITY_TOKEN) -> HttpIdentity:
    return HttpIdentity("http://identity.test", token, transport=_transport(handler))


def _catalog(handler: Handler) -> HttpCatalog:
    return HttpCatalog("http://events.test", transport=_transport(handler))


def _signals(handler: Handler, token: str = SIGNALS_TOKEN) -> HttpPurchaseSignals:
    return HttpPurchaseSignals("http://ticketing.test", token, transport=_transport(handler))


def _user(role: str = "customer") -> dict:
    return {"id": CUSTOMER, "username": "ana", "display_name": "Ana", "role": role}


def _event(n: int = 0) -> dict:
    return {
        "id": f"00000000-0000-4000-8000-{n:012d}",
        "owner_id": OWNER,
        "name": f"Event {n}",
        "description": "A concert",
        "venue": "Teatro Colón",
        "start_at": "2027-03-01T20:00:00Z",
        "end_at": "2027-03-01T23:00:00Z",
        "status": "published",
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
    }


def test_adapters_satisfy_their_ports():
    ok = lambda request: httpx.Response(200, json={})
    assert isinstance(_identity(ok), IdentityPort)
    assert isinstance(_catalog(ok), CatalogPort)
    assert isinstance(_signals(ok), PurchaseSignalsClientPort)


# --- Identity ---------------------------------------------------------------------------


def test_identity_customer_is_ok_and_sends_both_credentials_in_headers_only():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_user())

    result = _identity(handler).introspect(ACCESS_TOKEN, REQUEST_ID)

    assert result.outcome == "ok"
    assert result.customer_id == CUSTOMER
    (request,) = seen
    assert request.method == "GET"
    assert request.url.path == "/api/v1/internal/auth/introspect"
    assert request.headers["Authorization"] == f"Bearer {ACCESS_TOKEN}"
    assert request.headers["X-Internal-Service-Token"] == IDENTITY_TOKEN
    assert request.headers["X-Request-ID"] == REQUEST_ID
    assert not request.url.query
    assert ACCESS_TOKEN not in str(request.url)
    assert IDENTITY_TOKEN not in str(request.url)


def test_identity_rejected_token_is_unauthenticated():
    result = _identity(lambda r: httpx.Response(401, json={"detail": "no"})).introspect(
        ACCESS_TOKEN, REQUEST_ID
    )
    assert result.outcome == "unauthenticated"
    assert result.customer_id is None


@pytest.mark.parametrize("role", ["organizer", "admin", "gate_staff", ""])
def test_identity_non_customer_role_is_denied(role: str):
    result = _identity(lambda r: httpx.Response(200, json=_user(role))).introspect(
        ACCESS_TOKEN, REQUEST_ID
    )
    assert result.outcome == "denied"
    assert result.customer_id is None


@pytest.mark.parametrize(
    "handler",
    [
        _raises(httpx.ReadTimeout("slow")),
        _raises(httpx.ConnectTimeout("slow")),
        _raises(httpx.ConnectError("down")),
        lambda r: httpx.Response(500),
        lambda r: httpx.Response(503),
        lambda r: httpx.Response(403, json={"detail": "Internal service credential required"}),
        lambda r: httpx.Response(429),
        lambda r: httpx.Response(200, text="<html>not json</html>"),
        lambda r: httpx.Response(200, json={"role": "customer"}),
        lambda r: httpx.Response(200, json={"id": "not-a-uuid", "role": "customer"}),
        lambda r: httpx.Response(200, json=["customer"]),
    ],
)
def test_identity_failures_are_unavailable_and_never_raise(handler: Handler):
    result = _identity(handler).introspect(ACCESS_TOKEN, REQUEST_ID)
    assert result.outcome == "unavailable"
    assert result.customer_id is None


@pytest.mark.parametrize("token", ["ñandú", "a\r\nX-Evil: 1", "has space", "", "tab\there"])
def test_identity_token_that_cannot_be_a_bearer_is_unauthenticated_without_a_call(token: str):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_user())

    result = _identity(handler).introspect(token, REQUEST_ID)
    assert result.outcome == "unauthenticated"
    assert calls == []


def test_identity_without_a_service_token_is_unavailable_and_makes_no_call():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_user())

    result = _identity(handler, token="").introspect(ACCESS_TOKEN, REQUEST_ID)
    assert result.outcome == "unavailable"
    assert calls == []


def test_identity_does_not_follow_redirects():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://evil.test/steal"})

    assert _identity(handler).introspect(ACCESS_TOKEN, REQUEST_ID).outcome == "unavailable"


# --- Events -----------------------------------------------------------------------------


def _paged_catalog(total: int, calls: list[httpx.Request]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        limit = int(request.url.params["limit"])
        offset = int(request.url.params["offset"])
        items = [_event(n) for n in range(offset, min(offset + limit, total))]
        return httpx.Response(
            200, json={"items": items, "total": total, "limit": limit, "offset": offset}
        )

    return handler


def test_catalog_collects_pages_until_a_short_page():
    calls: list[httpx.Request] = []
    result = _catalog(_paged_catalog(230, calls)).list_events(REQUEST_ID)

    assert result.outcome == "ok"
    assert len(result.events) == 230
    assert [(c.url.params["limit"], c.url.params["offset"]) for c in calls] == [
        ("100", "0"),
        ("100", "100"),
        ("100", "200"),
    ]
    assert all(c.url.path == "/api/v1/events" for c in calls)


def test_catalog_stops_at_five_hundred_events_without_a_sixth_request():
    calls: list[httpx.Request] = []
    result = _catalog(_paged_catalog(900, calls)).list_events(REQUEST_ID)

    assert result.outcome == "ok"
    assert len(result.events) == 500
    assert len(calls) == 5


def test_catalog_with_no_events_is_ok_and_empty():
    calls: list[httpx.Request] = []
    result = _catalog(_paged_catalog(0, calls)).list_events(REQUEST_ID)
    assert (result.outcome, result.events, len(calls)) == ("ok", (), 1)


def test_catalog_maps_events_to_the_domain_event_info():
    calls: list[httpx.Request] = []
    (info,) = _catalog(_paged_catalog(1, calls)).list_events(REQUEST_ID).events

    assert info.id == "00000000-0000-4000-8000-000000000000"
    assert (info.name, info.venue, info.description) == ("Event 0", "Teatro Colón", "A concert")
    assert info.owner_id == OWNER
    assert info.status == "published"
    assert info.start_at == datetime(2027, 3, 1, 20, 0, tzinfo=UTC)
    assert info.end_at == datetime(2027, 3, 1, 23, 0, tzinfo=UTC)


def test_catalog_failure_on_a_later_page_is_unavailable_not_partial():
    calls: list[httpx.Request] = []
    inner = _paged_catalog(300, calls)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "100":
            return httpx.Response(503)
        return inner(request)

    result = _catalog(handler).list_events(REQUEST_ID)
    assert result.outcome == "unavailable"
    assert result.events == ()


@pytest.mark.parametrize(
    "handler",
    [
        _raises(httpx.ReadTimeout("slow")),
        _raises(httpx.ConnectError("down")),
        lambda r: httpx.Response(500),
        lambda r: httpx.Response(200, text="nope"),
        lambda r: httpx.Response(200, json={"items": "x"}),
        lambda r: httpx.Response(200, json={"items": [{"id": "bad"}]}),
        lambda r: httpx.Response(200, json=[]),
    ],
)
def test_catalog_failures_are_unavailable_and_never_raise(handler: Handler):
    result = _catalog(handler).list_events(REQUEST_ID)
    assert result.outcome == "unavailable"
    assert result.events == ()


def test_event_detail_is_ok():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_event(7))

    event_id = "00000000-0000-4000-8000-000000000007"
    result = _catalog(handler).get_event(event_id, REQUEST_ID)

    assert result.outcome == "ok"
    assert result.event is not None and result.event.id == event_id
    assert seen[0].url.path == f"/api/v1/events/{event_id}"
    assert seen[0].headers["X-Request-ID"] == REQUEST_ID


def test_event_detail_404_is_not_found():
    result = _catalog(lambda r: httpx.Response(404)).get_event(EVENT, REQUEST_ID)
    assert (result.outcome, result.event) == ("not_found", None)


@pytest.mark.parametrize(
    "handler",
    [
        _raises(httpx.ReadTimeout("slow")),
        _raises(httpx.ConnectError("down")),
        lambda r: httpx.Response(502),
        lambda r: httpx.Response(200, json={"id": "bad"}),
    ],
)
def test_event_detail_failures_are_unavailable(handler: Handler):
    result = _catalog(handler).get_event(EVENT, REQUEST_ID)
    assert (result.outcome, result.event) == ("unavailable", None)


def test_event_detail_with_a_malformed_id_is_not_found_and_makes_no_call():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_event())

    for bad in ["../../admin", "1; DROP", "x/y", ""]:
        assert _catalog(handler).get_event(bad, REQUEST_ID).outcome == "not_found"
    assert calls == []


# --- Ticketing --------------------------------------------------------------------------


def test_purchases_are_parsed_and_use_the_signals_route_and_token_header():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json=[
                {"event_id": EVENT, "tickets": 3, "last_purchased_at": "2026-12-01T10:00:00Z"},
                {"event_id": OWNER, "tickets": 1, "last_purchased_at": "2026-11-01T10:00:00+00:00"},
            ],
        )

    result = _signals(handler).customer_purchases(CUSTOMER, REQUEST_ID)

    assert result.outcome == "ok"
    assert result.purchases == (
        Purchase(EVENT, 3, datetime(2026, 12, 1, 10, 0, tzinfo=UTC)),
        Purchase(OWNER, 1, datetime(2026, 11, 1, 10, 0, tzinfo=UTC)),
    )
    (request,) = seen
    assert request.method == "GET"
    assert request.url.path == (
        f"/api/v1/internal/recommendation-signals/customers/{CUSTOMER}/purchases"
    )
    assert request.url.params["limit"] == "50"
    assert request.headers["X-Internal-Service-Token"] == SIGNALS_TOKEN
    assert request.headers["X-Request-ID"] == REQUEST_ID
    assert SIGNALS_TOKEN not in str(request.url)
    assert "Authorization" not in request.headers


def test_popularity_is_parsed_with_the_default_window():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"event_id": EVENT, "tickets": 9}])

    result = _signals(handler).popularity(REQUEST_ID)

    assert result.outcome == "ok"
    assert result.sales == {EVENT: 9}
    assert seen[0].url.path == "/api/v1/internal/recommendation-signals/popularity"
    assert dict(seen[0].url.params) == {"days": "90", "limit": "500"}
    assert seen[0].headers["X-Internal-Service-Token"] == SIGNALS_TOKEN


def test_signal_limits_are_clamped_to_what_ticketing_accepts():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[])

    client = _signals(handler)
    client.customer_purchases(CUSTOMER, REQUEST_ID, limit=10_000)
    client.customer_purchases(CUSTOMER, REQUEST_ID, limit=0)
    client.popularity(REQUEST_ID, days=9_999, limit=99_999)
    client.popularity(REQUEST_ID, days=-5, limit=-1)

    assert [dict(r.url.params) for r in seen] == [
        {"limit": "200"},
        {"limit": "1"},
        {"days": "365", "limit": "1000"},
        {"days": "1", "limit": "1"},
    ]


_SIGNAL_FAILURES = [
    _raises(httpx.ReadTimeout("slow")),
    _raises(httpx.ConnectError("down")),
    lambda r: httpx.Response(401),
    lambda r: httpx.Response(404),
    lambda r: httpx.Response(503),
    lambda r: httpx.Response(200, text="nope"),
    lambda r: httpx.Response(200, json={"event_id": EVENT}),
    lambda r: httpx.Response(200, json=[{"event_id": "bad", "tickets": 1}]),
    lambda r: httpx.Response(200, json=[{"event_id": EVENT, "tickets": "many"}]),
    lambda r: httpx.Response(200, json=[{"event_id": EVENT, "tickets": 0}]),
]


@pytest.mark.parametrize("handler", _SIGNAL_FAILURES)
def test_signal_failures_are_unavailable_and_never_raise(handler: Handler):
    purchases = _signals(handler).customer_purchases(CUSTOMER, REQUEST_ID)
    popularity = _signals(handler).popularity(REQUEST_ID)
    assert (purchases.outcome, purchases.purchases) == ("unavailable", ())
    assert (popularity.outcome, popularity.sales) == ("unavailable", {})


def test_purchases_with_a_malformed_customer_id_are_unavailable_and_make_no_call():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=[])

    for bad in ["../x", "a/b", "", "1?x=2"]:
        assert _signals(handler).customer_purchases(bad, REQUEST_ID).outcome == "unavailable"
    assert calls == []


def test_signals_without_a_token_are_unavailable_and_make_no_call():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=[])

    client = _signals(handler, token="")
    assert client.customer_purchases(CUSTOMER, REQUEST_ID).outcome == "unavailable"
    assert client.popularity(REQUEST_ID).outcome == "unavailable"
    assert calls == []


# --- Cross-cutting: correlation, timeout, secrets ---------------------------------------

Call = Callable[[Handler], object]

ALL_CALLS: dict[str, Callable[[Handler, str | None], object]] = {
    "identity": lambda h, rid: _identity(h).introspect(ACCESS_TOKEN, rid),
    "catalog": lambda h, rid: _catalog(h).list_events(rid),
    "detail": lambda h, rid: _catalog(h).get_event(EVENT, rid),
    "purchases": lambda h, rid: _signals(h).customer_purchases(CUSTOMER, rid),
    "popularity": lambda h, rid: _signals(h).popularity(rid),
}


def _any_ok(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("/introspect"):
        return httpx.Response(200, json=_user())
    if path == "/api/v1/events":
        return httpx.Response(
            200, json={"items": [_event()], "total": 1, "limit": 100, "offset": 0}
        )
    if path.startswith("/api/v1/events/"):
        return httpx.Response(200, json=_event())
    return httpx.Response(200, json=[])


@pytest.mark.parametrize("name", sorted(ALL_CALLS))
def test_the_sanitized_request_id_is_forwarded_on_every_call(name: str):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _any_ok(request)

    ALL_CALLS[name](handler, REQUEST_ID)

    assert seen
    assert all(r.headers["X-Request-ID"] == REQUEST_ID for r in seen)


@pytest.mark.parametrize("unsafe", UNSAFE_IDS + [None])
@pytest.mark.parametrize("name", sorted(ALL_CALLS))
def test_an_unsafe_or_missing_request_id_is_never_forwarded(name: str, unsafe: str | None):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _any_ok(request)

    ALL_CALLS[name](handler, unsafe)

    assert seen
    for request in seen:
        assert "X-Request-ID" not in request.headers
        assert "X-Evil" not in request.headers


def test_catalog_forwards_the_request_id_on_every_page():
    calls: list[httpx.Request] = []
    _catalog(_paged_catalog(250, calls)).list_events(REQUEST_ID)
    assert len(calls) == 3
    assert all(c.headers["X-Request-ID"] == REQUEST_ID for c in calls)


@pytest.mark.parametrize("name", sorted(ALL_CALLS))
def test_every_call_uses_a_two_second_timeout(name: str):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _any_ok(request)

    ALL_CALLS[name](handler, REQUEST_ID)

    assert seen
    assert all(
        r.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 2.0)
        for r in seen
    )


@pytest.mark.parametrize("name", sorted(ALL_CALLS))
def test_a_timeout_is_a_result_not_an_exception(name: str):
    result = ALL_CALLS[name](_raises(httpx.ReadTimeout("slow")), REQUEST_ID)
    assert getattr(result, "outcome") == "unavailable"  # noqa: B009


@pytest.mark.parametrize("name", ["identity", "purchases", "popularity"])
def test_failures_never_log_tokens_or_urls_with_secrets(
    name: str, caplog: pytest.LogCaptureFixture
):
    handlers: list[Handler] = [
        _raises(httpx.ReadTimeout(f"{ACCESS_TOKEN} {IDENTITY_TOKEN} {SIGNALS_TOKEN}")),
        _raises(httpx.ConnectError(f"{ACCESS_TOKEN} {IDENTITY_TOKEN} {SIGNALS_TOKEN}")),
        lambda r: httpx.Response(500, text=f"{ACCESS_TOKEN} {IDENTITY_TOKEN} {SIGNALS_TOKEN}"),
        lambda r: httpx.Response(401, text=f"{ACCESS_TOKEN} {IDENTITY_TOKEN}"),
        lambda r: httpx.Response(200, text=f"{ACCESS_TOKEN} {SIGNALS_TOKEN}"),
    ]
    with caplog.at_level(logging.DEBUG):
        for handler in handlers:
            ALL_CALLS[name](handler, REQUEST_ID)
    logged = caplog.text
    for secret in (ACCESS_TOKEN, IDENTITY_TOKEN, SIGNALS_TOKEN):
        assert secret not in logged


# --- Hardening: unencodable credentials, duplicated pages, naive datetimes ----------------


def test_a_non_ascii_service_token_is_unavailable_not_an_exception(caplog):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _any_ok(request)

    token = "service-token-ñ-" + "x" * 32
    with caplog.at_level(logging.DEBUG):
        identity = _identity(handler, token=token).introspect(ACCESS_TOKEN, REQUEST_ID)
        purchases = _signals(handler, token=token).customer_purchases(CUSTOMER, REQUEST_ID)
        popularity = _signals(handler, token=token).popularity(REQUEST_ID)
    assert (identity.outcome, purchases.outcome, popularity.outcome) == ("unavailable",) * 3
    assert calls == []
    assert "service-token" not in caplog.text


def test_catalog_keeps_one_copy_of_an_event_repeated_across_pages():
    """A publication during paging shifts the offsets, so an event can appear on two pages."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        offset = int(request.url.params["offset"])
        if offset == 0:
            items = [_event(n) for n in range(100)]
        else:
            items = [_event(n) for n in range(99, 130)]  # event 99 again
        return httpx.Response(200, json={"items": items, "total": 131, "limit": 100})

    result = _catalog(handler).list_events(REQUEST_ID)

    assert result.outcome == "ok"
    ids = [e.id for e in result.events]
    assert len(ids) == len(set(ids)) == 130
    assert [c.url.params["offset"] for c in calls] == ["0", "100"]


@pytest.mark.parametrize("field", ["start_at", "end_at"])
def test_an_event_time_without_a_zone_is_malformed(field: str):
    naive = {**_event(), field: "2027-03-01T20:00:00"}
    catalog = _catalog(
        lambda r: httpx.Response(200, json={"items": [naive], "total": 1, "limit": 100})
    ).list_events(REQUEST_ID)
    detail = _catalog(lambda r: httpx.Response(200, json=naive)).get_event(EVENT, REQUEST_ID)
    assert (catalog.outcome, catalog.events) == ("unavailable", ())
    assert (detail.outcome, detail.event) == ("unavailable", None)


def test_a_purchase_time_without_a_zone_is_malformed():
    rows = [{"event_id": EVENT, "tickets": 1, "last_purchased_at": "2026-12-01T10:00:00"}]
    result = _signals(lambda r: httpx.Response(200, json=rows)).customer_purchases(
        CUSTOMER, REQUEST_ID
    )
    assert (result.outcome, result.purchases) == ("unavailable", ())
