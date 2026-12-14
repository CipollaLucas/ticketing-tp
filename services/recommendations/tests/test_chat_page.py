"""`RecommendForCustomer.retrieve_page` (`stage-ii-event-chat` design D7): one page of the chat.

The ranking of `stage-ii-recommendations-cache` design D4 with a query-only profile, without the
customer's purchases (fresh from Ticketing) and the events the client already showed. In-memory
fakes of every port: no network, no database, no model.
"""

from dataclasses import dataclass, field

import pytest
from fakes import (
    CUSTOMER,
    REQUEST_ID,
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
)

from recommendations_service.application.cache import CATALOG_KEY, POPULARITY_KEY
from recommendations_service.application.ports import PreferenceRecord
from recommendations_service.application.recommend import EventPage, RecommendForCustomer
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.embedding import QUERY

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

    def use_case(self) -> RecommendForCustomer:
        return RecommendForCustomer(
            identity=self.identity,
            catalog=self.catalog,
            signals=self.signals,
            preferences=self.preferences,
            embeddings=self.embedding,
            embedding_store=self.store,
            cache=self.cache,
            model=MODEL,
            clock=self.clock,
        )

    def page(self, query: str = "jazz", exclude: tuple[str, ...] = (), k: int = 5) -> EventPage:
        return self.use_case().retrieve_page(CUSTOMER, query, exclude, REQUEST_ID, k)


@pytest.fixture
def world() -> World:
    return World()


def ids(page: EventPage) -> list[str]:
    return [event.id for event in page.events]


def numbered(world: World, count: int) -> list[EventInfo]:
    events = [make_event(n, f"Evento {n}", days=n + 1) for n in range(1, count + 1)]
    world.catalog.events = events
    return events


# --- Eligibility -------------------------------------------------------------------------------


# Scenario: Purchased event is never offered / Started event is never offered
def test_purchased_and_started_events_are_never_returned(world: World):
    bought = make_event(1, "Noche de jazz", days=4)
    started = make_event(2, "Jazz de la tarde", days=-0.01)
    other = make_event(3, "Festival de jazz", days=6)
    world.catalog.events = [bought, started, other]
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}

    page = world.page("jazz")

    assert page.outcome == "ok"
    assert ids(page) == [other.id]
    assert page.remaining == 1
    assert world.signals.purchase_calls == [(CUSTOMER, REQUEST_ID, 50)]


def test_purchases_are_read_fresh_from_ticketing_on_every_page(world: World):
    bought = make_event(1, "Noche de jazz", days=4)
    numbered_events = [bought, make_event(2, "Otro", days=5)]
    world.catalog.events = numbered_events
    assert bought.id in ids(world.page())

    world.signals.purchases = {CUSTOMER: [purchase(bought)]}  # bought a moment ago

    assert bought.id not in ids(world.page())
    assert len(world.signals.purchase_calls) == 2


def test_a_draft_event_is_never_returned(world: World):
    draft = make_event(1, "Jazz en borrador", days=3)
    draft = EventInfo(**{**draft.__dict__, "status": "draft"})
    world.catalog.events = [draft, make_event(2, "Jazz publicado", days=3)]
    assert ids(world.page("jazz")) == [make_event(2, "x").id]


# --- Shown events (pagination) -----------------------------------------------------------------


# Scenario: Next page differs from the first
def test_shown_events_are_never_returned(world: World):
    events = numbered(world, 8)
    first = world.page("evento")
    shown = tuple(ids(first)[:2])

    second = world.page("evento", exclude=shown)

    assert not set(ids(second)) & set(shown)
    assert {e.id for e in events} - set(shown) >= set(ids(second))


# Scenario: Unknown shown identifiers exclude nothing
def test_unknown_shown_ids_change_nothing(world: World):
    numbered(world, 8)
    unknown = ("99999999-9999-4999-8999-999999999999", "88888888-8888-4888-8888-888888888888")

    assert world.page("evento", exclude=unknown) == world.page("evento")


# Scenario: Pages never repeat an event
def test_three_pages_with_accumulated_exclusions_never_overlap(world: World):
    numbered(world, 14)
    shown: list[str] = []
    pages = []
    for _ in range(3):
        page = world.page("evento", exclude=tuple(shown))
        pages.append(ids(page))
        shown += ids(page)

    assert [len(p) for p in pages] == [5, 5, 4]
    assert len(shown) == len(set(shown)) == 14


# Scenario: Uncited events of a page can come back
def test_uncited_events_of_a_page_can_come_back_on_the_next_one(world: World):
    events = numbered(world, 6)
    first = world.page("evento")
    cited = ids(first)[0]

    second = world.page("evento", exclude=(cited,))

    assert len(ids(first)) == 5
    assert set(ids(second)) == {e.id for e in events} - {cited}
    assert set(ids(first)) - {cited} <= set(ids(second))


def test_the_page_holds_at_most_k_events(world: World):
    numbered(world, 24)
    assert len(ids(world.page(k=5))) == 5
    assert len(ids(world.page(k=1))) == 1
    assert len(ids(world.page(k=10))) == 10


# --- Remaining (has_more) ----------------------------------------------------------------------


def test_remaining_counts_the_eligible_events_outside_the_shown_ones(world: World):
    events = numbered(world, 7)
    bought = events[6]
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}  # 6 eligible

    first = world.page("evento")
    assert (len(first.events), first.remaining, first.already_shown) == (5, 6, 0)

    second = world.page("evento", exclude=tuple(ids(first)))
    assert (len(second.events), second.remaining, second.already_shown) == (1, 1, 5)

    shown_all = tuple(ids(first) + ids(second))
    end = world.page("evento", exclude=shown_all)
    assert (end.outcome, end.events, end.remaining, end.already_shown) == ("ok", (), 0, 6)


