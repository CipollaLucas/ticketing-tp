"""recommend_for_customer with fakes of every port (event-recommendations, caching-policy).

No network and no database: Identity, Events, Ticketing, the provider, the stores and the cache
are the in-memory fakes of `fakes.py`.
"""

from dataclasses import dataclass, field

import pytest
from fakes import (
    CUSTOMER,
    ORGANIZER_TOKEN,
    OTHER_TOKEN,
    REQUEST_ID,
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
)

from recommendations_service.adapters.embedding import DisabledEmbedding
from recommendations_service.application.embedding_keys import (
    PROMPT_VERSION,
    content_sha256,
    event_document,
)
from recommendations_service.application.ports import (
    EmbeddingKey,
    PreferenceRecord,
    PurchasesResult,
)
from recommendations_service.application.recommend import (
    RecommendationResult,
    RecommendForCustomer,
)
from recommendations_service.domain.embedding import document_text

MODEL = "embeddinggemma:300m"


@dataclass
class World:
    clock: FakeClock = field(default_factory=FakeClock)
    identity: FakeIdentity = field(default_factory=FakeIdentity)
    catalog: FakeCatalog = field(default_factory=FakeCatalog)
    signals: FakeSignals = field(default_factory=FakeSignals)
    embedding: FakeEmbedding = field(default_factory=FakeEmbedding)
    store: FakeEmbeddingStore = field(default_factory=FakeEmbeddingStore)
    preferences: FakePreferences = field(init=False)
    cache: FakeCache = field(init=False)

    def __post_init__(self) -> None:
        self.preferences = FakePreferences(self.clock)
        self.cache = FakeCache(self.clock)

    def use_case(self, model: str = MODEL) -> RecommendForCustomer:
        return RecommendForCustomer(
            identity=self.identity,
            catalog=self.catalog,
            signals=self.signals,
            preferences=self.preferences,
            embeddings=self.embedding,
            embedding_store=self.store,
            cache=self.cache,
            model=model,
            clock=self.clock,
        )

    def run(self, token: str = TOKEN, limit: int = 10, model: str = MODEL) -> RecommendationResult:
        return self.use_case(model)(token, REQUEST_ID, limit)


@pytest.fixture
def world() -> World:
    return World()


def ids(result: RecommendationResult) -> list[str]:
    return [item.event.id for item in result.items]


def kinds(result: RecommendationResult) -> list[set[str]]:
    return [{reason.kind for reason in item.reasons} for item in result.items]


def nothing_computed(world: World) -> bool:
    return (
        world.catalog.list_calls == []
        and world.signals.purchase_calls == []
        and world.signals.popularity_calls == []
        and world.embedding.calls == []
        and world.store.calls == []
        and world.cache.calls == []
    )


# --- Authentication and the limit ------------------------------------------------------------


# Scenario: Missing or rejected bearer
@pytest.mark.parametrize("token", ["", "rejected"])
def test_a_missing_or_rejected_bearer_is_unauthenticated_and_computes_nothing(
    world: World, token: str
):
    world.catalog.events = [make_event(1, "Jazz")]
    result = world.run(token=token)
    assert (result.outcome, result.items) == ("unauthenticated", ())
    assert nothing_computed(world)


# Scenario: Account without the customer role
def test_a_non_customer_is_denied_and_computes_nothing(world: World):
    world.catalog.events = [make_event(1, "Jazz")]
    result = world.run(token=ORGANIZER_TOKEN)
    assert (result.outcome, result.items) == ("denied", ())
    assert nothing_computed(world)


# Scenario: Identity unavailable
def test_identity_unavailable_is_unavailable_and_never_authenticates(world: World):
    world.identity.down = True
    world.catalog.events = [make_event(1, "Jazz")]
    result = world.run()
    assert (result.outcome, result.items, result.signals) == ("unavailable", (), None)
    assert nothing_computed(world)


# Scenario: Limit above the maximum
@pytest.mark.parametrize("limit", [0, -1, 21, 50])
def test_a_limit_outside_1_to_20_is_invalid_and_computes_nothing(world: World, limit: int):
    world.catalog.events = [make_event(1, "Jazz")]
    result = world.run(limit=limit)
    assert result.outcome == "invalid_limit"
    assert world.identity.calls == []
    assert nothing_computed(world)


