"""The overall request deadline (hardening point 5).

The Gateway gives up on an upstream after 5 s (`proxy_read_timeout 5s`), and the dependencies of
one recommendation request each have their own timeout (2 s, 3 s for the embedding provider), so
their sum could exceed it. `request_deadline_seconds` (default 4 s) bounds the whole request:
every outbound call is capped by what is left, and a call that finds nothing left fails at once
as a timeout. The use case then degrades as the spec says for an unavailable signal, instead of
the Gateway answering 504.

Three levels: the clamp itself, seen through the timeout httpx is given; the production numbers
(deadline 4 s, adapter timeouts 2 s) on a simulated clock, so they run instantly and cannot
flake; and the real adapters against a local stub server whose dependencies never answer.

The stub-server tests keep each adapter timeout far above the deadline (10 s) and let a hung
endpoint wait on an event, so only the deadline can end a call. Their assertions are generous
upper bounds (a missing cap would take 10 s), never lower bounds: they cannot fail on a loaded
runner and still fail if the deadline stops working.
"""

import json
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from fakes import (
    CUSTOMER,
    TOKEN,
    FakeCache,
    FakeClock,
    FakeEmbeddingStore,
    FakePreferences,
)
from fastapi.testclient import TestClient

from recommendations_service import deadline
from recommendations_service.adapters.embedding import OpenAICompatibleEmbedding
from recommendations_service.adapters.events_http import HttpCatalog
from recommendations_service.adapters.identity_http import HttpIdentity
from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.adapters.ticketing_http import HttpPurchaseSignals
from recommendations_service.application.preferences import ReadPreferences, SavePreferences
from recommendations_service.application.recommend import RecommendForCustomer
from recommendations_service.composition import Services, get_services
from recommendations_service.domain.embedding import QUERY, EmbeddingResult
from recommendations_service.main import create_app
from recommendations_service.settings import Settings

RECS = "/api/v1/me/recommendations"
EVENT_ID = "00000000-0000-4000-8000-000000000001"
OWNER_ID = "00000000-0000-4000-8000-0000000000aa"
SERVICE_TOKEN = "service-token-for-tests"
SIGNALS = "/api/v1/internal/recommendation-signals"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
PER_CALL_TIMEOUT = 10.0
GENEROUS_BOUND = 5.0  # a missing cap would take 10 s; a loaded runner never adds this much


# --- The deadline itself ---------------------------------------------------------------------


def test_without_a_deadline_the_timeout_is_untouched():
    assert deadline.remaining() is None
    assert deadline.cap(2.0) == 2.0


def test_a_deadline_caps_a_timeout_to_what_is_left():
    with deadline.request_deadline(1.0):
        capped = deadline.cap(2.0)
        assert capped is not None and 0.5 < capped <= 1.0
        assert deadline.cap(0.2) == 0.2  # a shorter timeout stays as it is


def test_an_expired_deadline_leaves_no_time():
    with deadline.request_deadline(0.05):
        time.sleep(0.08)
        assert deadline.remaining() == 0.0
        assert deadline.cap(2.0) is None


def test_the_deadline_ends_with_its_block():
    with deadline.request_deadline(1.0):
        pass
    assert deadline.remaining() is None


def test_a_zero_or_negative_deadline_means_no_deadline():
    with deadline.request_deadline(0):
        assert deadline.remaining() is None
    with deadline.request_deadline(-1.0):
        assert deadline.remaining() is None


def test_a_reserve_is_left_free_for_a_later_call():
    with deadline.request_deadline(1.0):
        capped = deadline.cap(2.0, reserve=0.4)
        assert capped is not None and 0.5 < capped <= 0.6
        assert deadline.cap(0.2, reserve=0.4) == 0.2  # a shorter timeout stays as it is


def test_a_call_that_would_use_the_reserve_is_not_made():
    with deadline.request_deadline(0.5):
        assert deadline.cap(2.0, reserve=1.0) is None  # less is left than the reserve
        assert deadline.cap(2.0, reserve=0.5) is None  # exactly the reserve leaves nothing usable


def test_a_reserve_changes_nothing_without_a_deadline():
    assert deadline.cap(2.0, reserve=1.0) == 2.0


def test_a_negative_reserve_is_treated_as_none():
    with deadline.request_deadline(1.0):
        capped = deadline.cap(2.0, reserve=-5.0)
        assert capped is not None and 0.5 < capped <= 1.0


def seen_timeouts() -> tuple[list[dict[str, Any]], httpx.MockTransport]:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.extensions["timeout"]))
        return httpx.Response(200, json={"role": "customer", "id": CUSTOMER})

    return seen, httpx.MockTransport(handler)