def test_an_empty_catalog_is_an_empty_page_with_nothing_shown(world: World):
    world.catalog.events = [make_event(1, "Jazz de ayer", days=-1)]
    page = world.page("jazz")
    assert (page.outcome, page.events, page.remaining, page.already_shown) == ("ok", (), 0, 0)


def test_a_purchased_event_in_the_shown_ids_is_not_counted_as_shown(world: World):
    bought, other = make_event(1, "Jazz uno", days=3), make_event(2, "Jazz dos", days=4)
    world.catalog.events = [bought, other]
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}
    page = world.page("jazz", exclude=(bought.id,))
    assert (ids(page), page.remaining, page.already_shown) == ([other.id], 1, 0)


# --- Degradation -------------------------------------------------------------------------------


# Scenario: Events catalog unavailable without a cached copy
def test_the_catalog_unavailable_without_a_copy_is_unavailable(world: World):
    world.catalog.events = [make_event(1, "Jazz", days=3)]
    world.catalog.outcome = "unavailable"

    page = world.page("jazz")

    assert (page.outcome, page.events, page.remaining) == ("unavailable", (), 0)


def test_the_cached_catalog_copy_is_used_when_events_is_down(world: World):
    jazz = make_event(1, "Jazz", days=3)
    world.catalog.events = [jazz]
    world.page("jazz")  # stores the copy
    world.catalog.outcome = "unavailable"
    assert ids(world.page("jazz")) == [jazz.id]


@pytest.mark.parametrize("reason", ["timeout", "transport_error", "http_status", "disabled"])
def test_the_embedding_provider_down_still_retrieves(world: World, reason):
    jazz, football = make_event(1, "Noche de jazz", days=5), make_event(2, "Fútbol", days=3)
    world.catalog.events = [football, jazz]
    world.embedding.reason = reason

    page = world.page("jazz")

    assert page.outcome == "ok"
    assert ids(page)[0] == jazz.id  # the lexical signal still ranks it first


def test_ticketing_down_still_retrieves_without_excluding_purchases(world: World, caplog):
    bought = make_event(1, "Noche de jazz", days=4)
    world.catalog.events = [bought]
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}
    world.signals.purchases_outcome = "unavailable"
    world.signals.popularity_outcome = "unavailable"

    page = world.page("jazz")

    assert (page.outcome, ids(page)) == ("ok", [bought.id])
    assert "purchases unavailable" in caplog.text
    assert CUSTOMER not in caplog.text


# --- The query: profile, vocabulary, privacy ---------------------------------------------------


def test_the_query_ranks_the_page(world: World):
    football = make_event(1, "Partido de fútbol", venue="Estadio", days=2)
    jazz = make_event(2, "Noche de jazz", venue="Club", days=9)
    world.catalog.events = [football, jazz]
    assert ids(world.page("quiero jazz"))[0] == jazz.id
    assert ids(world.page("quiero fútbol"))[0] == football.id


def test_the_saved_preferences_and_purchase_history_do_not_shape_the_page(world: World):
    bought = make_event(1, "Noche de jazz", days=-20)
    football = make_event(2, "Partido de fútbol", venue="Estadio", days=2)
    jazz = make_event(3, "Festival de jazz", venue="Club", days=9)
    world.catalog.events = [football, jazz]
    world.catalog.details = {bought.id: bought}
    world.signals.purchases = {CUSTOMER: [purchase(bought, tickets=5)]}
    world.preferences.records[CUSTOMER] = PreferenceRecord("jazz jazz jazz", START)

    page = world.page("quiero fútbol")

    assert ids(page)[0] == football.id  # a query-only profile: the jazz history plays no part
    assert world.catalog.detail_calls == []  # purchased events are not even looked up


def test_a_query_rule_gets_the_vocabulary_of_the_catalog_upcoming_events(world: World):
    world.catalog.events = [
        make_event(1, "Obra de teatro", venue="Teatro La Parra", days=3),
        make_event(2, "Jazz de ayer", days=-1),
    ]
    seen: list[frozenset[str]] = []

    def rule(vocabulary: frozenset[str]) -> str:
        seen.append(vocabulary)
        return "teatro"

    page = world.use_case().retrieve_page(CUSTOMER, rule, (), REQUEST_ID, 5)

    assert page.outcome == "ok"
    assert len(seen) == 1
    assert {"obra", "teatro", "parra"} <= seen[0]
    assert "jazz" not in seen[0]  # a started event is not upcoming
    assert world.embedding.texts(QUERY) == ["teatro"]


def test_no_cache_key_derived_from_the_query_is_written(world: World):
    numbered(world, 6)
    world.signals.sales = {make_event(2, "x").id: 3}
    query = "busco jazz para el sábado"

    world.page(query)
    world.page(query)

    written = set(world.cache.ops("set"))
    assert written == {CATALOG_KEY, POPULARITY_KEY}
    read = set(world.cache.ops("get"))
    assert read == {CATALOG_KEY, POPULARITY_KEY}
    for value, _ in world.cache.entries.values():
        assert "jazz" not in value and "sábado" not in value
    assert world.embedding.texts(QUERY) == [query, query]  # embedded each time, never cached


def test_the_embedding_request_holds_no_customer_identity(world: World):
    numbered(world, 3)
    world.page("busco jazz")

    for texts, _kind in world.embedding.calls:
        for text in texts:
            assert CUSTOMER not in text and TOKEN not in text
    assert world.embedding.texts(QUERY) == ["busco jazz"]


def test_nothing_is_asked_of_identity(world: World):
    numbered(world, 3)
    world.page()
    assert world.identity.calls == []  # the caller authenticated the customer already
