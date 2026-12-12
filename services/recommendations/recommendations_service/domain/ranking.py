"""Hybrid ranking (design D4): three rankings, weighted RRF, then MMR. Pure and deterministic.

Nothing here reads a clock, a random source or the network: `now` is an input, and every tie is
broken by earlier start, then event id. Events that score the same share a rank, so equal sales
or equal lexical scores do not favour one event over the other in the fusion.
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from recommendations_service.domain.catalog import PUBLISHED, EventInfo
from recommendations_service.domain.lexical import SparseVector, TfidfModel, cosine, tokenize
from recommendations_service.domain.profile import (
    Purchase,
    dense_cosine,
    lexical_profile,
    purchase_weights,
)
from recommendations_service.domain.reasons import Reason, build_reasons

RRF_K = 60
WEIGHT_DENSE = 1.0
WEIGHT_LEXICAL = 0.7
WEIGHT_POPULARITY = 0.3
MMR_LAMBDA = 0.7
MMR_POOL = 30
SCORE_DECIMALS = 9  # scores equal up to this many decimals share a rank

Strategy = Literal["hybrid", "popularity"]
HYBRID: Strategy = "hybrid"
POPULARITY: Strategy = "popularity"


@dataclass(frozen=True)
class DenseSignal:
    """Dense scores of the candidates (higher is closer) and the vectors behind them.

    `vectors` holds candidate and purchased-event vectors; MMR and the reasons use them.
    """

    scores: Mapping[str, float]
    vectors: Mapping[str, Sequence[float]] = field(default_factory=dict)


@dataclass(frozen=True)
class Recommendation:
    event: EventInfo
    score: float
    reasons: tuple[Reason, ...] = ()


@dataclass(frozen=True)
class RankingResult:
    items: tuple[Recommendation, ...]
    strategy: Strategy


def _start_then_id(event: EventInfo) -> tuple[datetime, str]:
    return (event.start_at, event.id)


def eligible_candidates(
    events: Iterable[EventInfo], purchased_ids: Collection[str], now: datetime
) -> list[EventInfo]:
    """Published events that have not started and are not among the purchases."""
    return [
        e
        for e in events
        if e.status == PUBLISHED and e.start_at > now and e.id not in purchased_ids
    ]


def order_by_score(events: Iterable[EventInfo], scores: Mapping[str, float]) -> list[str]:
    """Ids of the events that have a score: highest first, ties by earlier start, then id."""
    scored = [e for e in events if e.id in scores]
    scored.sort(key=lambda e: (-round(scores[e.id], SCORE_DECIMALS), *_start_then_id(e)))
    return [e.id for e in scored]


def competition_ranks(scores: Mapping[str, float]) -> dict[str, int]:
    """1-based ranks, highest score first; equal scores share the best rank (1, 1, 3, ...)."""
    ordered = sorted(scores.items(), key=lambda kv: (-round(kv[1], SCORE_DECIMALS), kv[0]))
    ranks: dict[str, int] = {}
    previous: float | None = None
    rank = 0
    for position, (event_id, score) in enumerate(ordered, start=1):
        value = round(score, SCORE_DECIMALS)
        if value != previous:
            rank, previous = position, value
        ranks[event_id] = rank
    return ranks


def popularity_ranks(events: Iterable[EventInfo], sales: Mapping[str, int]) -> dict[str, int]:
    """Ranks by tickets sold; only events with at least one ticket take part."""
    return competition_ranks({e.id: float(sales[e.id]) for e in events if sales.get(e.id, 0) > 0})


def fuse(rankings: Iterable[tuple[float, Mapping[str, int]]]) -> dict[str, float]:
    """Weighted RRF: `score(e) = sum over rankings of weight / (60 + rank)`."""
    fused: dict[str, float] = {}
    for weight, ranks in rankings:
        for event_id, rank in ranks.items():
            fused[event_id] = fused.get(event_id, 0.0) + weight / (RRF_K + rank)
    return fused


def mmr_relevance(ids: Iterable[str], fused: Mapping[str, float]) -> dict[str, float]:
    """Relevance in [0, 1] for MMR: min-max of the fused scores of the items that have one.

    RRF scores of ranks 1 and 30 differ by only about 1.5x, so dividing by the best score would
    make every item look almost equally relevant and let the redundancy term decide. Scaling
    over the range that is actually present keeps relevance and similarity on the same scale.
    The best item gets 1.0 and the worst scored item 0.0; when all scores are equal (or there
    is one item) every scored item gets 1.0. Items with no fused score get 0.0.
    """
    scored = [i for i in ids if fused.get(i, 0.0) > 0]
    if not scored:
        return {i: 0.0 for i in ids}
    low = min(fused[i] for i in scored)
    high = max(fused[i] for i in scored)
    span = high - low
    relevance = {i: 0.0 for i in ids}
    for i in scored:
        relevance[i] = (fused[i] - low) / span if round(span, SCORE_DECIMALS) > 0 else 1.0
    return relevance


def mmr_select(
    ordered_ids: Sequence[str],
    relevance: Mapping[str, float],
    similarity: Callable[[str, str], float],
    limit: int,
    lam: float = MMR_LAMBDA,
) -> list[str]:
    """MMR over the first 30 ids: `lam * relevance - (1 - lam) * max similarity to the picked`.

    The input order breaks ties, so a caller that passes the fused order keeps its tie rules.
    """
    remaining = list(ordered_ids[:MMR_POOL])
    picked: list[str] = []
    while remaining and len(picked) < limit:
        best_id = remaining[0]
        best_value: float | None = None
        for candidate in remaining:
            redundancy = max((similarity(candidate, p) for p in picked), default=0.0)
            value = lam * relevance[candidate] - (1 - lam) * redundancy
            if best_value is None or value > best_value:
                best_id, best_value = candidate, value
        picked.append(best_id)
        remaining.remove(best_id)
    return picked


def recommend(
    *,
    events: Sequence[EventInfo],
    now: datetime,
    limit: int = 10,
    purchases: Sequence[Purchase] | None = None,
    purchased_events: Mapping[str, EventInfo] | None = None,
    sales: Mapping[str, int] | None = None,
    preference_text: str | None = None,
    dense: DenseSignal | None = None,
) -> RankingResult:
    """Rank the catalog for one customer.

    `purchases` and `sales` are None when Ticketing's signals are unavailable; `dense` is None
    when the embedding provider is. Only the rankings that exist take part in the fusion.
    """
    limit = max(limit, 0)
    purchases = list(purchases or [])
    purchased_events = purchased_events or {}
    candidates = eligible_candidates(events, {p.event_id for p in purchases}, now)

    weighted = [
        (p, w) for p, w in purchase_weights(purchases, now) if p.event_id in purchased_events
    ]
    preference_tokens = tokenize(preference_text or "")

    event_vectors = _lexical_vectors(
        candidates, [purchased_events[p.event_id] for p, _ in weighted]
    )
    model, vectors = event_vectors
    preference_vector = model.vectorize(preference_tokens) if preference_tokens else None
    profile = lexical_profile([(vectors[p.event_id], w) for p, w in weighted], preference_vector)

    rankings: list[tuple[float, Mapping[str, int]]] = []
    dense_ranks: dict[str, int] = {}
    if dense is not None:
        dense_ranks = competition_ranks(
            {e.id: dense.scores[e.id] for e in candidates if e.id in dense.scores}
        )
        if dense_ranks:
            rankings.append((WEIGHT_DENSE, dense_ranks))
    lexical_ranks: dict[str, int] = {}
    if profile:
        lexical_scores = {e.id: cosine(profile, vectors[e.id]) for e in candidates}
        lexical_ranks = competition_ranks({k: v for k, v in lexical_scores.items() if v > 0})
        if lexical_ranks:
            rankings.append((WEIGHT_LEXICAL, lexical_ranks))
    popularity = popularity_ranks(candidates, sales or {})
    if popularity:
        rankings.append((WEIGHT_POPULARITY, popularity))

    fused = fuse(rankings)
    strategy = HYBRID if (dense_ranks or lexical_ranks) else POPULARITY
    by_id = {e.id: e for e in candidates}
    ordered = order_by_score(candidates, {e.id: fused.get(e.id, 0.0) for e in candidates})

    if strategy == HYBRID:
        # Events with no signal at all never take a slot from one that has a signal.
        pool = ordered[:MMR_POOL]
        relevance = mmr_relevance(pool, fused)
        with_signal = [i for i in pool if fused.get(i, 0.0) > 0]
        without_signal = [i for i in pool if fused.get(i, 0.0) <= 0]

        def similarity(a: str, b: str) -> float:
            if dense is not None and a in dense.vectors and b in dense.vectors:
                return dense_cosine(dense.vectors[a], dense.vectors[b])
            return cosine(vectors[a], vectors[b])

        chosen = mmr_select(with_signal, relevance, similarity, limit)
        chosen += without_signal[: limit - len(chosen)]
    else:
        chosen = ordered[:limit]

    purchased_in_order = [purchased_events[p.event_id] for p, _ in weighted]

    def nearest_purchase(event_id: str) -> tuple[EventInfo, float] | None:
        """The nearest purchased event by the item's strongest signal (dense wins ties)."""
        use_dense = dense is not None and event_id in dense_ranks
        if use_dense and event_id in lexical_ranks:
            use_dense = dense_ranks[event_id] <= lexical_ranks[event_id]
        if not use_dense and event_id not in lexical_ranks:
            return None
        best: tuple[EventInfo, float] | None = None
        if use_dense and dense is not None:
            for purchase in purchased_in_order:
                a, b = dense.vectors.get(event_id), dense.vectors.get(purchase.id)
                if a is not None and b is not None:
                    value = dense_cosine(a, b)
                    if best is None or value > best[1]:
                        best = (purchase, value)
            if best is not None:
                return best
        # No dense vectors for the purchases (or the lexical signal is stronger): use TF-IDF.
        for purchase in purchased_in_order:
            value = cosine(vectors[event_id], vectors[purchase.id])
            if best is None or value > best[1]:
                best = (purchase, value)
        return best

    items = tuple(
        Recommendation(
            by_id[i],
            fused.get(i, 0.0),
            build_reasons(
                by_id[i],
                purchased=purchased_in_order,
                nearest=nearest_purchase(i),
                preference_tokens=preference_tokens,
                popular=i in popularity,
            ),
        )
        for i in chosen
    )
    return RankingResult(items=items, strategy=strategy)


def _lexical_vectors(
    candidates: Sequence[EventInfo], purchased: Sequence[EventInfo]
) -> tuple[TfidfModel, dict[str, SparseVector]]:
    """TF-IDF fitted over candidates and purchased events; a vector for each of them."""
    tokens = {e.id: e.tokens for e in [*purchased, *candidates]}
    model = TfidfModel.fit(tokens.values())
    return model, {event_id: model.vectorize(t) for event_id, t in tokens.items()}