# Scenario: Customer receives recommendations
def test_customer_receives_at_most_ten_published_events_that_have_not_started(world: World):
    world.catalog.events = [make_event(n, f"Event {n}", days=n - 3) for n in range(1, 30)]
    result = world.run()

    assert result.outcome == "ok"
    assert 0 < len(result.items) <= 10
    assert all(item.event.status == "published" for item in result.items)
    assert all(item.event.start_at > world.clock.now for item in result.items)
    assert result.generated_at == world.clock.now


def test_limit_is_honoured_up_to_twenty(world: World):
    world.catalog.events = [make_event(n, f"Event {n}") for n in range(1, 40)]
    assert len(world.run(limit=20).items) == 20
    assert len(world.run(limit=1).items) == 1


def test_every_call_forwards_the_request_id(world: World):
    world.catalog.events = [make_event(1, "Jazz")]
    world.run()
    assert world.identity.calls == [(TOKEN, REQUEST_ID)]
    assert world.catalog.list_calls == [REQUEST_ID]
    assert [c[1] for c in world.signals.purchase_calls] == [REQUEST_ID]
    assert world.signals.popularity_calls == [(REQUEST_ID, 90, 500)]


def test_purchases_are_read_for_the_verified_customer_only(world: World):
    world.catalog.events = [make_event(1, "Jazz")]
    world.run()
    assert world.signals.purchase_calls == [(CUSTOMER, REQUEST_ID, 50)]


# --- Catalog availability ---------------------------------------------------------------------


# Scenario: Events catalog unavailable without a cached copy
def test_events_down_without_a_catalog_copy_is_unavailable_without_inventing_events(
    world: World,
):
    world.catalog.events = [make_event(1, "Jazz")]
    world.catalog.outcome = "unavailable"
    result = world.run()
    assert result.outcome == "unavailable"
    assert result.items == ()
    assert world.embedding.non_empty_calls() == []


def test_events_down_with_a_catalog_copy_answers_from_the_copy(world: World):
    world.catalog.events = [make_event(1, "Jazz"), make_event(2, "Tango")]
    world.run()  # stores the copy
    world.catalog.outcome = "unavailable"
    world.clock.advance(30)

    result = world.run()

    assert result.outcome == "ok"
    assert sorted(ids(result)) == sorted(e.id for e in world.catalog.events)
    assert len(world.catalog.list_calls) == 1


def test_an_empty_catalog_is_ok_with_no_items(world: World):
    result = world.run()
    assert (result.outcome, result.items) == ("ok", ())


# --- Cold start --------------------------------------------------------------------------------


# Scenario: New customer
def test_new_customer_gets_events_by_tickets_sold_with_the_popularity_strategy(world: World):
    a, b, c = make_event(1, "A", days=3), make_event(2, "B", days=2), make_event(3, "C", days=1)
    world.catalog.events = [a, b, c]
    world.signals.sales = {a.id: 5, b.id: 50, c.id: 20}

    result = world.run()

    assert ids(result) == [b.id, c.id, a.id]
    assert result.strategy == "popularity"


# Scenario: Reason for a cold start
def test_cold_start_with_sales_gives_every_item_the_popular_reason(world: World):
    events = [make_event(n, f"E{n}", days=n) for n in range(1, 5)]
    world.catalog.events = events
    world.signals.sales = {e.id: 10 - n for n, e in enumerate(events)}
    result = world.run()
    assert result.items
    assert all("popular" in k for k in kinds(result))


# Scenario: Reason when nothing has sold
def test_cold_start_without_sales_orders_by_start_and_says_starting_soon(world: World):
    events = [make_event(n, f"E{n}", days=10 - n) for n in range(1, 5)]
    world.catalog.events = events
    result = world.run()
    assert ids(result) == [e.id for e in sorted(events, key=lambda e: e.start_at)]
    assert all(k == {"starting_soon"} for k in kinds(result))


# --- The semantic signal: content keys, missing vectors only, SQL ranking ------------------------


def jazz_history(world: World):
    """A customer who bought a jazz night; a blues festival and a football match, equal sales."""
    bought = make_event(1, "Noche de jazz", venue="Club Uno", days=-20)
    festival = make_event(2, "Festival de blues y jazz", venue="Parque", days=12)
    football = make_event(3, "Partido de fútbol", venue="Estadio", days=11)
    world.catalog.events = [festival, football]
    world.catalog.details = {bought.id: bought}
    world.signals.purchases = {CUSTOMER: [purchase(bought, tickets=2)]}
    world.signals.sales = {festival.id: 7, football.id: 7}
    return bought, festival, football