def test_an_outbound_call_inside_a_deadline_gets_the_remaining_time_as_its_timeout():
    seen, transport = seen_timeouts()
    identity = HttpIdentity(
        "http://identity", SERVICE_TOKEN, timeout_seconds=2.0, transport=transport
    )
    with deadline.request_deadline(0.5):
        assert identity.introspect(TOKEN, None).outcome == "ok"
    assert 0 < seen[0]["read"] <= 0.5
    assert 0 < seen[0]["connect"] <= 0.5


def test_an_outbound_call_outside_a_deadline_keeps_its_configured_timeout():
    seen, transport = seen_timeouts()
    identity = HttpIdentity(
        "http://identity", SERVICE_TOKEN, timeout_seconds=2.0, transport=transport
    )
    assert identity.introspect(TOKEN, None).outcome == "ok"
    assert seen[0]["read"] == 2.0


def test_an_outbound_call_after_the_deadline_is_not_sent():
    seen, transport = seen_timeouts()
    identity = HttpIdentity(
        "http://identity", SERVICE_TOKEN, timeout_seconds=2.0, transport=transport
    )
    with deadline.request_deadline(0.02):
        time.sleep(0.05)
        assert identity.introspect(TOKEN, None).outcome == "unavailable"
    assert seen == []


def test_the_embedding_call_inside_a_deadline_is_capped_and_after_it_is_a_timeout():
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.extensions["timeout"]))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    provider = OpenAICompatibleEmbedding(
        "http://embed/v1", "m", 2, timeout_seconds=3.0, transport=httpx.MockTransport(handler)
    )
    with deadline.request_deadline(0.5):
        assert provider.embed(["hi"], QUERY).available
    assert 0 < seen[0]["read"] <= 0.5
    with deadline.request_deadline(0.02):
        time.sleep(0.05)
        late = provider.embed(["hi"], QUERY)
    assert not late.available and late.reason == "timeout"
    assert len(seen) == 1  # the late call was not sent
    assert provider.embed(["hi"], QUERY).available
    assert seen[-1]["read"] == 3.0


# --- The real adapters against a stub whose dependencies do not answer ------------------------


@dataclass
class Upstream:
    """A local HTTP server standing in for Identity, Events and Ticketing.

    `delays` maps a path prefix to the seconds the endpoint waits before it answers. `hung` lists
    the path prefixes whose endpoint does not answer at all until the test ends: a dependency that
    never answers within any deadline, with no sleep a loaded runner could stretch."""

    delays: dict[str, float] = field(default_factory=dict)
    hung: set[str] = field(default_factory=set)
    release: threading.Event = field(default_factory=threading.Event)
    hits: list[str] = field(default_factory=list)
    url: str = ""

    def body(self, path: str) -> object:
        if path.startswith("/api/v1/internal/auth/introspect"):
            return {"role": "customer", "id": CUSTOMER}
        if path.startswith("/api/v1/events"):
            event = {
                "id": EVENT_ID,
                "name": "Noche de jazz",
                "venue": "Club Uno",
                "description": "Jazz en vivo",
                "owner_id": OWNER_ID,
                "start_at": "2099-01-01T20:00:00Z",
                "end_at": "2099-01-01T23:00:00Z",
                "status": "published",
            }
            return {"items": [event]}
        return []  # the private Ticketing signals: no purchases, no sales


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    state = Upstream()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            state.hits.append(path)
            for prefix, delay in state.delays.items():
                if path.startswith(prefix):
                    time.sleep(delay)
            if any(path.startswith(prefix) for prefix in state.hung):
                state.release.wait(30)
            payload = json.dumps(state.body(path)).encode()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except OSError:  # the client gave up first
                pass

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield state
    state.release.set()  # free the hung handlers
    server.shutdown()
    server.server_close()


def client_for(
    upstream: Upstream,
    *,
    deadline_seconds: float,
    cache: Any = None,
    clock: FakeClock | None = None,
    reserve_seconds: float = 0.3,
) -> TestClient:
    clock = clock or FakeClock()
    # Far above any deadline used here, so only the deadline can end a call.
    identity = HttpIdentity(upstream.url, SERVICE_TOKEN, timeout_seconds=PER_CALL_TIMEOUT)
    catalog = HttpCatalog(upstream.url, timeout_seconds=PER_CALL_TIMEOUT)
    signals = HttpPurchaseSignals(
        upstream.url,
        SERVICE_TOKEN,
        timeout_seconds=PER_CALL_TIMEOUT,
        catalog_reserve_seconds=reserve_seconds,
    )
    preferences = FakePreferences(clock)
    cache = cache if cache is not None else NullCache()
    services = Services(
        recommend=RecommendForCustomer(
            identity=identity,
            catalog=catalog,
            signals=signals,
            preferences=preferences,
            embeddings=_DisabledEmbedding(),
            embedding_store=FakeEmbeddingStore(),
            cache=cache,
            model="m",
        ),
        read_preferences=ReadPreferences(identity=identity, store=preferences),
        save_preferences=SavePreferences(identity=identity, store=preferences, cache=cache),
        cache=cache,
    )
    app = create_app(Settings(request_deadline_seconds=deadline_seconds))
    app.dependency_overrides[get_services] = lambda: services
    return TestClient(app)


