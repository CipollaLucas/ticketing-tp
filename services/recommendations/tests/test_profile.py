"""Profile weights and the dense score (design D4). Fixed vectors, no embedding provider."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from recommendations_service.domain.profile import (
    HISTORY_LIMIT,
    Purchase,
    dense_cosine,
    dense_score,
    history_weight,
    lexical_profile,
    purchase_weights,
    weighted_centroid,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def test_weight_of_one_ticket_bought_now_is_one():
    assert history_weight(tickets=1, age_days=0) == 1.0


def test_weight_grows_with_the_log_of_tickets():
    assert math.isclose(history_weight(tickets=4, age_days=0), 1 + math.log(4))


def test_weight_halves_every_90_days():
    assert math.isclose(history_weight(1, 90), 0.5)
    assert math.isclose(history_weight(1, 180), 0.25)
    assert math.isclose(history_weight(3, 90), (1 + math.log(3)) * 0.5)


def test_a_purchase_dated_in_the_future_is_not_boosted():
    assert history_weight(1, -10) == 1.0


def test_purchase_weights_use_the_age_at_now():
    purchase = Purchase("a", 2, NOW - timedelta(days=90))
    [(kept, weight)] = purchase_weights([purchase], NOW)
    assert kept is purchase
    assert math.isclose(weight, (1 + math.log(2)) * 0.5)


def test_only_the_latest_50_purchases_count_newest_first():
    purchases = [Purchase(f"e{i:03d}", 1, NOW - timedelta(days=i)) for i in range(60)]
    weighted = purchase_weights(purchases, NOW)
    assert HISTORY_LIMIT == 50
    assert [p.event_id for p, _ in weighted] == [f"e{i:03d}" for i in range(50)]


def test_purchases_bought_at_the_same_instant_are_ordered_by_event_id():
    same = NOW - timedelta(days=1)
    weighted = purchase_weights([Purchase("b", 1, same), Purchase("a", 1, same)], NOW)
    assert [p.event_id for p, _ in weighted] == ["a", "b"]


def test_weighted_centroid_is_the_weighted_mean():
    centroid = weighted_centroid([([1.0, 0.0], 3.0), ([0.0, 1.0], 1.0)])
    assert centroid == pytest.approx([0.75, 0.25])


def test_weighted_centroid_without_vectors_or_weight_is_none():
    assert weighted_centroid([]) is None
    assert weighted_centroid([([1.0, 0.0], 0.0)]) is None


def test_dense_cosine_basics():
    assert dense_cosine([1.0, 0.0], [2.0, 0.0]) == pytest.approx(1.0)
    assert dense_cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert dense_cosine([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_dense_score_is_the_mean_of_the_parts_present():
    centroid = [1.0, 0.0]
    preference = [0.0, 1.0]
    event = [1.0, 1.0]
    both = dense_score(centroid, preference, event)
    assert both == pytest.approx((math.sqrt(0.5) + math.sqrt(0.5)) / 2)
    assert dense_score(centroid, None, [1.0, 0.0]) == pytest.approx(1.0)
    assert dense_score(None, preference, [1.0, 0.0]) == pytest.approx(0.0)
    assert dense_score(None, None, event) is None


def test_dense_score_mean_mixes_both_parts():
    # history says 1.0, preference says 0.0: the mean is 0.5.
    assert dense_score([1.0, 0.0], [0.0, 1.0], [1.0, 0.0]) == pytest.approx(0.5)


def test_history_drives_semantic_similarity():
    """Spec scenario: a jazz buyer sees the blues and jazz festival above the football match."""
    jazz_concert = [0.9, 0.1, 0.0]
    blues_jazz_festival = [0.8, 0.3, 0.1]
    football_match = [0.0, 0.1, 0.95]
    centroid = weighted_centroid(purchase_vectors([jazz_concert]))
    festival = dense_score(centroid, None, blues_jazz_festival)
    football = dense_score(centroid, None, football_match)
    assert festival is not None and football is not None
    assert festival > football


def purchase_vectors(vectors: list[list[float]]) -> list[tuple[list[float], float]]:
    return [(v, 1.0) for v in vectors]


def test_recent_purchases_pull_the_centroid_more_than_old_ones():
    old = Purchase("old", 1, NOW - timedelta(days=270))
    recent = Purchase("recent", 1, NOW - timedelta(days=1))
    vectors = {"old": [1.0, 0.0], "recent": [0.0, 1.0]}
    weighted = [(vectors[p.event_id], w) for p, w in purchase_weights([old, recent], NOW)]
    centroid = weighted_centroid(weighted)
    assert centroid is not None
    assert centroid[1] > centroid[0]


def test_lexical_profile_is_the_weighted_sum_plus_the_preference_vector():
    profile = lexical_profile(
        [({"jazz": 1.0, "night": 2.0}, 2.0), ({"jazz": 1.0}, 0.5)],
        {"comedy": 1.5, "jazz": 1.0},
    )
    assert profile == {"jazz": pytest.approx(2.0 + 0.5 + 1.0), "night": 4.0, "comedy": 1.5}


def test_lexical_profile_without_parts_is_empty():
    assert lexical_profile([], None) == {}


def test_tickets_at_or_below_zero_weigh_nothing():
    assert history_weight(tickets=0, age_days=0) == 0.0
    assert history_weight(tickets=-2, age_days=10) == 0.0


def test_purchases_without_tickets_are_skipped_before_the_latest_50_are_taken():
    purchases = [Purchase("empty", 0, NOW)] + [
        Purchase(f"e{i:02d}", 1, NOW - timedelta(days=i + 1)) for i in range(50)
    ]
    weighted = purchase_weights(purchases, NOW)
    assert len(weighted) == 50
    assert "empty" not in [p.event_id for p, _ in weighted]