def test_content_sha256_hashes_the_model_the_prompt_version_and_the_raw_text(monkeypatch):
    raw = document_text("Noche de jazz", "Club Uno", "Cuarteto en vivo")
    key = content_sha256(MODEL, raw)
    assert len(key) == 64
    assert key == content_sha256(MODEL, raw)
    assert key != content_sha256("other-model", raw)
    assert key != content_sha256(MODEL, raw + ".")
    assert key != content_sha256(MODEL, "title: " + raw)  # the prompt is not part of the text
    monkeypatch.setattr(
        "recommendations_service.application.embedding_keys.PROMPT_VERSION", PROMPT_VERSION + "x"
    )
    assert content_sha256(MODEL, raw) != key


def test_events_are_embedded_as_raw_text_and_stored_under_its_content_key(world: World):
    bought, festival, football = jazz_history(world)
    world.run()

    documents = world.embedding.texts("document")
    expected = {event_document(e) for e in (bought, festival, football)}
    assert set(documents) == expected
    assert all(not t.startswith("title: ") for t in documents)
    assert event_document(festival) == document_text(
        festival.name, festival.venue, festival.description
    )
    stored = {key for (model, key) in world.store.rows}
    assert stored == {
        EmbeddingKey(e.id, content_sha256(MODEL, event_document(e)))
        for e in (bought, festival, football)
    }
    assert {model for (model, _) in world.store.rows} == {MODEL}


def test_only_missing_vectors_are_embedded(world: World):
    jazz_history(world)
    world.run()
    first = len(world.embedding.texts("document"))
    world.cache.entries.clear()

    world.run()

    assert first == 3
    assert len(world.embedding.texts("document")) == 3  # nothing new on the second request


def test_a_changed_description_is_a_new_key_and_is_embedded_again(world: World):
    _bought, festival, football = jazz_history(world)
    world.run()
    changed = make_event(2, festival.name, venue=festival.venue, description="Nuevo", days=12)
    world.catalog.events = [changed, football]
    world.cache.entries.clear()

    world.run()

    assert world.embedding.texts("document")[-1] == event_document(changed)


def test_missing_vectors_are_embedded_in_batches_of_at_most_64(world: World):
    world.catalog.events = [make_event(n, f"Jazz {n}", days=n) for n in range(1, 71)]
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz")
    world.run()
    sizes = [len(texts) for texts, kind in world.embedding.calls if kind == "document" and texts]
    assert sizes == [64, 6]
    assert len(world.store.rows) == 70


def test_a_failed_batch_stops_embedding_keeps_what_was_stored_and_degrades(world: World):
    world.catalog.events = [make_event(n, f"Jazz {n}", days=n) for n in range(1, 71)]
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz")
    world.embedding.fail_from_call = 2  # the 1st batch (call 1) works, the 2nd (call 2) times out
    result = world.run()
    assert result.outcome == "ok"
    assert result.signals is not None and result.signals.semantic == "unavailable"
    assert len(world.store.rows) == 64
    assert world.store.rank_limits == []


def test_rank_is_asked_for_every_candidate_once_per_profile_part(world: World):
    jazz_history(world)
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz y blues")
    world.run()
    assert world.store.rank_limits == [2, 2]  # history centroid, then preference query


# Scenario: History drives semantic similarity
def test_history_drives_semantic_similarity(world: World):
    _, festival, football = jazz_history(world)
    result = world.run()
    assert result.signals is not None and result.signals.semantic == "ok"
    assert not result.degraded
    assert ids(result).index(festival.id) < ids(result).index(football.id)


def test_the_semantic_signal_ranks_by_meaning_without_shared_words(world: World):
    bought = make_event(1, "Noche de saxofón", days=-20)
    festival = make_event(2, "Festival de jazz", days=12)
    football = make_event(3, "Partido de fútbol", days=11)  # earlier: wins the ties
    world.catalog.events = [festival, football]
    world.catalog.details = {bought.id: bought}
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}
    world.signals.sales = {festival.id: 3, football.id: 3}

    with_model = world.run()
    # A cold store with the provider down: no vector can be had, so no dense ranking.
    world.embedding.reason = "timeout"
    world.store.rows.clear()
    world.cache.entries.clear()
    without_model = world.run()

    assert ids(with_model)[0] == festival.id
    assert ids(without_model)[0] == football.id