class _DisabledEmbedding:
    enabled = False

    def embed(self, texts: Any, kind: Any) -> Any:
        return EmbeddingResult.unavailable("disabled")


def test_the_fast_path_is_unchanged_by_the_deadline(upstream: Upstream):
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=4.0).get(RECS, headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert [i["event"]["id"] for i in body["items"]] == [EVENT_ID]
    assert body["signals"]["history"] == "ok" and body["signals"]["popularity"] == "ok"
    assert time.monotonic() - started < GENEROUS_BOUND


def test_ticketing_that_does_not_answer_degrades_the_response_at_the_deadline(
    upstream: Upstream,
):
    """Spec: Ticketing signals unavailable -> 200, degraded, history unavailable.

    The catalog and the popularity figures are cached (the usual state: 60 s and 5 min copies),
    so the only slow dependency is Ticketing, which never answers. Its own timeout (10 s here)
    is far longer than the deadline (0.8 s, of which 0.3 s stay reserved for the catalog): only
    the cap can end the call. This proves the mechanism; the production numbers are below."""
    clock = FakeClock()
    cache = FakeCache(clock)
    warm = client_for(upstream, deadline_seconds=4.0, cache=cache, clock=clock)
    assert warm.get(RECS, headers=HEADERS).status_code == 200  # primes the catalog copy
    upstream.hung.add(SIGNALS)  # Ticketing's private signals hang
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=0.8, cache=cache, clock=clock).get(
        RECS, headers=HEADERS
    )
    elapsed = time.monotonic() - started
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is True
    assert body["signals"]["history"] == "unavailable"
    assert body["signals"]["popularity"] == "ok"  # cached (5 min) by the warm call
    assert [i["event"]["id"] for i in body["items"]] == [EVENT_ID]  # still ranked
    assert elapsed < GENEROUS_BOUND, f"the request took {elapsed:.2f}s; the deadline was 0.8 s"


def test_a_hung_ticketing_never_leaves_the_catalog_without_time(upstream: Upstream):
    """Review U28 I1: with Identity slow and Ticketing hung and no cached catalog, the optional
    purchases must not use the time the required catalog needs. Without the reserve Ticketing
    would take all that is left (1.0 s) and the catalog would be a 503; with it the answer is the
    spec's 200 degraded (Ticketing signals unavailable). Identity answers after 1.0 s of a 2.0 s
    deadline, Ticketing is capped at 0.2 s (2.0 - 1.0 - 0.8 reserved) and the catalog has 0.8 s."""
    upstream.delays["/api/v1/internal/auth/introspect"] = 1.0
    upstream.hung.add(SIGNALS)

    response = client_for(upstream, deadline_seconds=2.0, reserve_seconds=0.8).get(
        RECS, headers=HEADERS
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is True
    assert body["signals"]["history"] == "unavailable"
    assert [i["event"]["id"] for i in body["items"]] == [EVENT_ID]


def test_slow_dependencies_whose_timeouts_add_up_are_still_cut_at_the_deadline(
    upstream: Upstream,
):
    """Ticketing and Events both hang and each has a 10 s timeout, so together they would take
    20 s. Each call is capped by what is left, so the request ends near the deadline: 503, as the
    spec says when there is no catalog and no cached copy."""
    upstream.hung.update({SIGNALS, "/api/v1/events"})
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=0.8).get(RECS, headers=HEADERS)
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert elapsed < GENEROUS_BOUND, f"the request took {elapsed:.2f}s; the deadline was 0.8 s"


def test_events_that_does_not_answer_without_a_cached_copy_is_the_specs_503(upstream: Upstream):
    """Spec: catalog unavailable and no cached copy -> 503 (never a hang, never invented events)."""
    upstream.hung.add("/api/v1/events")
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=0.5).get(RECS, headers=HEADERS)
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert elapsed < GENEROUS_BOUND


def test_the_deadline_is_configurable_and_defaults_below_the_gateways_5_seconds():
    default = Settings().request_deadline_seconds
    assert 0 < default < 5.0
    assert default == 4.0
    assert Settings(request_deadline_seconds=1.5).request_deadline_seconds == 1.5


