"""HTTP routes of recommendations and preferences (event-recommendations, customer-preferences,
caching-policy). FastAPI TestClient with the in-memory fakes of `fakes.py` injected through the
`get_services` dependency: no network, no database, no Docker.

Each scenario of the two specs that does not need the full stack has a test named after it.
"""

import json
import logging
import re
from dataclasses import dataclass, field

import httpx
import pytest
from fakes import (
    CUSTOMER,
    ORGANIZER_TOKEN,
    OTHER_CUSTOMER,
    OTHER_TOKEN,
    START,
    TOKEN,
    FakeCache,
    FakeCatalog,
    FakeClock,
    FakeEmbedding,
    FakeEmbeddingStore,
    FakeIdentity,
    FakePreferences,
    FakeSignals,
    make_event,
    purchase,
    toy_vector,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from recommendations_service.adapters.embedding import (
    DisabledEmbedding,
    OpenAICompatibleEmbedding,
)
from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.application.ports import PreferenceRecord
from recommendations_service.application.preferences import ReadPreferences, SavePreferences
from recommendations_service.application.recommend import RecommendForCustomer
from recommendations_service.composition import Services, get_services
from recommendations_service.domain.embedding import EmbeddingPort
from recommendations_service.main import create_app

MODEL = "embeddinggemma:300m"
RECS = "/api/v1/me/recommendations"
PREFS = "/api/v1/me/preferences"
REQUEST_ID = "trace-u10"
ETAG_FORMAT = re.compile(r'"[0-9a-f]{32}"\Z')


@dataclass
class Stack:
    """The fakes behind the routes, and the app that serves them."""

    clock: FakeClock = field(default_factory=FakeClock)
    identity: FakeIdentity = field(default_factory=FakeIdentity)
    catalog: FakeCatalog = field(default_factory=FakeCatalog)
    signals: FakeSignals = field(default_factory=FakeSignals)
    embedding: EmbeddingPort = field(default_factory=FakeEmbedding)
    store: FakeEmbeddingStore = field(default_factory=FakeEmbeddingStore)
    preferences: FakePreferences = field(init=False)
    cache: FakeCache = field(init=False)
    distributed_cache: bool = True

    def __post_init__(self) -> None:
        self.preferences = FakePreferences(self.clock)
        self.cache = FakeCache(self.clock)

    def services(self) -> Services:
        return Services(
            recommend=RecommendForCustomer(
                identity=self.identity,
                catalog=self.catalog,
                signals=self.signals,
                preferences=self.preferences,
                embeddings=self.embedding,
                embedding_store=self.store,
                cache=self.cache,
                model=MODEL,
                clock=self.clock,
            ),
            read_preferences=ReadPreferences(identity=self.identity, store=self.preferences),
            save_preferences=SavePreferences(
                identity=self.identity, store=self.preferences, cache=self.cache
            ),
            cache=self.cache if self.distributed_cache else NullCache(),
        )

    def app(self) -> FastAPI:
        app = create_app()
        app.dependency_overrides[get_services] = self.services
        return app

    def client(self) -> TestClient:
        return TestClient(self.app())

    def nothing_computed(self) -> bool:
        return (
            self.catalog.list_calls == []
            and self.signals.purchase_calls == []
            and self.signals.popularity_calls == []
            and self.embedding.calls == []  # type: ignore[attr-defined]
            and self.store.calls == []
            and self.cache.calls == []
        )


@pytest.fixture
def stack() -> Stack:
    return Stack()


@pytest.fixture
def client(stack: Stack) -> TestClient:
    return stack.client()


def bearer(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def item_ids(response: httpx.Response) -> list[str]:
    return [item["event"]["id"] for item in response.json()["items"]]


def event_ids(*numbers: int) -> list[str]:
    return [make_event(n, "x").id for n in numbers]


def jazz_history(stack: Stack):
    """A customer who bought a jazz night; a blues festival and a football match, equal sales."""
    bought = make_event(1, "Noche de jazz", venue="Club Uno", days=-20)
    festival = make_event(2, "Festival de blues y jazz", venue="Parque", days=12)
    football = make_event(3, "Partido de fútbol", venue="Estadio", days=11)
    stack.catalog.events = [festival, football]
    stack.catalog.details = {bought.id: bought}
    stack.signals.purchases = {CUSTOMER: [purchase(bought, tickets=2)]}
    stack.signals.sales = {festival.id: 7, football.id: 7}
    return bought, festival, football


def simple_catalog(stack: Stack, count: int = 5):
    events = [make_event(n, f"Event {n}", days=n + 1) for n in range(1, count + 1)]
    stack.catalog.events = events
    stack.signals.sales = {events[2].id: 4}
    return events


# --- Event-recommendations: authentication, role, limit ------------------------------------------


# Scenario: Customer receives recommendations
def test_customer_receives_at_most_ten_published_events_that_have_not_started(
    stack: Stack, client: TestClient
):
    stack.catalog.events = [make_event(n, f"Event {n}", days=n - 3) for n in range(1, 30)]

    response = client.get(RECS, headers=bearer())

    assert response.status_code == 200
    body = response.json()
    assert 0 < len(body["items"]) <= 10
    published = {e.id: e for e in stack.catalog.events if e.status == "published"}
    for item in body["items"]:
        assert item["event"]["id"] in published
        assert item["event"]["start_at"] > "2026-12-12T12:00:00Z"
    assert set(body) == {"items", "strategy", "degraded", "signals", "generated_at"}


def test_the_response_follows_the_design_contract(stack: Stack, client: TestClient):
    bought, festival, _football = jazz_history(stack)

    body = client.get(RECS, headers=bearer()).json()

    item = next(i for i in body["items"] if i["event"]["id"] == festival.id)
    assert set(item) == {"event", "score", "reasons"}
    assert item["event"] == {
        "id": festival.id,
        "name": "Festival de blues y jazz",
        "venue": "Parque",
        "start_at": "2026-12-24T12:00:00Z",
        "end_at": "2026-12-24T15:00:00Z",
        "owner_id": festival.owner_id,
    }
    assert isinstance(item["score"], float)
    similar = next(r for r in item["reasons"] if r["kind"] == "similar_to_purchase")
    assert (similar["event_id"], similar["event_name"]) == (bought.id, bought.name)
    assert body["strategy"] == "hybrid"
    assert body["degraded"] is False
    assert body["signals"] == {
        "semantic": "ok",
        "lexical": "ok",
        "history": "ok",
        "popularity": "ok",
        "preferences": "ok",
    }
    assert body["generated_at"] == "2026-12-12T12:00:00Z"


def test_a_successful_response_is_private_and_revalidated(stack: Stack, client: TestClient):
    simple_catalog(stack)
    response = client.get(RECS, headers=bearer())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["vary"] == "Authorization"
    assert ETAG_FORMAT.match(response.headers["etag"])
    assert response.headers["content-type"].startswith("application/json")


def test_the_limit_defaults_to_ten_and_is_honoured_up_to_twenty(stack: Stack, client: TestClient):
    stack.catalog.events = [make_event(n, f"Event {n}") for n in range(1, 40)]
    assert len(client.get(RECS, headers=bearer()).json()["items"]) == 10
    assert len(client.get(RECS, params={"limit": 20}, headers=bearer()).json()["items"]) == 20
    assert len(client.get(RECS, params={"limit": 1}, headers=bearer()).json()["items"]) == 1
    assert len(client.get(RECS, params={"limit": 3}, headers=bearer()).json()["items"]) == 3


# Scenario: Limit above the maximum
@pytest.mark.parametrize("limit", ["50", "21", "0", "-1", "abc", ""])
def test_a_limit_outside_1_to_20_is_422_and_computes_nothing(
    stack: Stack, client: TestClient, limit: str
):
    stack.catalog.events = [make_event(1, "Jazz")]
    response = client.get(RECS, params={"limit": limit}, headers=bearer())
    assert response.status_code == 422
    assert stack.identity.calls == []
    assert stack.nothing_computed()


# Scenario: Account without the customer role
def test_a_non_customer_gets_403_and_nothing_is_computed(stack: Stack, client: TestClient):
    stack.catalog.events = [make_event(1, "Jazz")]
    response = client.get(RECS, headers=bearer(ORGANIZER_TOKEN))
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert "www-authenticate" not in response.headers
    assert "items" not in response.json()
    assert stack.nothing_computed()


# Scenario: Missing or rejected bearer
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer rejected-token"},
    ],
    ids=["missing", "basic", "bearer-without-token", "empty-token", "rejected"],
)
def test_a_missing_or_rejected_bearer_is_401_with_www_authenticate(
    stack: Stack, client: TestClient, headers: dict[str, str]
):
    stack.catalog.events = [make_event(1, "Jazz")]
    response = client.get(RECS, headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["cache-control"] == "no-store"
    assert stack.catalog.list_calls == []
    assert stack.signals.purchase_calls == []


def test_a_missing_bearer_is_401_even_with_an_invalid_limit(client: TestClient):
    response = client.get(RECS, params={"limit": 50})
    assert response.status_code == 401


def test_a_conditional_request_without_a_bearer_is_never_a_304(stack: Stack, client: TestClient):
    simple_catalog(stack)
    etag = client.get(RECS, headers=bearer()).headers["etag"]
    response = client.get(RECS, headers={"If-None-Match": etag})
    assert response.status_code == 401


# Scenario: Identity unavailable
def test_identity_unavailable_is_503_without_internals_and_never_authenticates(
    stack: Stack, client: TestClient
):
    stack.identity.down = True
    stack.catalog.events = [make_event(1, "Jazz")]
    response = client.get(RECS, headers=bearer())
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": "Recommendations are temporarily unavailable"}
    assert stack.nothing_computed()


# Scenario: Events catalog unavailable without a cached copy
def test_events_down_without_a_catalog_copy_is_503_without_inventing_events(
    stack: Stack, client: TestClient
):
    stack.catalog.events = [make_event(1, "Jazz")]
    stack.catalog.outcome = "unavailable"
    response = client.get(RECS, headers=bearer())
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": "Recommendations are temporarily unavailable"}
    assert "etag" not in response.headers


def test_a_503_body_holds_no_internals(stack: Stack, client: TestClient):
    stack.catalog.outcome = "unavailable"
    text = client.get(RECS, headers=bearer()).text.lower()
    for internal in ("traceback", "events", "identity", "ticketing", "http://", "timeout"):
        assert internal not in text


def test_events_down_with_a_catalog_copy_still_answers(stack: Stack, client: TestClient):
    stack.catalog.events = [make_event(1, "Jazz"), make_event(2, "Tango")]
    assert client.get(RECS, headers=bearer()).status_code == 200
    stack.catalog.outcome = "unavailable"
    stack.clock.advance(30)
    response = client.get(RECS, headers=bearer())
    assert response.status_code == 200
    assert len(item_ids(response)) == 2


# --- Bought and unavailable events ----------------------------------------------------------------


# Scenario: Event bought moments earlier
def test_an_event_bought_moments_earlier_is_not_recommended(stack: Stack, client: TestClient):
    events = simple_catalog(stack)
    first = client.get(RECS, headers=bearer())
    bought = item_ids(first)[0]
    assert bought in [e.id for e in events]
    stack.signals.purchases = {CUSTOMER: [purchase(bought, days_ago=0)]}

    second = client.get(RECS, headers=bearer())

    assert second.status_code == 200
    assert bought not in item_ids(second)
    assert len(item_ids(second)) == len(events) - 1


# Scenario: Event already started
def test_an_event_that_has_started_is_not_recommended_even_if_the_list_is_cached(
    stack: Stack, client: TestClient
):
    soon = make_event(1, "Soon", days=0.001)  # starts about 86 s from now
    later = make_event(2, "Later", days=5)
    stack.catalog.events = [soon, later]
    first = client.get(RECS, headers=bearer())
    assert soon.id in item_ids(first)
    stack.clock.advance(100)

    second = client.get(RECS, headers=bearer())

    assert second.headers["x-recommendations-cache"] == "MISS"
    assert item_ids(second) == [later.id]


# Scenario: Event unpublished
def test_an_unpublished_event_is_not_recommended_after_sixty_seconds(
    stack: Stack, client: TestClient
):
    a, b = make_event(1, "Jazz", days=3), make_event(2, "Tango", days=4)
    stack.catalog.events = [a, b]
    assert set(item_ids(client.get(RECS, headers=bearer()))) == {a.id, b.id}
    stack.catalog.events = [b]
    stack.clock.advance(61)

    assert item_ids(client.get(RECS, headers=bearer())) == [b.id]


# --- Ranking ---------------------------------------------------------------------------------------


# Scenario: History drives semantic similarity
def test_history_drives_semantic_similarity(stack: Stack, client: TestClient):
    _, festival, football = jazz_history(stack)
    ids = item_ids(client.get(RECS, headers=bearer()))
    assert ids.index(festival.id) < ids.index(football.id)


# Scenario: Exact names drive lexical similarity
def test_exact_names_drive_lexical_similarity_without_the_semantic_signal(stack: Stack):
    stack.embedding = DisabledEmbedding()
    bought = make_event(1, "Concierto", venue="Teatro Colón", days=-30)
    colon = make_event(2, "Recital", venue="Teatro Colón", days=8)
    other = make_event(3, "Recital", venue="Teatro Opera", days=7)
    stack.catalog.events = [colon, other]
    stack.catalog.details = {bought.id: bought}
    stack.signals.purchases = {CUSTOMER: [purchase(bought)]}

    response = stack.client().get(RECS, headers=bearer())

    assert item_ids(response) == [colon.id, other.id]
    assert response.json()["signals"]["semantic"] == "disabled"


# Scenario: Preferences drive similarity without history
def test_preferences_drive_similarity_without_history(stack: Stack, client: TestClient):
    opera = make_event(1, "Gala de ópera", days=5)
    comedy = make_event(2, "Noche de stand-up comedy", days=6)
    stack.catalog.events = [opera, comedy]
    stack.signals.sales = {opera.id: 4, comedy.id: 4}
    saved = client.put(PREFS, json={"text": "stand-up comedy"}, headers=bearer())
    assert saved.status_code == 200

    response = client.get(RECS, headers=bearer())

    assert item_ids(response) == [comedy.id, opera.id]
    assert response.json()["strategy"] == "hybrid"


# Scenario: New customer
def test_a_new_customer_gets_events_by_tickets_sold_with_the_popularity_strategy(
    stack: Stack, client: TestClient
):
    a, b, c = make_event(1, "A", days=3), make_event(2, "B", days=2), make_event(3, "C", days=1)
    stack.catalog.events = [a, b, c]
    stack.signals.sales = {a.id: 5, b.id: 50, c.id: 20}

    body = client.get(RECS, headers=bearer()).json()

    assert [i["event"]["id"] for i in body["items"]] == [b.id, c.id, a.id]
    assert body["strategy"] == "popularity"


# Scenario: Near-duplicate events (text clones plus a distinct, equally relevant event)
def test_near_duplicate_events_leave_room_for_a_distinct_relevant_event(stack: Stack):
    stack.embedding = DisabledEmbedding()
    base = "orquesta sinfonica beethoven sala principal"
    clones = [
        make_event(1, base, venue="V0", owner="o0", days=1),
        make_event(2, base + " gala", venue="V0", owner="o0", days=2),
        make_event(3, base + " noche", venue="V0", owner="o0", days=3),
    ]
    ballet = make_event(
        4,
        "ballet tchaikovsky",
        venue="V2",
        owner="o2",
        description="temporada completa de danza",
        days=5,
    )
    orchestra = make_event(8, "orquesta sinfonica beethoven", venue="V8", owner="o8", days=-5)
    dancing = make_event(9, "ballet clasico tchaikovsky", venue="V9", owner="o9", days=-6)
    stack.catalog.events = [*clones, ballet]
    stack.catalog.details = {orchestra.id: orchestra, dancing.id: dancing}
    stack.signals.purchases = {
        CUSTOMER: [purchase(orchestra, days_ago=5), purchase(dancing, days_ago=6)]
    }

    response = stack.client().get(RECS, params={"limit": 3}, headers=bearer())

    assert ballet.id in item_ids(response)
    assert len(item_ids(response)) == 3


# Scenario: Weakly relevant event does not displace a strong one
def test_a_weakly_relevant_event_does_not_displace_a_strong_one(stack: Stack):
    stack.embedding = DisabledEmbedding()
    same = "orquesta sinfonica beethoven sala principal"
    clones = [make_event(n, same, days=n) for n in (1, 2, 3)]
    other = make_event(4, "orquesta mozart", description="cuerdas", venue="Sala", owner="o", days=5)
    past = make_event(9, "orquesta sinfonica beethoven", days=-5)
    stack.catalog.events = [*clones, other]
    stack.catalog.details = {past.id: past}
    stack.signals.purchases = {CUSTOMER: [purchase(past, days_ago=5)]}

    response = stack.client().get(RECS, params={"limit": 3}, headers=bearer())

    assert item_ids(response) == [c.id for c in clones]


# --- Reasons ---------------------------------------------------------------------------------------


# Scenario: Reason names the purchased event
def test_a_reason_names_the_purchased_event(stack: Stack, client: TestClient):
    bought, festival, _ = jazz_history(stack)
    body = client.get(RECS, headers=bearer()).json()
    item = next(i for i in body["items"] if i["event"]["id"] == festival.id)
    similar = [r for r in item["reasons"] if r["kind"] == "similar_to_purchase"]
    assert [(r["event_id"], r["event_name"]) for r in similar] == [(bought.id, bought.name)]


def test_a_preference_reason_lists_the_shared_terms(stack: Stack, client: TestClient):
    stack.catalog.events = [make_event(1, "Noche de stand-up comedy", days=6)]
    client.put(PREFS, json={"text": "stand-up comedy"}, headers=bearer())
    (item,) = client.get(RECS, headers=bearer()).json()["items"]
    (reason,) = [r for r in item["reasons"] if r["kind"] == "matches_preferences"]
    assert reason["terms"]


# Scenario: Reason for a cold start
def test_a_cold_start_with_sales_gives_every_item_the_popular_reason(
    stack: Stack, client: TestClient
):
    events = [make_event(n, f"E{n}", days=n) for n in range(1, 5)]
    stack.catalog.events = events
    stack.signals.sales = {e.id: 10 - n for n, e in enumerate(events)}
    items = client.get(RECS, headers=bearer()).json()["items"]
    assert items
    assert all("popular" in {r["kind"] for r in i["reasons"]} for i in items)


# Scenario: Reason when nothing has sold
def test_without_sales_every_item_is_starting_soon_and_none_is_popular(
    stack: Stack, client: TestClient
):
    stack.catalog.events = [make_event(n, f"E{n}", days=10 - n) for n in range(1, 5)]
    items = client.get(RECS, headers=bearer()).json()["items"]
    assert items
    assert all([r["kind"] for r in i["reasons"]] == ["starting_soon"] for i in items)


# --- Degraded operation ----------------------------------------------------------------------------


# Scenario: Embedding provider unavailable
def test_embedding_provider_timeout_is_200_degraded_with_semantic_unavailable(stack: Stack):
    emb = FakeEmbedding()
    emb.reason = "timeout"
    stack.embedding = emb
    bought = make_event(1, "Concierto", venue="Teatro Colón", days=-30)
    colon = make_event(2, "Recital", venue="Teatro Colón", days=8)
    other = make_event(3, "Recital", venue="Teatro Opera", days=7)
    popular = make_event(4, "Feria", venue="Predio", days=9)
    stack.catalog.events = [colon, other, popular]
    stack.catalog.details = {bought.id: bought}
    stack.signals.purchases = {CUSTOMER: [purchase(bought)]}
    stack.signals.sales = {popular.id: 30}

    response = stack.client().get(RECS, headers=bearer())

    assert response.status_code == 200
    body = response.json()
    assert body["degraded"] is True
    assert body["signals"]["semantic"] == "unavailable"
    assert (body["signals"]["lexical"], body["signals"]["popularity"]) == ("ok", "ok")
    ids = item_ids(response)
    assert ids.index(colon.id) < ids.index(other.id)
    assert popular.id in ids


def test_a_provider_disabled_by_configuration_is_degraded_with_semantic_disabled(stack: Stack):
    stack.embedding = DisabledEmbedding()
    simple_catalog(stack)
    body = stack.client().get(RECS, headers=bearer()).json()
    assert body["degraded"] is True
    assert body["signals"]["semantic"] == "disabled"


# Scenario: Ticketing signals unavailable
def test_ticketing_down_is_200_degraded_with_history_and_popularity_unavailable(
    stack: Stack, client: TestClient
):
    soon = make_event(1, "Feria", days=2)
    jazz = make_event(2, "Festival de jazz", days=9)
    later = make_event(3, "Muestra", days=20)
    stack.catalog.events = [later, jazz, soon]
    stack.preferences.records[CUSTOMER] = PreferenceRecord("jazz", START)
    stack.signals.purchases_outcome = "unavailable"
    stack.signals.popularity_outcome = "unavailable"

    response = client.get(RECS, headers=bearer())

    assert response.status_code == 200
    assert item_ids(response) == [jazz.id, soon.id, later.id]
    body = response.json()
    assert body["degraded"] is True
    assert (body["signals"]["history"], body["signals"]["popularity"]) == (
        "unavailable",
        "unavailable",
    )


# --- The cache header ------------------------------------------------------------------------------


def test_x_recommendations_cache_reports_miss_then_hit_then_bypass(
    stack: Stack, client: TestClient
):
    simple_catalog(stack)
    first = client.get(RECS, headers=bearer())
    second = client.get(RECS, headers=bearer())
    stack.cache.fail = True
    third = client.get(RECS, headers=bearer())

    assert first.headers["x-recommendations-cache"] == "MISS"
    assert second.headers["x-recommendations-cache"] == "HIT"
    assert third.headers["x-recommendations-cache"] == "BYPASS"
    assert third.status_code == 200
    assert second.json() == first.json()


def test_without_a_distributed_cache_the_header_is_bypass(stack: Stack):
    stack.distributed_cache = False
    simple_catalog(stack)
    response = stack.client().get(RECS, headers=bearer())
    assert response.headers["x-recommendations-cache"] == "BYPASS"


# Scenario: Preferences change after a cached response
def test_saved_preferences_are_used_by_the_next_response_not_a_cached_list(
    stack: Stack, client: TestClient
):
    opera = make_event(1, "Gala de ópera", days=5)
    comedy = make_event(2, "Noche de stand-up comedy", days=9)
    stack.catalog.events = [opera, comedy]
    stack.signals.sales = {opera.id: 4, comedy.id: 4}
    first = client.get(RECS, headers=bearer())
    assert client.get(RECS, headers=bearer()).headers["x-recommendations-cache"] == "HIT"
    assert item_ids(first) == [opera.id, comedy.id]  # earlier start wins the tie

    assert client.put(PREFS, json={"text": "stand-up comedy"}, headers=bearer()).status_code == 200
    after = client.get(RECS, headers=bearer())

    assert after.headers["x-recommendations-cache"] == "MISS"
    assert item_ids(after) == [comedy.id, opera.id]


# --- ETag and 304 ----------------------------------------------------------------------------------


def test_the_etag_ignores_generated_at(stack: Stack):
    stack.cache.fail = True  # every request is computed afresh, with a new generated_at
    simple_catalog(stack)
    client = stack.client()
    first = client.get(RECS, headers=bearer())
    stack.clock.advance(5)
    second = client.get(RECS, headers=bearer())

    assert first.json()["generated_at"] != second.json()["generated_at"]
    assert first.headers["etag"] == second.headers["etag"]


def test_the_etag_changes_when_the_items_change(stack: Stack, client: TestClient):
    events = simple_catalog(stack)
    first = client.get(RECS, headers=bearer())
    stack.signals.purchases = {CUSTOMER: [purchase(events[0], days_ago=0)]}
    second = client.get(RECS, headers=bearer())
    assert first.headers["etag"] != second.headers["etag"]


def test_the_etag_changes_when_the_signals_change(stack: Stack, client: TestClient):
    simple_catalog(stack)
    first = client.get(RECS, headers=bearer())
    stack.signals.purchases_outcome = "unavailable"
    stack.signals.popularity_outcome = "unavailable"
    stack.cache.entries.clear()
    second = client.get(RECS, headers=bearer())
    assert second.json()["signals"]["history"] == "unavailable"
    assert first.headers["etag"] != second.headers["etag"]


def test_the_etag_is_the_same_for_equal_results_of_different_customers(stack: Stack):
    simple_catalog(stack)
    client = stack.client()
    a = client.get(RECS, headers=bearer(TOKEN))
    b = client.get(RECS, headers=bearer(OTHER_TOKEN))
    assert OTHER_CUSTOMER != CUSTOMER
    assert a.headers["etag"] == b.headers["etag"]


@pytest.mark.parametrize(
    "build",
    [
        lambda e: e,
        lambda e: f"W/{e}",
        lambda e: f'"nothing", {e}',
        lambda e: f'"nothing" , W/{e} , "other"',
        lambda e: "*",
    ],
    ids=["strong", "weak", "list", "weak-in-a-list", "star"],
)
def test_a_matching_if_none_match_is_304_with_the_same_headers_and_no_body(
    stack: Stack, client: TestClient, build
):
    simple_catalog(stack)
    first = client.get(RECS, headers=bearer())

    response = client.get(RECS, headers={**bearer(), "If-None-Match": build(first.headers["etag"])})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == first.headers["etag"]
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["vary"] == "Authorization"
    assert response.headers["x-recommendations-cache"] == "HIT"


def test_if_none_match_sent_on_two_header_lines_is_read_as_one_list(
    stack: Stack, client: TestClient
):
    """RFC 9110 5.3: repeated header lines are one comma-joined list, so the matching tag may be
    on any line, not only on the first."""
    simple_catalog(stack)
    etag = client.get(RECS, headers=bearer()).headers["etag"]

    response = client.get(
        RECS,
        headers=[
            ("Authorization", f"Bearer {TOKEN}"),
            ("If-None-Match", '"nothing"'),
            ("If-None-Match", etag),
        ],
    )

    assert response.status_code == 304
    assert response.headers["etag"] == etag


@pytest.mark.parametrize("value", ['"0000"', '"nothing", "else"', "garbage", "", "W/"], ids=str)
def test_a_non_matching_if_none_match_is_200(stack: Stack, client: TestClient, value: str):
    simple_catalog(stack)
    response = client.get(RECS, headers={**bearer(), "If-None-Match": value})
    assert response.status_code == 200
    assert response.json()["items"]


def test_a_changed_result_is_not_a_304(stack: Stack, client: TestClient):
    events = simple_catalog(stack)
    etag = client.get(RECS, headers=bearer()).headers["etag"]
    stack.signals.purchases = {CUSTOMER: [purchase(events[0], days_ago=0)]}
    response = client.get(RECS, headers={**bearer(), "If-None-Match": etag})
    assert response.status_code == 200


def test_a_304_after_the_clock_moves_on_because_the_etag_ignores_generated_at(stack: Stack):
    stack.cache.fail = True
    simple_catalog(stack)
    client = stack.client()
    etag = client.get(RECS, headers=bearer()).headers["etag"]
    stack.clock.advance(30)
    response = client.get(RECS, headers={**bearer(), "If-None-Match": etag})
    assert response.status_code == 304


# --- Correlation -----------------------------------------------------------------------------------


def test_the_request_id_reaches_every_adapter(stack: Stack, client: TestClient):
    stack.catalog.events = [make_event(1, "Jazz")]
    response = client.get(RECS, headers={**bearer(), "X-Request-ID": REQUEST_ID})
    assert response.headers["x-request-id"] == REQUEST_ID
    assert stack.identity.calls == [(TOKEN, REQUEST_ID)]
    assert stack.catalog.list_calls == [REQUEST_ID]
    assert [c[1] for c in stack.signals.purchase_calls] == [REQUEST_ID]
    assert [c[0] for c in stack.signals.popularity_calls] == [REQUEST_ID]


def test_an_unsafe_request_id_is_replaced_by_the_sanitised_one_everywhere(
    stack: Stack, client: TestClient
):
    stack.catalog.events = [make_event(1, "Jazz")]
    response = client.get(RECS, headers={**bearer(), "X-Request-ID": "bad id;drop"})
    sanitised = response.headers["x-request-id"]
    assert sanitised != "bad id;drop"
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sanitised)
    assert stack.identity.calls == [(TOKEN, sanitised)]
    assert stack.catalog.list_calls == [sanitised]
    assert [c[1] for c in stack.signals.purchase_calls] == [sanitised]