# Scenario: Reason names the purchased event
def test_the_reason_names_the_purchased_event(world: World):
    bought, festival, _ = jazz_history(world)
    result = world.run()
    item = next(i for i in result.items if i.event.id == festival.id)
    similar = [r for r in item.reasons if r.kind == "similar_to_purchase"]
    assert [(r.event_id, r.event_name) for r in similar] == [(bought.id, bought.name)]


# Scenario: Preferences drive similarity without history
def test_preferences_drive_similarity_without_history(world: World):
    opera = make_event(1, "Gala de ópera", days=5)
    comedy = make_event(2, "Noche de stand-up comedy", days=6)
    world.catalog.events = [opera, comedy]
    world.signals.sales = {opera.id: 4, comedy.id: 4}
    world.preferences.records[CUSTOMER] = _prefs(world, "stand-up comedy")

    result = world.run()

    assert ids(result) == [comedy.id, opera.id]
    assert result.strategy == "hybrid"


# Scenario: Same preference text (the provider embeds it once)
def test_the_same_preference_text_is_embedded_once_for_two_customers(world: World):
    from fakes import OTHER_CUSTOMER

    world.catalog.events = [make_event(1, "Jazz", days=3)]
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz y blues")
    world.preferences.records[OTHER_CUSTOMER] = _prefs(world, "jazz y blues")
    world.run()
    world.clock.advance(60 * 60)
    world.run(token=OTHER_TOKEN)

    assert world.embedding.texts("query") == ["jazz y blues"]
    (key,) = [k for k in world.cache.entries if k.startswith("rec:v1:qemb:")]
    assert key == f"rec:v1:qemb:{MODEL}:{content_sha256(MODEL, 'jazz y blues')}"
    assert world.cache.ttls[key] == 24 * 60 * 60


# Scenario: External embedding provider (no customer identity reaches the provider)
def test_the_provider_gets_only_event_text_and_the_preference_text(world: World):
    jazz_history(world)
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz y blues")
    world.run()
    sent = " ".join(world.embedding.texts())
    assert world.embedding.texts("query") == ["jazz y blues"]
    for secret in (CUSTOMER, TOKEN, REQUEST_ID):
        assert secret not in sent


# --- Degraded operation ------------------------------------------------------------------------


# Scenario: Embedding provider unavailable (times out)
def test_provider_timeout_ranks_by_lexical_and_popularity_and_says_so(world: World):
    bought = make_event(1, "Concierto", venue="Teatro Colón", days=-30)
    colon = make_event(2, "Recital", venue="Teatro Colón", days=8)
    other = make_event(3, "Recital", venue="Teatro Opera", days=7)
    popular = make_event(4, "Feria", venue="Predio", days=9)
    world.catalog.events = [colon, other, popular]
    world.catalog.details = {bought.id: bought}
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}
    world.signals.sales = {popular.id: 30}
    world.embedding.reason = "timeout"

    result = world.run()

    assert result.outcome == "ok"
    assert result.degraded
    assert result.signals is not None
    assert (result.signals.semantic, result.signals.lexical) == ("unavailable", "ok")
    assert (result.signals.history, result.signals.popularity) == ("ok", "ok")
    assert ids(result).index(colon.id) < ids(result).index(other.id)
    assert popular.id in ids(result)
    assert world.store.rank_limits == []


# Scenario: Exact names drive lexical similarity (semantic signal off)
def test_exact_venue_names_drive_lexical_similarity_with_the_provider_disabled(world: World):
    bought = make_event(1, "Concierto", venue="Teatro Colón", days=-30)
    colon = make_event(2, "Recital", venue="Teatro Colón", days=8)
    other = make_event(3, "Recital", venue="Teatro Opera", days=7)
    world.catalog.events = [colon, other]
    world.catalog.details = {bought.id: bought}
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}

    result = world.use_case().__class__(
        identity=world.identity,
        catalog=world.catalog,
        signals=world.signals,
        preferences=world.preferences,
        embeddings=DisabledEmbedding(),
        embedding_store=world.store,
        cache=world.cache,
        model=MODEL,
        clock=world.clock,
    )(TOKEN, REQUEST_ID, 10)

    assert ids(result) == [colon.id, other.id]
    assert result.degraded
    assert result.signals is not None and result.signals.semantic == "disabled"


