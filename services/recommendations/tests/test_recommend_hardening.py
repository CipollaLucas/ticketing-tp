"""Hardening of the recommend_for_customer use case (review of the U9 unit).

Each test here failed against the use case as first committed (52ddda4): see the report in
`docs/evidencias/2026-12-12-stage-ii-recommendations-cache/5.5-reindex.md`.
"""

import pytest
from fakes import (
    CUSTOMER,
    make_event,
    purchase,
)
from test_recommend_use_case import World, ids

from recommendations_service.application import recommend as recommend_module
from recommendations_service.domain.ranking import MMR_POOL, DenseSignal


@pytest.fixture
def world() -> World:
    return World()


def capture_dense(monkeypatch: pytest.MonkeyPatch) -> list[DenseSignal | None]:
    """Record the dense signal the use case hands to the ranking domain."""
    seen: list[DenseSignal | None] = []
    real = recommend_module.recommend

    def spy(**kwargs):
        seen.append(kwargs["dense"])
        return real(**kwargs)

    monkeypatch.setattr(recommend_module, "recommend", spy)
    return seen


# --- 1. MMR vectors for every candidate that has one --------------------------------------------


def test_vectors_are_loaded_for_every_candidate_not_only_the_dense_top_30(
    world: World, monkeypatch: pytest.MonkeyPatch
):
    """A candidate far outside the dense top 30 enters the MMR pool through popularity (RRF is
    by fused score), so MMR must compare it with dense vectors like the others."""
    bought = make_event(1, "Noche de jazz", venue="Club Uno", days=-20)
    # 40 events close to jazz with no word in common with the history (no lexical signal);
    # more "football" noise means less similar, so the dense ranks are all distinct.
    near = [
        make_event(n, f"Saxofon {n}", description="football " * (n - 2), days=n)
        for n in range(2, 42)
    ]
    popular = make_event(100, "Partido de futbol", venue="Estadio", days=5)
    world.catalog.events = [*near, popular]
    world.catalog.details = {bought.id: bought}
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}
    world.signals.sales = {popular.id: 1000}
    seen = capture_dense(monkeypatch)

    result = world.run(limit=20)

    (dense,) = seen
    assert dense is not None
    assert len(near) > MMR_POOL
    assert dense.scores[popular.id] == min(dense.scores.values())  # last by dense score
    assert popular.id in ids(result)  # it did enter the pool, through popularity
    assert {e.id for e in [*near, popular]} <= set(dense.vectors)