def test_the_request_id_reaches_the_adapters_of_the_preference_routes(
    stack: Stack, client: TestClient
):
    client.put(PREFS, json={"text": "jazz"}, headers={**bearer(), "X-Request-ID": REQUEST_ID})
    client.get(PREFS, headers={**bearer(), "X-Request-ID": REQUEST_ID})
    assert stack.identity.calls == [(TOKEN, REQUEST_ID), (TOKEN, REQUEST_ID)]


# --- Customer-preferences --------------------------------------------------------------------------


# Scenario: No preferences yet
def test_no_preferences_yet_is_200_with_empty_text_and_no_update_time(client: TestClient):
    response = client.get(PREFS, headers=bearer())
    assert response.status_code == 200
    assert response.json() == {"text": "", "updated_at": None}


# Scenario: Save and read back
def test_a_customer_saves_preferences_and_reads_them_back_with_the_save_time(
    stack: Stack, client: TestClient
):
    text = "jazz, blues and independent theatre"
    saved = client.put(PREFS, json={"text": text}, headers=bearer())
    read = client.get(PREFS, headers=bearer())

    assert saved.status_code == 200
    assert saved.json() == {"text": text, "updated_at": "2026-12-12T12:00:00Z"}
    assert read.status_code == 200
    assert read.json() == saved.json()
    assert stack.preferences.records[CUSTOMER].text == text


