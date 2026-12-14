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


def _clip01(value: float) -> float:
    return min(max(value, 0.0), 1.0)


def mmr_relevance(
    pool: Sequence[str],
    dense: Mapping[str, float] | None,
    lexical: Mapping[str, float] | None,
    tickets: Mapping[str, int] | None,
) -> dict[str, float]:
    """Relevance in [0, 1] for MMR, from the magnitude of the signals (design D4).

    `relevance(e) = sum of w_s * v_s(e) / sum of w_s` over the signals present (None = absent):
    `v_dense` and `v_lexical` are the cosines clipped to [0, 1], and `v_popularity` is the
    tickets sold over the best tickets in the pool (0 without sales). The result is divided by
    the best relevance in the pool, so the best item has 1.0; when that best is 0 every item
    gets 1.0 and only diversity decides. Values are rounded to 9 decimals, once, so float noise
    never decides a tie.

    The RRF rank is not used here: inside a pool of 30 it is nearly flat, which would let the
    redundancy term override a much more relevant item.
    """
    weights = [
        (WEIGHT_DENSE, dense),
        (WEIGHT_LEXICAL, lexical),
        (WEIGHT_POPULARITY, tickets),
    ]
    total = sum(w for w, signal in weights if signal is not None)
    best_tickets = max((tickets.get(i, 0) for i in pool), default=0) if tickets else 0
    raw: dict[str, float] = {}
    for i in pool:
        acc = 0.0
        if dense is not None:
            acc += WEIGHT_DENSE * _clip01(dense.get(i, 0.0))
        if lexical is not None:
            acc += WEIGHT_LEXICAL * _clip01(lexical.get(i, 0.0))
        if tickets is not None and best_tickets > 0:
            acc += WEIGHT_POPULARITY * max(tickets.get(i, 0), 0) / best_tickets
        raw[i] = round(acc / total, SCORE_DECIMALS) if total else 0.0
    best = max(raw.values(), default=0.0)
    return {i: round(v / best, SCORE_DECIMALS) if best > 0 else 1.0 for i, v in raw.items()}


def mmr_select(
    ordered_ids: Sequence[str],
    relevance: Mapping[str, float],
    similarity: Callable[[str, str], float],
    limit: int,
    lam: float = MMR_LAMBDA,
    tie_break: Callable[[str], tuple[datetime, str]] | None = None,
    preferred_ids: Collection[str] = (),
) -> list[str]:
    """MMR over the first 30 ids: `lam * relevance - (1 - lam) * max similarity to the picked`.

    The value is rounded to 9 decimals before comparing. Ties go to the smallest `tie_break`
    key (earlier start, then id) or, without one, to the input order. Preferred ids are
    selected first, and all picks contribute to the diversity penalty.
    """
    remaining = list(ordered_ids[:MMR_POOL])
    picked: list[str] = []
    while remaining and len(picked) < limit:
        choices = [i for i in remaining if i in preferred_ids] or remaining
        best_id = choices[0]
        best_value: float | None = None
        for candidate in choices:
            redundancy = max((similarity(candidate, p) for p in picked), default=0.0)
            value = round(lam * relevance[candidate] - (1 - lam) * redundancy, SCORE_DECIMALS)
            wins = best_value is None or value > best_value
            if not wins and value == best_value and tie_break is not None:
                wins = tie_break(candidate) < tie_break(best_id)
            if wins:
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
    lexical_scores: dict[str, float] = {}
    if profile:
        lexical_scores = {e.id: cosine(profile, vectors[e.id]) for e in candidates}
        lexical_ranks = competition_ranks({k: v for k, v in lexical_scores.items() if v > 0})
        if lexical_ranks:
            rankings.append((WEIGHT_LEXICAL, lexical_ranks))
    popularity = popularity_ranks(candidates, sales or {})
    if popularity:
        rankings.append((WEIGHT_POPULARITY, popularity))

    # Rounded once: ordering, ties and relevance all use these values.
    fused = {k: round(v, SCORE_DECIMALS) for k, v in fuse(rankings).items()}
    strategy = HYBRID if (dense_ranks or lexical_ranks) else POPULARITY
    by_id = {e.id: e for e in candidates}
    ordered = order_by_score(candidates, {e.id: fused.get(e.id, 0.0) for e in candidates})

    if strategy == HYBRID:
        # Without dense scores, explicit text matches take precedence over history and sales.
        text_matches: set[str] = set()
        if preference_vector and not dense_ranks:
            terms = set(preference_vector)
            text_matches = {i for i in ordered if not terms.isdisjoint(vectors[i])}
            ordered.sort(key=lambda i: i not in text_matches)  # stable within each RRF group
        # Events with no signal at all never take a slot from one that has a signal.
        pool = ordered[:MMR_POOL]
        with_signal = [i for i in pool if fused.get(i, 0.0) > 0]
        without_signal = [i for i in pool if fused.get(i, 0.0) <= 0]
        relevance = mmr_relevance(
            with_signal,
            {e.id: dense.scores[e.id] for e in candidates if e.id in dense.scores}
            if dense is not None and dense_ranks
            else None,
            lexical_scores if lexical_ranks else None,
            sales if popularity and sales is not None else None,
        )

        def similarity(a: str, b: str) -> float:
            if dense is not None and a in dense.vectors and b in dense.vectors:
                return dense_cosine(dense.vectors[a], dense.vectors[b])
            return cosine(vectors[a], vectors[b])

        chosen = mmr_select(
            with_signal,
            relevance,
            similarity,
            limit,
            tie_break=lambda i: (by_id[i].start_at, i),
            preferred_ids=text_matches,
        )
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