def test_a_deadline_of_zero_disables_it(upstream: Upstream):
    response = client_for(upstream, deadline_seconds=0).get(RECS, headers=HEADERS)
    assert response.status_code == 200


# --- The production numbers on a simulated clock ----------------------------------------------
#
# Deadline 4 s, adapter timeouts 2 s, the default 1 s reserve. Each outbound call advances a
# simulated clock by the time it takes, or by its timeout when it would take longer (and then
# times out, as httpx does), so the scenarios run instantly and the result cannot depend on
# the machine. The adapters, the use case and `deadline` are the real ones.


class SimulatedUpstreams:
    """httpx transport + clock in one: `latency` maps a path prefix to how long the endpoint takes
    in simulated seconds (`math.inf` never answers)."""

    def __init__(self, latency: dict[str, float]) -> None:
        self.now = 1000.0
        self.latency = latency
        self.calls: list[tuple[str, float]] = []  # (path, timeout given)
        self.transport = httpx.MockTransport(self._handle)

    def monotonic(self) -> float:
        return self.now

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        timeout = float(request.extensions["timeout"]["read"])
        self.calls.append((path, timeout))
        takes = next((v for prefix, v in self.latency.items() if path.startswith(prefix)), 0.0)
        if takes > timeout:
            self.now += timeout
            raise httpx.ReadTimeout("simulated", request=request)
        self.now += takes
        return httpx.Response(200, json=Upstream().body(path))

    def served(self) -> list[str]:
        return [path for path, _ in self.calls]


def production_use_case(sim: SimulatedUpstreams) -> RecommendForCustomer:
    clock = FakeClock()
    timeout, transport = 2.0, sim.transport
    return RecommendForCustomer(
        identity=HttpIdentity("http://identity", SERVICE_TOKEN, timeout, transport),
        catalog=HttpCatalog("http://events", timeout, transport),
        signals=HttpPurchaseSignals("http://ticketing", SERVICE_TOKEN, timeout, transport),
        preferences=FakePreferences(clock),
        embeddings=_DisabledEmbedding(),
        embedding_store=FakeEmbeddingStore(),
        cache=NullCache(),
        model="m",
    )


def run_in_production_shape(sim: SimulatedUpstreams, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(deadline, "monotonic", sim.monotonic)
    settings = Settings()
    assert settings.request_deadline_seconds == 4.0  # the production default
    with deadline.request_deadline(settings.request_deadline_seconds):
        return production_use_case(sim)(TOKEN, None, 10)


NEVER = float("inf")
INTROSPECT = "/api/v1/internal/auth/introspect"


def test_production_numbers_a_hung_ticketing_alone_is_cut_by_its_own_timeout(
    monkeypatch: pytest.MonkeyPatch,
):
    """With deadline 4 s and per-call timeouts of 2 s the deadline does not end a single hung
    call: Ticketing's own 2 s timeout does. The deadline matters when calls add up (below)."""
    sim = SimulatedUpstreams({SIGNALS: NEVER})

    result = run_in_production_shape(sim, monkeypatch)

    assert result.outcome == "ok" and result.signals is not None
    assert result.degraded and result.signals.history == "unavailable"
    assert dict(sim.calls)[f"{SIGNALS}/customers/{CUSTOMER}/purchases"] == 2.0
    assert sim.now - 1000.0 == 2.0  # Ticketing 2 s, Identity and Events instant


def test_production_numbers_slow_identity_and_hung_ticketing_still_leave_the_catalog_time(
    monkeypatch: pytest.MonkeyPatch,
):
    """Review U28 I1 with the real numbers: Identity takes 1.9 s (under its 2 s timeout), Ticketing
    never answers, the catalog is not cached. Ticketing is capped at 4 - 1.9 - 1 (reserve) = 1.1 s,
    which leaves 1.0 s: the catalog answers and the response is 200 degraded. Without the reserve
    Ticketing would use 2 s and only 0.1 s would be left for the catalog: a 503."""
    sim = SimulatedUpstreams({INTROSPECT: 1.9, SIGNALS: NEVER, "/api/v1/events": 0.3})

    result = run_in_production_shape(sim, monkeypatch)

    assert result.outcome == "ok", result.outcome
    assert result.degraded and result.signals is not None
    assert result.signals.history == "unavailable"
    assert [i.event.id for i in result.items] == [EVENT_ID]
    ticketing_timeout = dict(sim.calls)[f"{SIGNALS}/customers/{CUSTOMER}/purchases"]
    assert ticketing_timeout == pytest.approx(1.1)
    assert sim.now - 1000.0 == pytest.approx(1.9 + 1.1 + 0.3)