def test_a_save_replaces_the_previous_text(stack: Stack, client: TestClient):
    client.put(PREFS, json={"text": "jazz"}, headers=bearer())
    stack.clock.advance(60)
    client.put(PREFS, json={"text": "opera"}, headers=bearer())
    assert client.get(PREFS, headers=bearer()).json() == {
        "text": "opera",
        "updated_at": "2026-12-12T12:01:00Z",
    }


def test_exactly_500_characters_are_accepted(client: TestClient):
    text = "ñ" * 500
    assert client.put(PREFS, json={"text": text}, headers=bearer()).status_code == 200
    assert client.get(PREFS, headers=bearer()).json()["text"] == text


# Scenario: Text too long
def test_a_text_of_501_characters_is_422_and_the_saved_text_is_unchanged(
    stack: Stack, client: TestClient
):
    client.put(PREFS, json={"text": "jazz"}, headers=bearer())
    saves = list(stack.preferences.saves)

    response = client.put(PREFS, json={"text": "x" * 501}, headers=bearer())

    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert stack.preferences.saves == saves
    assert client.get(PREFS, headers=bearer()).json()["text"] == "jazz"


@pytest.mark.parametrize(
    "payload",
    [{"text": 123}, {"text": None}, {}, {"other": "x"}, [], "jazz"],
    ids=["number", "null", "empty-object", "wrong-field", "list", "string"],
)
def test_a_malformed_body_is_422_no_store_and_changes_nothing(
    stack: Stack, client: TestClient, payload: object
):
    client.put(PREFS, json={"text": "jazz"}, headers=bearer())
    response = client.put(PREFS, json=payload, headers=bearer())
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert "input" not in response.text
    assert client.get(PREFS, headers=bearer()).json()["text"] == "jazz"


