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


def test_near_duplicate_events_do_not_crowd_out_another_relevant_event():
    """Spec: with 3 near-identical matches and a fourth match, asking for 3 includes the fourth."""
    clones = [ev(f"clone{i}", days=i + 1) for i in range(3)]
    other = ev("other", days=5)
    vectors = {
        "clone0": [1.0, 0.0, 0.0],
        "clone1": [0.999, 0.04, 0.0],
        "clone2": [0.998, 0.06, 0.0],
        "other": [0.8, 0.0, 0.6],
    }
    scores = {e: dense_cosine_to_profile(vectors[e]) for e in vectors}
    result = recommend(
        events=[*clones, other],
        now=NOW,
        limit=3,
        purchases=[Purchase("past", 1, NOW - timedelta(days=5))],
        purchased_events={"past": ev("past", days=-5)},
        dense=DenseSignal(scores=scores, vectors=vectors),
    )
    assert "other" in ids(result)
    assert len(ids(result)) == 3


def dense_cosine_to_profile(vector: list[float]) -> float:
    profile = [1.0, 0.0, 0.0]
    return dense_score(profile, None, vector) or 0.0


def test_diversity_also_works_on_lexical_similarity_alone():
    same_words = "orquesta sinfonica beethoven sala principal"
    clones = [ev(f"clone{i}", name=same_words, days=i + 1) for i in range(3)]
    other = ev("other", name="orquesta mozart", description="cuerdas", days=5)
    past = ev("past", name="orquesta sinfonica beethoven", days=-5)
    result = recommend(
        events=[*clones, other],
        now=NOW,
        limit=3,
        purchases=[Purchase("past", 1, NOW - timedelta(days=5))],
        purchased_events={"past": past},
    )
    assert "other" in ids(result)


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


def test_dense_outweighs_lexical_when_each_ranks_a_different_event_first():
    past = ev("past", name="jazz club noche", venue="V0", owner_id="o0", days=-3)
    lexical_pick = ev("lexical", name="jazz club noche", venue="V1", owner_id="o1", days=5)
    dense_pick = ev("dense", name="jazz", venue="V2", owner_id="o2", days=5)
    result = recommend(
        events=[lexical_pick, dense_pick],
        now=NOW,
        limit=1,
        purchases=[Purchase("past", 1, NOW - timedelta(days=3))],
        purchased_events={"past": past},
        dense=DenseSignal(
            scores={"lexical": 0.1, "dense": 0.9},
            vectors={"lexical": [1.0, 0.0], "dense": [0.0, 1.0]},
        ),
    )
    # dense: 1/61 + 0.7/62 against 1/62 + 0.7/61.
    assert ids(result) == ["dense"]
