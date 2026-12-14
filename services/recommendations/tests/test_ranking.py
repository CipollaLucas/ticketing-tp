"""Weighted RRF, MMR, candidate exclusion and the spec scenarios (design D4). Pure, fixed data."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from recommendations_service.domain.profile import (
    Purchase,
    dense_score,
    purchase_weights,
    weighted_centroid,
)
from recommendations_service.domain.ranking import (
    MMR_LAMBDA,
    MMR_POOL,
    RRF_K,
    DenseSignal,
    EventInfo,
    competition_ranks,
    eligible_candidates,
    fuse,
    mmr_relevance,
    mmr_select,
    order_by_score,
    popularity_ranks,
    recommend,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def ev(
    event_id: str,
    name: str = "Evento",
    venue: str = "Sala",
    description: str = "",
    owner_id: str = "o",
    days: float = 10,
    status: str = "published",
) -> EventInfo:
    return EventInfo(
        id=event_id,
        name=name,
        venue=venue,
        description=description,
        owner_id=owner_id,
        start_at=NOW + timedelta(days=days),
        status=status,
    )


def ids(result) -> list[str]:
    return [item.event.id for item in result.items]


# --- fusion ---------------------------------------------------------------------------------


def test_parameters_are_the_design_values():
    assert (RRF_K, MMR_LAMBDA, MMR_POOL) == (60, 0.7, 30)


def test_fuse_sums_weight_over_k_plus_rank_for_each_ranking():
    fused = fuse(
        [(1.0, {"a": 1, "b": 2}), (0.7, {"b": 1, "a": 2}), (0.3, {"b": 1})],
    )
    assert fused["a"] == pytest.approx(1.0 / 61 + 0.7 / 62)
    assert fused["b"] == pytest.approx(1.0 / 62 + 0.7 / 61 + 0.3 / 61)


def test_fuse_uses_only_the_rankings_given():
    assert fuse([(0.7, {"a": 1})]) == {"a": pytest.approx(0.7 / 61)}
    assert fuse([]) == {}


def test_equal_scores_share_the_same_rank():
    assert competition_ranks({"a": 3.0, "b": 3.0, "c": 1.0, "d": 2.0}) == {
        "a": 1,
        "b": 1,
        "d": 3,
        "c": 4,
    }
    assert competition_ranks({"a": 0.1 + 0.2, "b": 0.3}) == {"a": 1, "b": 1}
    assert competition_ranks({}) == {}


def test_order_by_score_breaks_ties_by_start_then_id():
    events = [ev("c", days=5), ev("b", days=5), ev("a", days=9), ev("d", days=1)]
    scores = {"a": 1.0, "b": 1.0, "c": 1.0, "d": 0.5}
    assert order_by_score(events, scores) == ["b", "c", "a", "d"]


def test_popularity_ranks_leave_out_events_without_sales_and_share_ties():
    events = [ev("a", days=3), ev("b", days=2), ev("c", days=1), ev("d", days=4)]
    sales = {"a": 5, "b": 5, "c": 9, "d": 0, "unknown": 7}
    assert popularity_ranks(events, sales) == {"c": 1, "a": 2, "b": 2}


# --- exclusion ------------------------------------------------------------------------------


def test_eligible_candidates_drop_bought_started_and_unpublished_events():
    events = [
        ev("ok"),
        ev("bought"),
        ev("started", days=-0.01),
        ev("starting-now", days=0),
        ev("draft", status="draft"),
    ]
    assert [e.id for e in eligible_candidates(events, {"bought"}, NOW)] == ["ok"]


# --- MMR ------------------------------------------------------------------------------------


def test_mmr_trades_relevance_against_similarity_to_the_selected():
    relevance = {"a": 1.0, "b": 0.95, "c": 0.9}
    similar = {frozenset(("a", "b")): 1.0, frozenset(("a", "c")): 0.0, frozenset(("b", "c")): 0.0}

    def similarity(x: str, y: str) -> float:
        return similar[frozenset((x, y))]

    picked = mmr_select(["a", "b", "c"], relevance, similarity, limit=2)
    # b: 0.7*0.95 - 0.3*1.0 = 0.365 ; c: 0.7*0.9 - 0.3*0 = 0.63
    assert picked == ["a", "c"]


def test_mmr_with_lambda_one_keeps_the_relevance_order():
    relevance = {"a": 1.0, "b": 0.95, "c": 0.9}
    picked = mmr_select(["a", "b", "c"], relevance, lambda x, y: 1.0, limit=3, lam=1.0)
    assert picked == ["a", "b", "c"]


def test_mmr_ties_keep_the_input_order():
    picked = mmr_select(["x", "y", "z"], {"x": 1.0, "y": 1.0, "z": 1.0}, lambda a, b: 0.0, limit=3)
    assert picked == ["x", "y", "z"]


def test_mmr_never_returns_more_than_the_pool_or_the_limit():
    pool = [f"e{i:02d}" for i in range(40)]
    relevance = {i: 1.0 for i in pool}
    assert len(mmr_select(pool, relevance, lambda a, b: 0.0, limit=40)) == MMR_POOL
    assert len(mmr_select(pool, relevance, lambda a, b: 0.0, limit=5)) == 5


def test_mmr_relevance_is_the_weighted_mean_of_the_signal_magnitudes_over_the_best():
    pool = ["a", "b"]
    dense = {"a": 0.8, "b": 0.4}
    lexical = {"a": 0.5, "b": 1.0}
    tickets = {"a": 10, "b": 5}
    raw_a = (1.0 * 0.8 + 0.7 * 0.5 + 0.3 * 1.0) / 2.0
    raw_b = (1.0 * 0.4 + 0.7 * 1.0 + 0.3 * 0.5) / 2.0
    relevance = mmr_relevance(pool, dense, lexical, tickets)
    best = max(raw_a, raw_b)
    assert relevance == {"a": pytest.approx(raw_a / best), "b": pytest.approx(raw_b / best)}


def test_mmr_relevance_uses_only_the_signals_present_and_clips_cosines():
    assert mmr_relevance(["a", "b"], {"a": 0.6, "b": -0.3}, None, None) == {"a": 1.0, "b": 0.0}
    assert mmr_relevance(["a", "b"], {"a": 1.7, "b": 0.85}, None, None) == {"a": 1.0, "b": 0.85}
    assert mmr_relevance(["a", "b"], None, None, {"a": 6, "b": 3}) == {"a": 1.0, "b": 0.5}


def test_mmr_relevance_is_one_for_everyone_when_the_best_is_zero_and_for_a_single_item():
    assert mmr_relevance(["a", "b"], {"a": -1.0, "b": 0.0}, None, None) == {"a": 1.0, "b": 1.0}
    assert mmr_relevance(["a"], {"a": 0.3}, None, None) == {"a": 1.0}
    assert mmr_relevance([], None, None, None) == {}


# --- spec scenarios -------------------------------------------------------------------------


def test_new_customer_gets_events_by_tickets_sold_and_the_popularity_strategy():
    events = [ev("low", days=1), ev("top", days=5), ev("mid", days=2), ev("none", days=3)]
    sales = {"low": 2, "top": 30, "mid": 7}
    result = recommend(events=events, now=NOW, sales=sales)
    assert ids(result) == ["top", "mid", "low", "none"]
    assert result.strategy == "popularity"


def test_new_customer_ties_in_sales_go_to_the_earliest_start():
    events = [ev("late", days=9), ev("early", days=2)]
    result = recommend(events=events, now=NOW, sales={"late": 4, "early": 4})
    assert ids(result) == ["early", "late"]


def test_without_any_sales_the_order_is_the_earliest_start_then_id():
    events = [ev("c", days=3), ev("b", days=1), ev("a", days=1)]
    for sales in (None, {}, {"a": 0}):
        result = recommend(events=events, now=NOW, sales=sales)
        assert ids(result) == ["a", "b", "c"]
        assert result.strategy == "popularity"


def test_limit_caps_the_items():
    events = [ev(f"e{i}", days=i + 1) for i in range(5)]
    assert ids(recommend(events=events, now=NOW, limit=3)) == ["e0", "e1", "e2"]


def test_history_drives_semantic_similarity():
    """Spec: a jazz buyer sees the blues and jazz festival above the football match."""
    jazz_concert = ev("jazz-concert", name="Concierto de jazz", days=-30)
    festival = ev("festival", name="Festival", days=10)
    football = ev("a-football", name="Partido", days=10)
    vectors = {
        "jazz-concert": [0.9, 0.1, 0.0],
        "festival": [0.8, 0.3, 0.1],
        "a-football": [0.0, 0.1, 0.95],
    }
    purchases = [Purchase("jazz-concert", 2, NOW - timedelta(days=30))]
    centroid = weighted_centroid(
        [(vectors[p.event_id], w) for p, w in purchase_weights(purchases, NOW)]
    )
    scores = {e: dense_score(centroid, None, vectors[e]) for e in ("festival", "a-football")}
    result = recommend(
        # The football match comes first in the catalog and in start order, with equal sales.
        events=[football, festival],
        now=NOW,
        purchases=purchases,
        purchased_events={"jazz-concert": jazz_concert},
        sales={"festival": 5, "a-football": 5},
        dense=DenseSignal(
            scores={k: v for k, v in scores.items() if v is not None}, vectors=vectors
        ),
    )
    assert ids(result) == ["festival", "a-football"]
    assert result.strategy == "hybrid"


def test_exact_names_drive_lexical_similarity_when_the_semantic_signal_is_down():
    """Spec: with no dense ranking, the same venue ranks above an otherwise equal event."""
    bought = ev("bought", name="Gran noche", venue="Teatro Colón", days=-20, owner_id="o1")
    same_venue = ev("same-venue", name="Otra noche", venue="teatro colon", owner_id="o2", days=9)
    elsewhere = ev("elsewhere", name="Otra noche", venue="Estadio Norte", owner_id="o2", days=2)
    result = recommend(
        events=[elsewhere, same_venue],
        now=NOW,
        purchases=[Purchase("bought", 1, NOW - timedelta(days=20))],
        purchased_events={"bought": bought},
        sales={"same-venue": 3, "elsewhere": 3},
        dense=None,
    )
    assert ids(result) == ["same-venue", "elsewhere"]


def test_preferences_drive_similarity_without_history():
    """Spec: 'stand-up comedy' ranks the comedy show above the opera, with equal sales."""
    opera = ev("opera", name="Gala de ópera", description="Arias y coro lírico", days=1)
    comedy = ev("comedy", name="Noche de stand-up", description="Comedia en vivo", days=8)
    result = recommend(
        events=[opera, comedy],
        now=NOW,
        purchases=[],
        sales={"opera": 4, "comedy": 4},
        preference_text="stand-up comedy",
    )
    assert ids(result) == ["comedy", "opera"]
    assert result.strategy == "hybrid"


def _past() -> dict:
    return {
        "purchases": [Purchase("past", 1, NOW - timedelta(days=5))],
        "purchased_events": {"past": ev("past", days=-5)},
    }


def _near_duplicates(vectors: dict[str, list[float]], profile: list[float], other_day: float = 5):
    clones = [ev(f"clone{i}", days=i + 1) for i in range(3)]
    scores = {k: dense_score(profile, None, v) or 0.0 for k, v in vectors.items()}
    return recommend(
        events=[*clones, ev("other", days=other_day)],
        now=NOW,
        limit=3,
        dense=DenseSignal(scores=scores, vectors=vectors),
        **_past(),
    )


def test_near_duplicate_dense_clones_leave_room_for_an_equally_relevant_distinct_event():
    """Spec 'Near-duplicate events': the same show on three dates plus a distinct match."""
    vectors = {
        "clone0": [1.0, 0.0],
        "clone1": [1.0, 0.0],
        "clone2": [1.0, 0.0],
        "other": [0.0, 1.0],
    }
    assert "other" in ids(_near_duplicates(vectors, profile=[0.75, 0.66]))
    assert "other" in ids(_near_duplicates(vectors, profile=[0.7, 0.7]))


@pytest.mark.parametrize("other_angle", [0.0, 0.2, 0.4, 0.6])
def test_near_identical_dense_clones_leave_room_for_a_relevant_event_at_any_distance(
    other_angle,
):
    """The fourth event is 0.0 to 0.56 similar to the clones and matches the profile."""
    vectors = {
        "clone0": [1.0, 0.0],
        "clone1": [0.998, 0.06],
        "clone2": [0.995, 0.1],
        "other": [math.sin(other_angle), math.cos(other_angle)],
    }
    assert "other" in ids(_near_duplicates(vectors, profile=[0.8, 0.6]))


def test_near_identical_text_clones_leave_room_for_an_equally_relevant_distinct_event():
    """Lexical only. The customer bought an orchestra and a ballet. The fourth event is the
    ballet: about as relevant as the clones (0.87 of the best clone, against 0.88 for the other
    two) and not a near-duplicate of them. With lambda = 1, or with a lexical similarity of 0,
    the third clone would take its place."""
    base = "orquesta sinfonica beethoven sala principal"
    clones = [
        ev("clone0", name=base, venue="V0", owner_id="o0", days=1),
        ev("clone1", name=base + " gala", venue="V0", owner_id="o0", days=2),
        ev("clone2", name=base + " noche", venue="V0", owner_id="o0", days=3),
    ]
    ballet = ev(
        "other",
        name="ballet tchaikovsky",
        description="temporada completa de danza",
        venue="V2",
        owner_id="o2",
        days=5,
    )
    orchestra = ev("p1", name="orquesta sinfonica beethoven", venue="V8", owner_id="o8", days=-5)
    dancing = ev("p2", name="ballet clasico tchaikovsky", venue="V9", owner_id="o9", days=-6)
    result = recommend(
        events=[*clones, ballet],
        now=NOW,
        limit=3,
        purchases=[
            Purchase("p1", 1, NOW - timedelta(days=5)),
            Purchase("p2", 1, NOW - timedelta(days=6)),
        ],
        purchased_events={"p1": orchestra, "p2": dancing},
    )
    assert ids(result) == ["clone0", "other", "clone1"]


def test_near_identical_dense_clones_keep_out_a_weakly_relevant_event():
    """Spec 'Weakly relevant event does not displace a strong one' (dense). The fourth event
    has 0.4 of a clone's relevance; at lambda 0.7 it needs about 0.6 (distinct) to 0.9 (similar
    to the clones) to displace the third clone."""
    vectors = {
        "clone0": [1.0, 0.0],
        "clone1": [0.998, 0.06],
        "clone2": [0.995, 0.1],
        "other": [0.4, 0.9165],
    }
    assert "other" not in ids(_near_duplicates(vectors, profile=[1.0, 0.0]))


@pytest.mark.parametrize("venue_and_owner", [("Sala", "o"), ("V2", "o2")])
def test_exact_duplicate_text_clones_keep_out_a_weakly_relevant_event(venue_and_owner):
    """Same spec scenario, lexical only: the fourth shares just one word with the profile."""
    venue, owner = venue_and_owner
    same = "orquesta sinfonica beethoven sala principal"
    clones = [ev(f"clone{i}", name=same, days=i + 1) for i in range(3)]
    other = ev("other", name="orquesta mozart", description="cuerdas", venue=venue, owner_id=owner)
    past = ev("past", name="orquesta sinfonica beethoven", days=-5)
    result = recommend(
        events=[*clones, other],
        now=NOW,
        limit=3,
        purchases=[Purchase("past", 1, NOW - timedelta(days=5))],
        purchased_events={"past": past},
    )
    assert ids(result) == ["clone0", "clone1", "clone2"]


def test_event_bought_moments_earlier_is_not_recommended():
    a, b = ev("a", days=3), ev("b", days=4)
    before = recommend(events=[a, b], now=NOW, sales={"a": 9, "b": 1})
    assert ids(before) == ["a", "b"]
    after = recommend(
        events=[a, b],
        now=NOW,
        sales={"a": 10, "b": 1},
        purchases=[Purchase("a", 1, NOW - timedelta(seconds=5))],
        purchased_events={"a": a},
    )
    assert ids(after) == ["b"]


def test_event_already_started_is_not_recommended_even_if_it_was_before():
    a, b = ev("a", days=0.5), ev("b", days=4)
    assert ids(recommend(events=[a, b], now=NOW)) == ["a", "b"]
    later = NOW + timedelta(days=1)
    assert ids(recommend(events=[a, b], now=later)) == ["b"]


def test_unpublished_events_are_not_recommended():
    assert ids(recommend(events=[ev("a", status="draft"), ev("b")], now=NOW)) == ["b"]


def test_the_result_is_deterministic_and_independent_of_input_order():
    events = [ev(f"e{i}", name=f"jazz {i}", days=(i % 4) + 1) for i in range(12)]
    kwargs = {"now": NOW, "sales": {"e3": 4, "e5": 4, "e1": 2}, "preference_text": "jazz"}
    first = recommend(events=events, **kwargs)
    second = recommend(events=list(reversed(events)), **kwargs)
    assert ids(first) == ids(second)
    assert first == recommend(events=events, **kwargs)


def test_scores_are_the_fused_rrf_scores():
    a, b = ev("a", days=1), ev("b", days=2)
    result = recommend(events=[a, b], now=NOW, sales={"a": 3, "b": 1})
    assert [item.score for item in result.items] == [
        pytest.approx(0.3 / 61),
        pytest.approx(0.3 / 62),
    ]
    assert math.isfinite(result.items[0].score)


def test_ranking_weights_are_dense_1_lexical_07_popularity_03():
    only_dense = recommend(
        events=[ev("a")],
        now=NOW,
        dense=DenseSignal(scores={"a": 0.5}, vectors={"a": [1.0]}),
    )
    assert only_dense.items[0].score == pytest.approx(1.0 / 61)
    past = ev("past", name="jazz club", days=-3)
    only_lexical = recommend(
        events=[ev("a", name="jazz club")],
        now=NOW,
        purchases=[Purchase("past", 1, NOW - timedelta(days=3))],
        purchased_events={"past": past},
    )
    # The shared venue and organizer tokens make this event the only lexical match too.
    assert only_lexical.items[0].score == pytest.approx(0.7 / 61)


def test_fused_score_favours_dense_rank_1_over_lexical_rank_1():
    past = ev("past", name="jazz club noche", venue="V0", owner_id="o0", days=-3)
    lexical_pick = ev("lexical", name="jazz club noche", venue="V1", owner_id="o1", days=5)
    dense_pick = ev("dense", name="jazz", venue="V2", owner_id="o2", days=5)
    result = recommend(
        events=[lexical_pick, dense_pick],
        now=NOW,
        limit=2,
        purchases=[Purchase("past", 1, NOW - timedelta(days=3))],
        purchased_events={"past": past},
        dense=DenseSignal(
            scores={"lexical": 0.1, "dense": 0.9},
            vectors={"lexical": [1.0, 0.0], "dense": [0.0, 1.0]},
        ),
    )
    scores = {item.event.id: item.score for item in result.items}
    # dense: 1/61 + 0.7/62 against 1/62 + 0.7/61.
    assert scores["dense"] == pytest.approx(1 / 61 + 0.7 / 62)
    assert scores["lexical"] == pytest.approx(1 / 62 + 0.7 / 61)
    assert scores["dense"] > scores["lexical"]


# --- fix round 1: MMR relevance, rounding, fallbacks and guards -----------------------------


def _jazz_catalog(mode: str, sales_mode: str, fillers: int):
    """A jazz buyer; a jazz club, a blues and jazz festival, a football match and N fillers
    that are less related to the purchase than the football match."""
    bought = ev("jazz", name="Concierto de jazz", description="musica en vivo", days=-10)
    club = ev(
        "club",
        name="Jazz club",
        description="concierto de jazz musica en vivo",
        venue="V1",
        owner_id="o1",
        days=4,
    )
    festival = ev("festival", name="Festival de blues y jazz", venue="V2", owner_id="o2", days=6)
    football = ev("football", name="Partido de futbol", venue="V3", owner_id="o3", days=2)
    extra = [
        ev(f"f{k:02d}", name=f"Feria {k}", venue=f"W{k}", owner_id=f"p{k}", days=20 + k)
        for k in range(fillers)
    ]
    events = [football, festival, club, *extra]
    sales = {e.id: 5 for e in events} if sales_mode == "equal" else None
    dense = None
    purchased_events = {"jazz": bought}
    if mode == "dense":
        dims = 3 + fillers
        vectors = {
            "club": [0.99, 0.141, 0.0] + [0.0] * fillers,
            "festival": [0.86, 0.51, 0.0] + [0.0] * fillers,
            "football": [0.05, 0.0, 0.9987] + [0.0] * fillers,
        }
        for k, e in enumerate(extra):
            v = [0.0] * dims
            v[0], v[3 + k] = 0.04 - 0.001 * k, 1.0
            vectors[e.id] = v
        profile = [1.0] + [0.0] * (dims - 1)
        scores = {k: dense_score(profile, None, v) or 0.0 for k, v in vectors.items()}
        dense = DenseSignal(scores=scores, vectors=vectors)
        purchased_events = {}
    return recommend(
        events=events,
        now=NOW,
        limit=10,
        purchases=[Purchase("jazz", 1, NOW - timedelta(days=10))],
        purchased_events=purchased_events,
        sales=sales,
        dense=dense,
    )


@pytest.mark.parametrize("fillers", [0, 1, 5, 27])
@pytest.mark.parametrize("sales_mode", ["none", "equal"])
@pytest.mark.parametrize("mode", ["dense", "lexical"])
def test_history_drives_semantic_similarity_with_any_number_of_less_related_events(
    mode, sales_mode, fillers
):
    """Spec 'History drives semantic similarity': festival above football, however many
    events less related than the football match are in the catalog."""
    result = ids(_jazz_catalog(mode, sales_mode, fillers))
    assert result[:2] == ["club", "festival"]
    assert result.index("festival") < result.index("football")


def _crowded_catalog(second: str) -> tuple[list[EventInfo], DenseSignal]:
    """A (rank 1), `second` (rank 2), 27 clones of A (ranks 3-29) and a distinct X (rank 30)."""
    dims = 4
    second_vectors = {"d": [0.9, 0.436, 0.0, 0.0], "m": [0.3, 0.0, 0.954, 0.0]}
    vectors = {"a": [1.0, 0.0, 0.0, 0.0], second: second_vectors[second], "x": [0.0, 0.0, 0.0, 1.0]}
    scores = {"a": 0.99, second: 0.95, "x": 0.1}
    events = [ev("a", days=1), ev(second, days=2), ev("x", days=40)]
    for k in range(27):
        name = f"clone{k:02d}"
        vectors[name] = [1.0, 0.001 * (k + 1)] + [0.0] * (dims - 2)
        scores[name] = 0.9 - k * 0.01
        events.append(ev(name, days=4 + k))
    return events, DenseSignal(scores=scores, vectors=vectors)


def test_a_near_duplicate_at_rank_2_beats_a_distinct_item_at_rank_30():
    """Reviewer probe: with a flat relevance the rank-30 distinct item beat the rank-2 duplicate."""
    events, dense = _crowded_catalog("d")
    assert ids(recommend(events=events, now=NOW, limit=2, dense=dense)) == ["a", "d"]


def test_a_more_relevant_mildly_redundant_item_beats_a_distinct_far_item():
    events, dense = _crowded_catalog("m")
    assert ids(recommend(events=events, now=NOW, limit=2, dense=dense)) == ["a", "m"]


def test_a_single_dense_candidate_is_returned():
    result = recommend(
        events=[ev("only")],
        now=NOW,
        dense=DenseSignal(scores={"only": 0.2}, vectors={"only": [1.0]}),
    )
    assert ids(result) == ["only"]


def test_equal_dense_scores_keep_the_start_order():
    events = [ev("a", days=1), ev("b", days=2)]
    dense = DenseSignal(scores={"a": 0.5, "b": 0.5}, vectors={"a": [1.0, 0.0], "b": [0.0, 1.0]})
    assert ids(recommend(events=events, now=NOW, dense=dense)) == ["a", "b"]


def test_a_dense_pool_with_no_positive_cosine_still_returns_the_diverse_items():
    """Every cosine is clipped to 0: relevance is 1.0 for all and only diversity decides."""
    events = [ev("a", days=1), ev("b", days=2), ev("c", days=3)]
    vectors = {"a": [1.0, 0.0], "b": [1.0, 0.0], "c": [0.0, 1.0]}
    dense = DenseSignal(scores={"a": -0.2, "b": -0.2, "c": -0.2}, vectors=vectors)
    assert ids(recommend(events=events, now=NOW, dense=dense)) == ["a", "c", "b"]


def test_a_zero_relevance_single_item_is_returned():
    dense = DenseSignal(scores={"only": 0.0}, vectors={"only": [1.0]})
    assert ids(recommend(events=[ev("only")], now=NOW, dense=dense)) == ["only"]


def test_events_with_no_signal_never_outrank_events_with_one():
    past = ev("past", name="jazz", venue="V0", owner_id="o0", days=-3)
    weak = ev("weak", name="blues jazz festival", venue="V1", owner_id="o1", days=9)
    none = ev("none", name="futbol", venue="V2", owner_id="o2", days=1)
    result = recommend(
        events=[none, weak],
        now=NOW,
        purchases=[Purchase("past", 1, NOW - timedelta(days=3))],
        purchased_events={"past": past},
    )
    assert ids(result) == ["weak", "none"]


def test_fused_scores_that_are_equal_in_exact_arithmetic_tie_on_start_then_id():
    a_total = fuse([(0.7, {"a": 1}), (0.3, {"a": 1})])["a"]
    b_total = fuse([(1.0, {"b": 1})])["b"]
    assert a_total != b_total  # float noise: 0.7/61 + 0.3/61 differs from 1.0/61 by ~1e-18
    events = [ev("a", days=1), ev("b", days=2)]
    assert order_by_score(events, {"a": a_total, "b": b_total}) == ["a", "b"]
    events = [ev("a", days=2), ev("b", days=1)]
    assert order_by_score(events, {"a": a_total, "b": b_total}) == ["b", "a"]


def test_without_dense_vectors_for_purchases_the_nearest_purchase_falls_back_to_lexical():
    from recommendations_service.domain.reasons import SIMILAR_TO_PURCHASE

    past = ev("past", name="Orquesta sinfonica", venue="V0", owner_id="o0", days=-9)
    gala = ev("gala", name="Gala de orquesta sinfonica", venue="V1", owner_id="o1", days=5)
    result = recommend(
        events=[gala],
        now=NOW,
        purchases=[Purchase("past", 1, NOW - timedelta(days=9))],
        purchased_events={"past": past},
        dense=DenseSignal(scores={"gala": 0.9}, vectors={"gala": [1.0, 0.0]}),
    )
    similar = [r for r in result.items[0].reasons if r.kind == SIMILAR_TO_PURCHASE]
    assert [(r.event_id, r.event_name) for r in similar] == [("past", "Orquesta sinfonica")]


@pytest.mark.parametrize("limit", [0, -1, -5])
def test_a_limit_of_zero_or_less_returns_nothing(limit):
    events = [ev("a", days=1), ev("b", days=2)]
    popularity = recommend(events=events, now=NOW, limit=limit)
    assert popularity.items == ()
    hybrid = recommend(events=events, now=NOW, limit=limit, preference_text="evento")
    assert hybrid.items == ()


def test_a_purchase_without_tickets_is_not_part_of_the_profile():
    liked = ev("liked", name="Orquesta sinfonica", venue="V1", owner_id="o1", days=-9)
    empty = ev("empty", name="Partido de futbol", venue="V2", owner_id="o2", days=-9)
    football = ev("f", name="Partido de futbol", venue="V3", owner_id="o3", days=1)
    gala = ev("g", name="Gala orquesta sinfonica", venue="V4", owner_id="o4", days=5)
    result = recommend(
        events=[football, gala],
        now=NOW,
        purchases=[
            Purchase("liked", 1, NOW - timedelta(days=9)),
            Purchase("empty", 0, NOW - timedelta(days=9)),
        ],
        purchased_events={"liked": liked, "empty": empty},
    )
    assert ids(result)[0] == "g"
    football_item = next(i for i in result.items if i.event.id == "f")
    assert all(r.event_id != "empty" for r in football_item.reasons)


# --- fix round 3: float noise, tie-break and rounding contracts -----------------------------


def test_mmr_relevance_values_are_rounded_to_9_decimals():
    relevance = mmr_relevance(["a", "b"], {"a": 0.7, "b": 0.3}, None, None)
    assert relevance == {"a": 1.0, "b": round(0.3 / 0.7, 9)}


def test_mmr_relevance_ties_inputs_that_differ_by_less_than_the_9th_decimal():
    pool = ["a", "b"]
    assert mmr_relevance(pool, {"a": 0.1 + 0.2, "b": 0.3}, None, None) == {"a": 1.0, "b": 1.0}
    # 0.3000000004 and 0.2999999996 round to the same 9-decimal value, 0.3.
    noisy = {"a": 0.3000000004, "b": 0.2999999996}
    assert mmr_relevance(pool, noisy, None, None) == {"a": 1.0, "b": 1.0}


def test_the_reported_score_is_the_fused_score_rounded_to_9_decimals():
    result = recommend(
        events=[ev("a", days=1)],
        now=NOW,
        dense=DenseSignal(scores={"a": 0.5}, vectors={"a": [1.0]}),
        sales={"a": 3},
    )
    assert result.items[0].score == round(1.0 / 61 + 0.3 / 61, 9)


def _by_start(starts: dict[str, int]):
    return lambda i: (NOW + timedelta(days=starts[i]), i)


# Pairs (relevance, similarity to "c") whose MMR values are equal in exact arithmetic
# (0.7 * 0.1 - 0.3 * 0.0 == 0.7 * 0.4 - 0.3 * 0.7) but not in floating point.
_NOISY = {"c": (1.0, 0.0), "a": (0.1, 0.0), "b": (0.4, 0.7)}


@pytest.mark.parametrize("input_order", [["c", "a", "b"], ["c", "b", "a"]])
@pytest.mark.parametrize("earlier", ["a", "b"])
def test_mmr_ties_are_decided_by_the_tie_break_key_not_by_float_noise(input_order, earlier):
    assert 0.7 * 0.1 - 0.3 * 0.0 != 0.7 * 0.4 - 0.3 * 0.7  # the noise this test is about
    relevance = {k: v[0] for k, v in _NOISY.items()}

    def similarity(x: str, y: str) -> float:
        return _NOISY[x if y == "c" else y][1]

    later = "b" if earlier == "a" else "a"
    starts = {"c": 0, earlier: 1, later: 2}
    picked = mmr_select(input_order, relevance, similarity, 2, tie_break=_by_start(starts))
    assert picked == ["c", earlier]


@pytest.mark.parametrize("x_day,y_day", [(5, 2), (2, 5)])
def test_dense_scores_equal_up_to_float_noise_tie_on_start(x_day, y_day):
    """0.1 + 0.2 against 0.3: the float that is larger must not decide, the start does."""
    dense = DenseSignal(
        scores={"x": 0.1 + 0.2, "y": 0.3, "z": 0.05},
        vectors={"x": [1.0, 0.0, 0.0], "y": [0.0, 1.0, 0.0], "z": [0.0, 0.0, 1.0]},
    )
    events = [ev("x", days=x_day), ev("y", days=y_day), ev("z", days=9)]
    result = recommend(events=events, now=NOW, limit=3, dense=dense)
    assert ids(result)[:2] == (["y", "x"] if y_day < x_day else ["x", "y"])


@pytest.mark.parametrize("a_day,b_day", [(2, 5), (5, 2)])
def test_equal_mmr_values_with_a_different_fused_order_are_decided_by_the_start(a_day, b_day):
    """a: dense 0.5 (rank 2). b: dense 0.2 (rank 3) and the best seller, so its RRF score is
    higher and the fused order puts it first. Their relevance is equal (0.5 / 1.3), so the
    second pick is decided by the tie rule, not by the fused order."""
    dense = DenseSignal(
        scores={"a": 0.5, "b": 0.2, "c": 0.9},
        vectors={"a": [1.0, 0.0, 0.0], "b": [0.0, 1.0, 0.0], "c": [0.0, 0.0, 1.0]},
    )
    events = [ev("a", days=a_day), ev("b", days=b_day), ev("c", days=1)]
    result = recommend(events=events, now=NOW, limit=3, dense=dense, sales={"b": 10})
    scores = {item.event.id: item.score for item in result.items}
    assert scores["b"] > scores["a"]  # the fused order is b before a
    assert ids(result)[:2] == ["c", "a" if a_day < b_day else "b"]


@pytest.mark.parametrize("history", [False, True])
def test_text_matches_outrank_unrelated_bestsellers_without_dense_scores(history):
    past = ev("past", name="Fútbol", days=-1)
    matches = [ev(f"jazz-{n}", name="Jazz", venue="Club", owner_id="band") for n in range(2)]
    football = ev("football", name="Fútbol")
    result = recommend(
        events=[football, *matches],
        now=NOW,
        purchases=[Purchase("past", 1, NOW)] if history else [],
        purchased_events={"past": past} if history else {},
        sales={"football": 100},
        preference_text="Busco jazz en vivo",
    )
    assert ids(result) == ["jazz-0", "jazz-1", "football"]


def test_text_match_enters_a_pool_crowded_with_bestsellers_matching_purchase_history():
    past = ev("past", name="Fútbol", days=-1)
    football = [ev(f"football-{n}", name="Fútbol") for n in range(MMR_POOL)]
    jazz = ev("jazz", name="Jazz", venue="Club", owner_id="band")
    result = recommend(
        events=[*football, jazz],
        now=NOW,
        limit=1,
        purchases=[Purchase("past", 10, NOW)],
        purchased_events={"past": past},
        sales={e.id: 50 for e in football},
        preference_text="Busco jazz en vivo",
    )
    assert ids(result) == ["jazz"]


def test_dense_signal_can_rank_an_event_without_shared_preference_terms_first():
    result = recommend(
        events=[ev("sax", name="Saxofón"), ev("jazz", name="Jazz")],
        now=NOW,
        preference_text="jazz",
        sales={"sax": 8},
        dense=DenseSignal(scores={"sax": 1.0, "jazz": 0.05}),
    )
    assert ids(result) == ["sax", "jazz"]
