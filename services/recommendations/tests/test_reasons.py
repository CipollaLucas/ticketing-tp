"""Reasons for each recommendation, in the design D4 order (at least one per item)."""

from datetime import UTC, datetime, timedelta

from recommendations_service.domain.profile import Purchase
from recommendations_service.domain.ranking import DenseSignal, EventInfo, recommend
from recommendations_service.domain.reasons import (
    MATCHES_PREFERENCES,
    POPULAR,
    SAME_ORGANIZER,
    SAME_VENUE,
    SIMILAR_TO_PURCHASE,
    STARTING_SOON,
    Reason,
    build_reasons,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def ev(
    event_id: str,
    name: str = "Evento",
    venue: str = "Sala",
    description: str = "",
    owner_id: str = "o",
    days: float = 10,
) -> EventInfo:
    return EventInfo(
        id=event_id,
        name=name,
        venue=venue,
        description=description,
        owner_id=owner_id,
        start_at=NOW + timedelta(days=days),
    )


def kinds(item) -> list[str]:
    return [r.kind for r in item.reasons]


def bought(event_id: str, days_ago: float = 10) -> Purchase:
    return Purchase(event_id, 1, NOW - timedelta(days=days_ago))


# --- build_reasons: order and content -------------------------------------------------------


def test_reasons_come_in_the_design_order():
    purchase = ev("p", name="Jazz en vivo", venue="Teatro Colón", owner_id="o1")
    event = ev("e", name="Jazz club", venue="teatro colon", owner_id="o1", description="Bossa")
    reasons = build_reasons(
        event,
        purchased=[purchase],
        nearest=(purchase, 0.4),
        preference_tokens=["jazz"],
        popular=True,
    )
    assert [r.kind for r in reasons] == [
        SAME_VENUE,
        SAME_ORGANIZER,
        SIMILAR_TO_PURCHASE,
        MATCHES_PREFERENCES,
        POPULAR,
    ]


def test_purchase_reasons_name_the_purchased_event():
    purchase = ev("p", name="Gran noche", venue="Teatro Colón", owner_id="o1")
    event = ev("e", venue="Teatro Colón", owner_id="o1")
    reasons = build_reasons(
        event, purchased=[purchase], nearest=(purchase, 0.2), preference_tokens=[], popular=False
    )
    assert reasons == (
        Reason(SAME_VENUE, event_id="p", event_name="Gran noche"),
        Reason(SAME_ORGANIZER, event_id="p", event_name="Gran noche"),
        Reason(SIMILAR_TO_PURCHASE, event_id="p", event_name="Gran noche"),
    )


def test_matches_preferences_lists_up_to_three_shared_terms():
    event = ev("e", name="Stand up comedia", description="humor ironia satira noche")
    reasons = build_reasons(
        event,
        purchased=[],
        nearest=None,
        preference_tokens=["comedia", "humor", "ironia", "satira", "opera"],
        popular=False,
    )
    assert reasons == (Reason(MATCHES_PREFERENCES, terms=("comedia", "humor", "ironia")),)


def test_no_shared_preference_term_gives_no_preference_reason():
    reasons = build_reasons(
        ev("e", name="Futbol"),
        purchased=[],
        nearest=None,
        preference_tokens=["opera"],
        popular=False,
    )
    assert [r.kind for r in reasons] == [STARTING_SOON]


def test_starting_soon_only_when_nothing_else_applies():
    event = ev("e")
    assert build_reasons(event, [], None, [], popular=False) == (Reason(STARTING_SOON),)
    assert build_reasons(event, [], None, [], popular=True) == (Reason(POPULAR),)


def test_nearest_with_zero_similarity_is_not_a_reason():
    purchase = ev("p", name="Otra cosa", venue="Otro", owner_id="o9")
    reasons = build_reasons(ev("e"), [purchase], (purchase, 0.0), [], popular=False)
    assert [r.kind for r in reasons] == [STARTING_SOON]


# --- reasons through recommend() ------------------------------------------------------------


def test_the_purchased_event_is_named_in_a_lexical_similarity_reason():
    purchase = ev("a", name="Orquesta sinfonica", venue="Sala Norte", owner_id="o1", days=-10)
    related = ev("b", name="Gala de orquesta sinfonica", venue="Sala Sur", owner_id="o2", days=5)
    unrelated = ev("c", name="Partido", venue="Estadio", owner_id="o3", days=2)
    result = recommend(
        events=[related, unrelated],
        now=NOW,
        purchases=[bought("a")],
        purchased_events={"a": purchase},
    )
    item = next(i for i in result.items if i.event.id == "b")
    similar = [r for r in item.reasons if r.kind == SIMILAR_TO_PURCHASE]
    assert similar == [Reason(SIMILAR_TO_PURCHASE, event_id="a", event_name="Orquesta sinfonica")]


def test_the_nearest_purchase_by_dense_similarity_is_named():
    jazz = ev("jazz", name="Noche de jazz", venue="Uno", owner_id="o1", days=-10)
    rock = ev("rock", name="Festival rock", venue="Dos", owner_id="o2", days=-20)
    target = ev("target", name="Saxofon y trompeta", venue="Tres", owner_id="o3", days=5)
    vectors = {
        "jazz": [1.0, 0.0],
        "rock": [0.0, 1.0],
        "target": [0.9, 0.1],
    }
    result = recommend(
        events=[target],
        now=NOW,
        purchases=[bought("jazz", 10), bought("rock", 20)],
        purchased_events={"jazz": jazz, "rock": rock},
        dense=DenseSignal(scores={"target": 0.8}, vectors=vectors),
    )
    [item] = result.items
    assert Reason(SIMILAR_TO_PURCHASE, event_id="jazz", event_name="Noche de jazz") in item.reasons
    assert all(r.event_id != "rock" for r in item.reasons)


def test_same_venue_reason_names_the_purchase_that_matched():
    purchase = ev("a", name="Gran noche", venue="Teatro Colón", owner_id="o1", days=-10)
    event = ev("b", name="Otro", venue="teatro colon", owner_id="o2", days=3)
    result = recommend(
        events=[event], now=NOW, purchases=[bought("a")], purchased_events={"a": purchase}
    )
    assert Reason(SAME_VENUE, event_id="a", event_name="Gran noche") in result.items[0].reasons


def test_cold_start_with_sales_gives_the_popular_reason_to_every_item():
    events = [ev("a", days=1), ev("b", days=2), ev("c", days=3)]
    result = recommend(events=events, now=NOW, sales={"a": 3, "b": 8, "c": 1})
    assert result.strategy == "popularity"
    assert [kinds(i) for i in result.items] == [[POPULAR]] * 3


def test_with_no_sales_every_item_is_starting_soon_and_none_is_popular():
    events = [ev("a", days=1), ev("b", days=2)]
    for sales in (None, {}, {"a": 0, "b": 0}):
        result = recommend(events=events, now=NOW, sales=sales)
        assert [kinds(i) for i in result.items] == [[STARTING_SOON]] * 2


def test_an_event_without_sales_is_not_called_popular():
    events = [ev("sold", days=2), ev("unsold", days=1)]
    result = recommend(events=events, now=NOW, sales={"sold": 4})
    by_id = {i.event.id: kinds(i) for i in result.items}
    assert by_id == {"sold": [POPULAR], "unsold": [STARTING_SOON]}


def test_preference_reason_names_the_shared_terms():
    comedy = ev("comedy", name="Noche de stand-up", description="comedia en vivo")
    result = recommend(events=[comedy], now=NOW, preference_text="stand-up comedia")
    [item] = result.items
    assert item.reasons == (Reason(MATCHES_PREFERENCES, terms=("stand", "comedia")),)


def test_every_item_has_at_least_one_reason_in_every_mode():
    purchase = ev("p", name="Jazz", venue="Sala Norte", days=-9)
    events = [
        ev(f"e{i}", name=f"Evento {i} jazz" if i % 2 else f"Otro {i}", days=i + 1) for i in range(8)
    ]
    base = {"events": events, "now": NOW, "limit": 20}
    scenarios = [
        {},
        {"sales": {"e1": 3, "e4": 1}},
        {"preference_text": "jazz"},
        {"purchases": [bought("p")], "purchased_events": {"p": purchase}},
        {
            "purchases": [bought("p")],
            "purchased_events": {"p": purchase},
            "sales": {"e2": 5},
            "preference_text": "jazz",
            "dense": DenseSignal(
                scores={e.id: 1.0 - i / 10 for i, e in enumerate(events)},
                vectors={e.id: [1.0, i / 10] for i, e in enumerate(events)} | {"p": [1.0, 0.0]},
            ),
        },
    ]
    for extra in scenarios:
        result = recommend(**base, **extra)
        assert result.items, extra
        assert all(item.reasons for item in result.items), extra


def test_the_item_strongest_signal_chooses_how_the_nearest_purchase_is_found():
    """Dense ranks the item first: the dense-nearest purchase is named. Lexical first: its own."""
    shared_words = ev("a", name="Orquesta sinfonica", venue="V1", owner_id="o1", days=-10)
    semantic = ev("b", name="Saxofon", venue="V2", owner_id="o2", days=-20)
    target = ev("t", name="Orquesta sinfonica gala", venue="V3", owner_id="o3", days=5)
    other = ev("u", name="Zzz", venue="V4", owner_id="o4", days=6)
    vectors = {"a": [0.0, 1.0], "b": [1.0, 0.0], "t": [0.9, 0.1], "u": [0.0, 1.0]}

    def named(dense_scores: dict[str, float]) -> str | None:
        result = recommend(
            events=[target, other],
            now=NOW,
            purchases=[bought("a", 10), bought("b", 20)],
            purchased_events={"a": shared_words, "b": semantic},
            dense=DenseSignal(scores=dense_scores, vectors=vectors),
        )
        item = next(i for i in result.items if i.event.id == "t")
        [similar] = [r for r in item.reasons if r.kind == SIMILAR_TO_PURCHASE]
        return similar.event_id

    assert named({"t": 0.9, "u": 0.1}) == "b"  # dense rank 1 <= lexical rank 1: dense wins
    assert named({"t": 0.1, "u": 0.9}) == "a"  # dense rank 2 > lexical rank 1: lexical wins


def test_punctuation_only_venues_never_count_as_the_same_venue():
    purchase = ev("p", name="Gran noche", venue="---", owner_id="o1")
    event = ev("e", venue="!!!", owner_id="o2")
    reasons = build_reasons(event, [purchase], None, [], popular=False)
    assert [r.kind for r in reasons] == [STARTING_SOON]
