"""Customer profile weights and the dense score (design D4). Pure: `now` is always an input.

A purchase weighs `(1 + ln tickets) * 0.5 ^ (age_days / 90)`: more tickets count more, and the
weight halves every 90 days. Only the latest 50 purchased events take part.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from recommendations_service.domain.lexical import SparseVector

HISTORY_LIMIT = 50
HALF_LIFE_DAYS = 90.0

DenseVector = list[float]


@dataclass(frozen=True)
class Purchase:
    """One purchased event, as Ticketing reports it: tickets held and the latest purchase."""

    event_id: str
    tickets: int
    last_purchased_at: datetime


def history_weight(tickets: int, age_days: float) -> float:
    """`(1 + ln tickets) * 0.5 ^ (age_days / 90)`; a future date counts as age 0.

    A purchase with no tickets (for example a full refund) weighs nothing.
    """
    if tickets <= 0:
        return 0.0
    age = max(age_days, 0.0)
    return (1 + math.log(tickets)) * 0.5 ** (age / HALF_LIFE_DAYS)


def purchase_weights(
    purchases: Iterable[Purchase], now: datetime, limit: int = HISTORY_LIMIT
) -> list[tuple[Purchase, float]]:
    """The latest `limit` purchases with tickets, newest first (ties by event id), with weights."""
    held = (p for p in purchases if p.tickets > 0)
    latest = sorted(held, key=lambda p: (-p.last_purchased_at.timestamp(), p.event_id))
    return [
        (p, history_weight(p.tickets, (now - p.last_purchased_at).total_seconds() / 86400))
        for p in latest[:limit]
    ]


def weighted_centroid(weighted: Iterable[tuple[Sequence[float], float]]) -> DenseVector | None:
    """The weighted mean of the vectors, or None when there is no vector or no weight."""
    items = [(vector, weight) for vector, weight in weighted if weight > 0]
    total = sum(weight for _, weight in items)
    if not items or total <= 0:
        return None
    centroid = [0.0] * len(items[0][0])
    for vector, weight in items:
        for i, value in enumerate(vector):
            centroid[i] += weight * value
    return [value / total for value in centroid]


def dense_cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine of two dense vectors; 0.0 when either has no length."""
    denominator = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    if denominator == 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True)) / denominator


def dense_score(
    history_centroid: Sequence[float] | None,
    preference_vector: Sequence[float] | None,
    event_vector: Sequence[float],
) -> float | None:
    """Mean, over the parts present, of `cos(centroid, e)` and `cos(preference, e)`."""
    parts = [
        dense_cosine(part, event_vector)
        for part in (history_centroid, preference_vector)
        if part is not None
    ]
    return sum(parts) / len(parts) if parts else None


def lexical_profile(
    weighted_purchases: Iterable[tuple[SparseVector, float]],
    preference_vector: SparseVector | None,
) -> SparseVector:
    """The weighted sum of the purchase vectors plus the preference vector."""
    profile: SparseVector = {}
    for vector, weight in weighted_purchases:
        for term, value in vector.items():
            profile[term] = profile.get(term, 0.0) + weight * value
    for term, value in (preference_vector or {}).items():
        profile[term] = profile.get(term, 0.0) + value
    return profile