def test_a_disabled_provider_turns_the_semantic_signal_off_even_with_stored_vectors(
    world: World,
):
    jazz_history(world)
    world.run()  # vectors stored by a working provider
    world.cache.entries.clear()
    store_calls = len(world.store.calls)

    disabled = RecommendForCustomer(
        identity=world.identity,
        catalog=world.catalog,
        signals=world.signals,
        preferences=world.preferences,
        embeddings=DisabledEmbedding(),
        embedding_store=world.store,
        cache=world.cache,
        model=MODEL,
        clock=world.clock,
    )
    result = disabled(TOKEN, REQUEST_ID, 10)

    assert result.signals is not None and result.signals.semantic == "disabled"
    assert result.degraded
    assert len(world.store.calls) == store_calls  # the store is not even read


# Scenario: Ticketing signals unavailable (no popularity cached)
def test_ticketing_down_without_cached_popularity_uses_preferences_and_start_dates(
    world: World,
):
    soon = make_event(1, "Feria", days=2)
    jazz = make_event(2, "Festival de jazz", days=9)
    later = make_event(3, "Muestra", days=20)
    world.catalog.events = [later, jazz, soon]
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz")
    world.signals.purchases_outcome = "unavailable"
    world.signals.popularity_outcome = "unavailable"

    result = world.run()

    assert result.outcome == "ok"
    assert ids(result) == [jazz.id, soon.id, later.id]
    assert result.degraded
    assert result.signals is not None
    assert (result.signals.history, result.signals.popularity) == ("unavailable", "unavailable")
    assert world.signals.popularity_calls == []  # Ticketing is not asked twice


def test_ticketing_down_uses_the_cached_popularity(world: World):
    a, b = make_event(1, "A", days=2), make_event(2, "B", days=3)
    world.catalog.events = [a, b]
    world.signals.sales = {b.id: 9}
    world.run()  # caches the popularity figures
    world.signals.purchases_outcome = "unavailable"
    world.signals.popularity_outcome = "unavailable"
    world.clock.advance(100)

    result = world.run()

    assert result.signals is not None
    assert (result.signals.history, result.signals.popularity) == ("unavailable", "ok")
    assert ids(result)[0] == b.id


def test_preferences_store_down_ranks_without_them_and_says_so(world: World):
    jazz_history(world)
    world.preferences.fail = True
    result = world.run()
    assert result.outcome == "ok"
    assert result.signals is not None and result.signals.preferences == "unavailable"
    assert result.degraded


@pytest.mark.parametrize("method", ["existing_keys", "insert", "vectors", "rank"])
@pytest.mark.parametrize("error_kind", ["value", "sqlalchemy"])
def test_an_embedding_store_failure_degrades_the_semantic_signal_and_never_raises(
    world: World, method: str, error_kind: str
):
    from sqlalchemy.exc import OperationalError

    jazz_history(world)
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz")
    error: Exception = (
        ValueError("an embedding has 768 dimensions")
        if error_kind == "value"
        else OperationalError("SELECT 1", {}, Exception("connection refused"))
    )
    world.store.errors[method] = error

    result = world.run()

    assert result.outcome == "ok"
    assert result.signals is not None and result.signals.semantic == "unavailable"
    assert result.items


def test_purchased_events_outside_the_catalog_are_read_from_events_and_cached(world: World):
    bought, _festival, _ = jazz_history(world)
    world.run()
    world.clock.advance(300)
    world.cache.entries.pop("rec:v1:catalog")
    world.run()

    assert world.catalog.detail_calls == [bought.id]
    assert world.cache.ttls[f"rec:v1:event:{bought.id}"] == 600


def test_events_detail_down_marks_the_history_incomplete_and_stops_asking(world: World):
    first, second = make_event(1, "Noche de jazz", days=-9), make_event(2, "Blues", days=-8)
    world.catalog.events = [make_event(3, "Festival de jazz", days=4)]
    world.catalog.details = {first.id: first, second.id: second}
    world.signals.purchases = {CUSTOMER: [purchase(first), purchase(second, days_ago=7)]}
    world.catalog.detail_outcome = "unavailable"

    result = world.run()

    assert result.outcome == "ok"
    assert result.signals is not None and result.signals.history == "unavailable"
    assert len(world.catalog.detail_calls) == 1


