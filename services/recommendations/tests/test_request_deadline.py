"""The overall request deadline (hardening point 5).

The Gateway gives up on an upstream after 5 s (`proxy_read_timeout 5s`), and the dependencies of
one recommendation request each have their own timeout (2 s, 3 s for the embedding provider), so
their sum could exceed it. `request_deadline_seconds` (default 4 s) bounds the whole request:
every outbound call is capped by what is left, and a call that finds nothing left fails at once
as a timeout. The use case then degrades as the spec says for an unavailable signal, instead of
the Gateway answering 504.

Two levels: the clamp itself, seen through the timeout httpx is given; and the real adapters
against a local stub server whose Ticketing or Events endpoint never answers.
"""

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
from recommendations_service.domain.embedding import QUERY
from recommendations_service.main import create_app
from recommendations_service.settings import Settings

RECS = "/api/v1/me/recommendations"
EVENT_ID = "00000000-0000-4000-8000-000000000001"
OWNER_ID = "00000000-0000-4000-8000-0000000000aa"
SERVICE_TOKEN = "service-token-for-tests"
SIGNALS = "/api/v1/internal/recommendation-signals"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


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


def seen_timeouts() -> tuple[list[dict[str, Any]], httpx.MockTransport]:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.extensions["timeout"]))
        return httpx.Response(200, json={"role": "customer", "id": CUSTOMER})

    return seen, httpx.MockTransport(handler)


def test_an_outbound_call_inside_a_deadline_gets_the_remaining_time_as_its_timeout():
    seen, transport = seen_timeouts()
    identity = HttpIdentity("http://identity", SERVICE_TOKEN, timeout_seconds=2.0, transport=transport)
    with deadline.request_deadline(0.5):
        assert identity.introspect(TOKEN, None).outcome == "ok"
    assert 0 < seen[0]["read"] <= 0.5
    assert 0 < seen[0]["connect"] <= 0.5


def test_an_outbound_call_outside_a_deadline_keeps_its_configured_timeout():
    seen, transport = seen_timeouts()
    identity = HttpIdentity("http://identity", SERVICE_TOKEN, timeout_seconds=2.0, transport=transport)
    assert identity.introspect(TOKEN, None).outcome == "ok"
    assert seen[0]["read"] == 2.0


def test_an_outbound_call_after_the_deadline_is_not_sent():
    seen, transport = seen_timeouts()
    identity = HttpIdentity("http://identity", SERVICE_TOKEN, timeout_seconds=2.0, transport=transport)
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

    `delays` maps a path prefix to the seconds the endpoint waits before it answers; a long delay
    is a dependency that does not answer within the deadline."""

    delays: dict[str, float] = field(default_factory=dict)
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
            payload = _json(state.body(path))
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
    server.shutdown()
    server.server_close()


def _json(value: object) -> bytes:
    import json

    return json.dumps(value).encode()


def client_for(
    upstream: Upstream,
    *,
    deadline_seconds: float,
    cache: Any = None,
    clock: FakeClock | None = None,
) -> TestClient:
    clock = clock or FakeClock()
    identity = HttpIdentity(upstream.url, SERVICE_TOKEN, timeout_seconds=2.0)
    catalog = HttpCatalog(upstream.url, timeout_seconds=2.0)
    signals = HttpPurchaseSignals(upstream.url, SERVICE_TOKEN, timeout_seconds=2.0)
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
        from recommendations_service.domain.embedding import EmbeddingResult

        return EmbeddingResult.unavailable("disabled")


def test_the_fast_path_is_unchanged_by_the_deadline(upstream: Upstream):
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=4.0).get(
        RECS, headers=HEADERS
    )
    assert response.status_code == 200
    body = response.json()
    assert [i["event"]["id"] for i in body["items"]] == [EVENT_ID]
    assert body["signals"]["history"] == "ok" and body["signals"]["popularity"] == "ok"
    assert time.monotonic() - started < 2.0


def test_ticketing_that_does_not_answer_degrades_the_response_at_the_deadline(
    upstream: Upstream,
):
    """Spec: Ticketing signals unavailable -> 200, degraded, history unavailable.

    The catalog and the popularity figures are cached (the usual state: 60 s and 5 min copies), so the only slow dependency is
    Ticketing, whose own timeout (2 s) is longer than the deadline (0.6 s): the call is cut at
    the deadline, not at its own timeout."""
    clock = FakeClock()
    cache = FakeCache(clock)
    warm = client_for(upstream, deadline_seconds=4.0, cache=cache, clock=clock)
    assert warm.get(RECS, headers=HEADERS).status_code == 200  # primes the catalog copy
    upstream.delays[SIGNALS] = 3.0  # Ticketing's private signals hang
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=0.6, cache=cache, clock=clock).get(
        RECS, headers=HEADERS
    )
    elapsed = time.monotonic() - started
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is True
    assert body["signals"]["history"] == "unavailable"
    assert body["signals"]["popularity"] == "ok"  # the figures are cached (5 min) from the warm call
    assert [i["event"]["id"] for i in body["items"]] == [EVENT_ID]  # still ranked
    assert 0.5 < elapsed < 1.5, f"the request took {elapsed:.2f}s; the deadline was 0.6 s"


def test_slow_dependencies_whose_timeouts_add_up_are_still_cut_at_the_deadline(
    upstream: Upstream,
):
    """Ticketing and Events each stay under their own 2 s timeout but together exceed the
    deadline. Each call is capped by what is left, so the request ends near the deadline."""
    upstream.delays[SIGNALS] = 0.5
    upstream.delays["/api/v1/events"] = 0.5
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=0.7).get(
        RECS, headers=HEADERS
    )
    elapsed = time.monotonic() - started
    assert response.status_code in (200, 503)
    assert elapsed < 1.5, f"the request took {elapsed:.2f}s; the deadline was 0.7 s"


def test_events_that_does_not_answer_without_a_cached_copy_is_the_specs_503(upstream: Upstream):
    """Spec: catalog unavailable and no cached copy -> 503 (never a hang, never invented events)."""
    upstream.delays["/api/v1/events"] = 3.0
    started = time.monotonic()
    response = client_for(upstream, deadline_seconds=0.5).get(
        RECS, headers=HEADERS
    )
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert elapsed < 1.5


def test_the_deadline_is_configurable_and_defaults_below_the_gateways_5_seconds():
    default = Settings().request_deadline_seconds
    assert 0 < default < 5.0
    assert default == 4.0
    assert Settings(request_deadline_seconds=1.5).request_deadline_seconds == 1.5


def test_a_deadline_of_zero_disables_it(upstream: Upstream):
    response = client_for(upstream, deadline_seconds=0).get(
        RECS, headers=HEADERS
    )
    assert response.status_code == 200