def test_a_body_that_is_not_json_is_422(client: TestClient):
    response = client.put(
        PREFS, content=b"not json", headers={**bearer(), "Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert "not json" not in response.text


def test_text_the_store_cannot_hold_is_422(stack: Stack, client: TestClient):
    response = client.put(PREFS, json={"text": "a\u0000b"}, headers=bearer())
    assert response.status_code == 422
    assert stack.preferences.saves == []


# Scenario: Account without the customer role
@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_a_non_customer_cannot_read_or_save_preferences(
    stack: Stack, client: TestClient, method: str
):
    response = client.request(
        method,
        PREFS,
        headers=bearer(ORGANIZER_TOKEN),
        json={"text": "jazz"} if method == "PUT" else None,
    )
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert stack.preferences.saves == []
    assert stack.preferences.records == {}


# Scenario: Missing or rejected bearer
@pytest.mark.parametrize("method", ["GET", "PUT"])
@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Basic dXNlcjpwYXNz"}, {"Authorization": "Bearer rejected"}],
    ids=["missing", "basic", "rejected"],
)
def test_a_missing_or_rejected_bearer_on_preferences_is_401_and_stores_nothing(
    stack: Stack, client: TestClient, method: str, headers: dict[str, str]
):
    response = client.request(
        method, PREFS, headers=headers, json={"text": "jazz"} if method == "PUT" else None
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["cache-control"] == "no-store"
    assert stack.preferences.saves == []
    assert stack.preferences.records == {}


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_identity_unavailable_on_preferences_is_503_no_store_without_internals(
    stack: Stack, client: TestClient, method: str
):
    stack.identity.down = True
    response = client.request(
        method, PREFS, headers=bearer(), json={"text": "jazz"} if method == "PUT" else None
    )
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": "Preferences are temporarily unavailable"}
    assert stack.preferences.saves == []


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_a_preference_store_outage_is_503_no_store_without_internals(
    stack: Stack, client: TestClient, method: str
):
    stack.preferences.fail = True
    response = client.request(
        method, PREFS, headers=bearer(), json={"text": "jazz"} if method == "PUT" else None
    )
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": "Preferences are temporarily unavailable"}


def test_the_customer_comes_only_from_the_verified_session(stack: Stack, client: TestClient):
    response = client.put(
        PREFS,
        json={"text": "jazz", "customer_id": OTHER_CUSTOMER},
        headers=bearer(TOKEN),
    )
    assert response.status_code == 200
    assert set(stack.preferences.records) == {CUSTOMER}
    assert client.get(PREFS, headers=bearer(OTHER_TOKEN)).json()["text"] == ""
    assert client.put(
        f"{PREFS}/{OTHER_CUSTOMER}", json={"text": "x"}, headers=bearer()
    ).status_code in (
        404,
        405,
    )


# Scenario: Responses are not stored by caches
@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_preference_responses_are_no_store(client: TestClient, method: str):
    response = client.request(
        method, PREFS, headers=bearer(), json={"text": "jazz"} if method == "PUT" else None
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "etag" not in response.headers


# Scenario: Logs omit the text
def test_the_preference_text_is_never_logged(
    stack: Stack, client: TestClient, caplog: pytest.LogCaptureFixture
):
    secret = "my-private-taste-zebra-quartet-7731"
    caplog.set_level(logging.DEBUG)
    stack.catalog.events = [make_event(1, "Noche de jazz", days=4)]

    client.put(PREFS, json={"text": secret}, headers={**bearer(), "X-Request-ID": REQUEST_ID})
    client.get(PREFS, headers=bearer())
    client.get(RECS, headers=bearer())
    client.put(PREFS, json={"text": secret * 30}, headers=bearer())  # too long: 422
    client.put(PREFS, json={"text": secret + "\u0000"}, headers=bearer())  # invalid: 422
    client.put(PREFS, json={"text": [secret]}, headers=bearer())  # malformed: 422
    stack.preferences.fail = True
    client.put(PREFS, json={"text": secret}, headers=bearer())  # store outage: 503

    assert caplog.records
    for record in caplog.records:
        assert secret not in repr(vars(record)), record.name
        assert secret not in record.getMessage()
    audit = [r.getMessage() for r in caplog.records if r.name == "recommendations.http"]
    assert any(
        f"request_id={REQUEST_ID} method=PUT path={PREFS} status=200" in line for line in audit
    )


def test_the_http_audit_logs_method_path_status_and_duration_for_the_routes(
    client: TestClient, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="recommendations.http")
    client.put(PREFS, json={"text": "jazz"}, headers={**bearer(), "X-Request-ID": REQUEST_ID})
    (line,) = [r.getMessage() for r in caplog.records if r.name == "recommendations.http"]
    assert re.fullmatch(
        rf"request_id={REQUEST_ID} method=PUT path={re.escape(PREFS)} status=200 "
        r"duration_ms=\d+\.\d\d",
        line,
    )


# Scenario: External embedding provider
def test_the_provider_gets_the_preference_text_but_no_identity_username_or_token(stack: Stack):
    sent: list[httpx.Request] = []

    def provider(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        texts = json.loads(request.content)["input"]
        data = [{"index": i, "embedding": toy_vector(t)} for i, t in enumerate(texts)]
        return httpx.Response(200, json={"data": data})

    stack.embedding = OpenAICompatibleEmbedding(
        "http://provider.test/v1", MODEL, 768, transport=httpx.MockTransport(provider)
    )
    stack.catalog.events = [make_event(1, "Noche de jazz", days=4)]
    client = stack.client()
    client.put(PREFS, json={"text": "jazz, blues and independent theatre"}, headers=bearer())

    response = client.get(RECS, headers={**bearer(), "X-Request-ID": REQUEST_ID})

    assert response.status_code == 200
    assert response.json()["signals"]["semantic"] == "ok"
    assert sent
    wire = b"\n".join(
        r.url.path.encode() + b"\n" + r.content + b"\n" + str(dict(r.headers)).encode()
        for r in sent
    )
    assert b"jazz, blues and independent theatre" in wire
    for forbidden in (CUSTOMER, TOKEN, REQUEST_ID, "customer"):
        assert forbidden.encode() not in wire, forbidden


# --- Composition -----------------------------------------------------------------------------------


def test_health_needs_no_services():
    app = create_app()

    def broken() -> Services:
        raise AssertionError("health must not build the services")

    app.dependency_overrides[get_services] = broken
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_default_composition_reports_unavailable_without_any_network_call():
    """No credentials configured: Identity fails closed, so the route answers 503."""
    from recommendations_service.composition import build_services
    from recommendations_service.settings import Settings

    services = build_services(Settings())
    app = create_app()
    app.dependency_overrides[get_services] = lambda: services

    response = TestClient(app).get(RECS, headers=bearer())

    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert services.distributed_cache is False
    services.close()


def test_an_unknown_embedding_provider_fails_the_composition_loudly():
    from recommendations_service.composition import build_services
    from recommendations_service.settings import Settings

    with pytest.raises(ValueError):
        build_services(Settings(embedding_provider="mystery"))


def test_the_app_builds_its_services_once_at_startup_from_the_settings():
    from recommendations_service.settings import Settings

    app = create_app(Settings(identity_service_token="", embedding_provider="disabled"))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert isinstance(app.state.services, Services)


def test_a_bad_configuration_stops_the_app_at_startup():
    from recommendations_service.settings import Settings

    app = create_app(Settings(embedding_provider="mystery"))
    with pytest.raises(ValueError), TestClient(app):
        pass