def test_a_purchased_event_that_events_no_longer_has_is_skipped_without_degrading(
    world: World,
):
    _, festival, _ = jazz_history(world)
    world.catalog.details = {}
    result = world.run()
    assert result.signals is not None and result.signals.history == "ok"
    assert festival.id in ids(result)


def _prefs(world: World, text: str):
    return PreferenceRecord(text, world.clock.now)


def test_a_down_provider_is_not_needed_when_every_vector_is_stored(world: World):
    """Only missing vectors are embedded (design D6): with a warm store and no preference
    text, no provider call is made, so its outage cannot degrade the semantic signal."""
    _, festival, football = jazz_history(world)
    world.run()
    world.embedding.reason = "timeout"
    world.cache.entries.clear()

    result = world.run()

    assert result.signals is not None and result.signals.semantic == "ok"
    assert world.embedding.non_empty_calls()[-1][1] == "document"  # from the first request
    assert ids(result).index(festival.id) < ids(result).index(football.id)


# --- The customer's list cache (caching-policy: fingerprint, TTL, BYPASS) ----------------------

LIST_KEY = f"rec:v1:list:{CUSTOMER}"


def cached_world(world: World):
    """A customer with a published catalog and some sales: a clean, non-degraded request."""
    events = [make_event(n, f"Event {n}", days=n + 1) for n in range(1, 6)]
    world.catalog.events = events
    world.signals.sales = {events[2].id: 4}
    # The provider is off by configuration only for the degraded tests: here it answers.
    return events


# Scenario: Request within the cache lifetime
def test_a_second_request_within_two_minutes_is_a_hit_with_the_same_list(world: World):
    cached_world(world)
    first = world.run()
    world.clock.advance(60)
    world.catalog.list_calls.clear()

    second = world.run()

    assert first.cache == "MISS"
    assert second.cache == "HIT"
    assert second.items == first.items
    assert second.strategy == first.strategy
    assert second.signals == first.signals
    assert world.cache.ttls[LIST_KEY] == 120


def test_ticketing_is_asked_for_the_purchases_on_every_request_even_on_a_hit(world: World):
    cached_world(world)
    world.run()
    world.run()
    assert len(world.signals.purchase_calls) == 2


# Scenario: Request after the cached list expires
def test_a_request_after_two_minutes_is_a_miss(world: World):
    cached_world(world)
    world.run()
    world.clock.advance(121)
    assert world.run().cache == "MISS"


# Scenario: Purchases change after a cached response
def test_a_purchase_made_after_the_list_was_cached_is_never_served_from_it(world: World):
    events = cached_world(world)
    first = world.run()
    bought = first.items[0].event
    world.signals.purchases = {CUSTOMER: [purchase(bought, days_ago=0)]}

    second = world.run()

    assert second.cache == "MISS"
    assert bought.id not in ids(second)
    assert len(ids(second)) == len(events) - 1


# Scenario: Preferences change after a cached response
def test_new_preferences_are_never_served_from_a_list_cached_before(world: World):
    cached_world(world)
    world.run()
    world.clock.advance(1)
    world.preferences.records[CUSTOMER] = _prefs(world, "event 5")  # saved, key not deleted

    assert world.run().cache == "MISS"


def test_a_changed_catalog_copy_is_a_miss(world: World):
    events = cached_world(world)
    world.run()
    world.clock.advance(61)  # the 60 s catalog copy expired; Events now answers a new catalog
    world.catalog.events = [*events, make_event(9, "Brand new", days=1)]

    second = world.run()

    assert second.cache == "MISS"
    assert event_id_of(9) in ids(second)


def event_id_of(n: int) -> str:
    return make_event(n, "x").id


def test_changed_popularity_figures_are_a_miss(world: World):
    events = cached_world(world)
    world.run()
    world.clock.advance(1)
    world.cache.entries.pop("rec:v1:popularity:90d")
    world.signals.sales = {events[0].id: 50}

    assert world.run().cache == "MISS"


def test_another_limit_is_a_miss(world: World):
    cached_world(world)
    world.run(limit=3)
    assert world.run(limit=4).cache == "MISS"


# Scenario: More than 50 purchased events (the documented limit, critic S2-REC-OWNED-EVENT-BEYOND-50)
def test_the_50_most_recent_purchases_are_excluded_and_the_oldest_beyond_them_is_not(world: World):
    """Ticketing is asked for the latest 50 purchases (`PURCHASES_LIMIT`, newest first) and only
    those are excluded: of 51 owned events, the 50 newest never appear, the oldest may."""
    events = [make_event(n, f"Event {n}", days=n) for n in range(1, 52)]
    world.catalog.events = events
    newest_first = [purchase(e, days_ago=n) for n, e in enumerate(events, start=1)]

    def honours_the_limit(customer_id: str, request_id: str | None, limit: int = 50):
        world.signals.purchase_calls.append((customer_id, request_id, limit))
        return PurchasesResult("ok", tuple(newest_first[:limit]))

    world.signals.customer_purchases = honours_the_limit  # type: ignore[method-assign]

    result = world.run(limit=20)

    assert world.signals.purchase_calls[0][2] == 50
    recommended = set(ids(result))
    assert recommended.isdisjoint({e.id for e in events[:50]})  # the 50 most recent purchases
    assert recommended == {events[50].id}  # the oldest purchase is outside the guarantee


def test_another_embedding_model_is_a_miss(world: World):
    """The model id is part of the list fingerprint: vectors from another model rank differently,
    so a list cached under one model must never be served under another (design D8)."""
    cached_world(world)
    assert world.run(model=MODEL).cache == "MISS"
    assert world.run(model=MODEL).cache == "HIT"

    switched = world.run(model="another-embedding-model:1b")

    assert switched.cache == "MISS"
    assert world.run(model="another-embedding-model:1b").cache == "HIT"
    assert world.run(model=MODEL).cache == "MISS"  # the entry now holds the other fingerprint


def test_a_list_with_an_item_that_has_started_is_a_miss_even_inside_its_lifetime(world: World):
    soon = make_event(1, "Soon", days=0.001)  # starts about 86 s from now
    later = make_event(2, "Later", days=5)
    world.catalog.events = [soon, later]
    first = world.run()
    assert soon.id in ids(first)
    world.clock.advance(100)

    second = world.run()

    assert second.cache == "MISS"
    assert ids(second) == [later.id]


# Scenario: Embedding provider unavailable (degraded responses are not cached)
def test_a_degraded_response_is_not_cached_so_a_recovered_model_is_used_next(world: World):
    jazz_history(world)
    world.embedding.reason = "timeout"

    degraded = world.run()
    assert degraded.degraded
    assert LIST_KEY not in world.cache.entries

    world.embedding.reason = None
    recovered = world.run()

    assert recovered.cache == "MISS"
    assert not recovered.degraded
    assert world.run().cache == "HIT"


def test_ticketing_down_is_never_answered_from_a_cached_list(world: World):
    cached_world(world)
    world.run()
    world.signals.purchases_outcome = "unavailable"

    result = world.run()

    assert result.cache == "MISS"
    assert result.signals is not None and result.signals.history == "unavailable"


# Scenario: Cache server down
def test_a_cache_that_is_down_gives_the_same_items_as_an_empty_cache_and_says_bypass(
    world: World,
):
    cached_world(world)
    expected = world.run()
    world.cache.entries.clear()
    world.cache.fail = True

    result = world.run()

    assert result.outcome == "ok"
    assert result.cache == "BYPASS"
    assert result.items == expected.items
    assert result.signals == expected.signals


def test_a_corrupt_cached_list_is_a_miss_not_an_error(world: World):
    cached_world(world)
    expected = world.run()
    world.cache.entries[LIST_KEY] = ("{not json", world.clock.now.replace(year=2999))

    result = world.run()

    assert result.cache == "MISS"
    assert result.items == expected.items


# Scenario: Logs omit the text (and shared caches never hold it)
@pytest.mark.parametrize("failure", ["none", "provider", "store"])
def test_the_preference_text_is_in_no_log_line_no_cache_key_and_no_cached_value(
    world: World, caplog: pytest.LogCaptureFixture, failure: str
):
    from sqlalchemy.exc import OperationalError

    secret = "zxqv-private-preference-4711"
    jazz_history(world)
    world.preferences.records[CUSTOMER] = _prefs(world, secret)
    if failure == "provider":
        world.embedding.reason = "timeout"
    if failure == "store":
        world.store.errors["rank"] = OperationalError(
            "SELECT 1", {"q": secret}, Exception(secret)
        )

    with caplog.at_level("DEBUG"):
        world.run()
        world.run()

    assert secret not in caplog.text
    held = [(key, value) for key, (value, _) in world.cache.entries.items()]
    assert held and all(secret not in key and secret not in value for key, value in held)
