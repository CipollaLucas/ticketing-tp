"""Hardening of the recommend_for_customer use case (review of the U9 unit).

Each test here failed against the use case as first committed (52ddda4): see the report in
`docs/evidencias/2026-12-12-stage-ii-recommendations-cache/5.5-reindex.md`.
"""

import pytest
from fakes import (
    CUSTOMER,
    DIMENSIONS,
    make_event,
    purchase,
)
from test_recommend_use_case import MODEL, World, _prefs, ids

from recommendations_service.adapters.embedding import (
    DisabledEmbedding,
    OpenAICompatibleEmbedding,
)
from recommendations_service.application import cache as cache_module
from recommendations_service.application import recommend as recommend_module
from recommendations_service.application.cache import (
    CATALOG_KEY,
    POPULARITY_KEY,
    event_key,
    query_embedding_key,
)
from recommendations_service.application.codec import CacheValueError, loads, vector_from_json
from recommendations_service.application.embedding_keys import content_sha256
from recommendations_service.application.embedding_sync import provider_enabled
from recommendations_service.application.recommend import RecommendForCustomer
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


# --- 2. A hostile or non-conforming cache value is a miss ---------------------------------------

DEEP = "[" * 200_000 + "]" * 200_000  # json.loads raises RecursionError


def test_loads_reports_a_deeply_nested_value_as_a_cache_value_error():
    with pytest.raises(CacheValueError):
        loads(DEEP)


def test_loads_reports_a_value_that_is_not_text_as_a_cache_value_error():
    with pytest.raises(CacheValueError):
        loads(1234)


@pytest.mark.parametrize("hostile", [DEEP, "1234"])
def test_a_hostile_cached_catalog_copy_is_a_miss_read_again_from_events(world: World, hostile: str):
    world.catalog.events = [make_event(1, "Jazz"), make_event(2, "Tango")]
    world.cache.set(CATALOG_KEY, hostile, 60)

    result = world.run()

    assert result.outcome == "ok"
    assert len(world.catalog.list_calls) == 1
    assert sorted(ids(result)) == sorted(e.id for e in world.catalog.events)


@pytest.mark.parametrize("hostile", [DEEP, "[1, 2]"])
def test_a_hostile_cached_popularity_is_a_miss_read_again_from_ticketing(
    world: World, hostile: str
):
    world.catalog.events = [make_event(1, "Jazz"), make_event(2, "Tango")]
    world.signals.sales = {make_event(2, "Tango").id: 5}
    world.cache.set(POPULARITY_KEY, hostile, 300)

    result = world.run()

    assert result.outcome == "ok" and not result.degraded
    assert len(world.signals.popularity_calls) == 1


def test_a_hostile_cached_purchased_event_is_a_miss_read_again_from_events(world: World):
    bought = make_event(1, "Noche de jazz", days=-20)
    world.catalog.events = [make_event(2, "Jazz")]
    world.catalog.details = {bought.id: bought}
    world.signals.purchases = {CUSTOMER: [purchase(bought)]}
    world.cache.set(event_key(bought.id), DEEP, 600)

    result = world.run()

    assert result.outcome == "ok" and result.signals is not None
    assert result.signals.history == "ok"
    assert world.catalog.detail_calls == [bought.id]


# --- 3. A cached query vector of the wrong length is a miss -------------------------------------


def test_vector_from_json_rejects_a_vector_of_another_length():
    assert vector_from_json("[1.0, 2.0]", 2) == [1.0, 2.0]
    with pytest.raises(CacheValueError):
        vector_from_json("[1.0, 2.0]", 3)


def test_a_cached_query_vector_of_the_wrong_length_is_a_miss_not_a_store_error(world: World):
    jazz = make_event(1, "Jazz en vivo", days=5)
    world.catalog.events = [jazz, make_event(2, "Partido de futbol", days=6)]
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz")
    key = query_embedding_key(MODEL, content_sha256(MODEL, "jazz"))
    world.cache.set(key, "[1.0, 2.0, 3.0]", 3600)  # not 768 numbers

    result = world.run()

    assert result.signals is not None and result.signals.semantic == "ok"
    assert [kind for texts, kind in world.embedding.calls if texts == ["jazz"]] == ["query"]
    cached = vector_from_json(world.cache.entries[key][0], DIMENSIONS)
    assert len(cached) == DIMENSIONS


# --- 5. The cache module documents what it holds and the accepted delays ------------------------


def test_the_cache_module_documents_list_terms_and_the_rollback_delay():
    doc = " ".join((cache_module.__doc__ or "").split()).lower()
    assert "reasons[].terms" in doc and "preference text" in doc  # list values: accepted
    assert "keys never" in doc  # ...while keys never hold text
    assert "120 s" in doc and "semantic" in doc and "switched off" in doc  # rollback delay


# --- 6. "Disabled" is read from the provider, not probed with an empty call ---------------------


class _PlainPort:
    """An embedding port written before `enabled` existed: only `embed`."""

    def embed(self, texts, kind):
        raise AssertionError("not used")


def test_provider_enabled_reads_the_attribute_and_defaults_to_enabled():
    assert provider_enabled(DisabledEmbedding()) is False
    assert (
        provider_enabled(OpenAICompatibleEmbedding("http://provider.invalid/v1", "m", DIMENSIONS))
        is True
    )
    assert provider_enabled(_PlainPort()) is True  # a port without the attribute still works


def test_a_request_never_calls_embed_with_no_texts(world: World):
    world.catalog.events = [make_event(1, "Jazz"), make_event(2, "Tango")]
    world.signals.sales = {make_event(1, "Jazz").id: 3}

    world.run()
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz")
    world.run()

    assert world.embedding.calls  # the preference query and the documents were embedded
    assert all(texts for texts, _ in world.embedding.calls)


def test_a_provider_that_reports_itself_disabled_is_not_called_at_all(world: World):
    world.catalog.events = [make_event(1, "Jazz"), make_event(2, "Tango")]
    world.preferences.records[CUSTOMER] = _prefs(world, "jazz")
    world.embedding.reason = "disabled"

    result = world.run()

    assert result.signals is not None and result.signals.semantic == "disabled"
    assert world.embedding.calls == []
    assert world.store.calls == []


def test_a_port_without_enabled_is_treated_as_enabled(world: World):
    use_case = RecommendForCustomer(
        identity=world.identity,
        catalog=world.catalog,
        signals=world.signals,
        preferences=world.preferences,
        embeddings=_PlainPort(),
        embedding_store=world.store,
        cache=world.cache,
        model=MODEL,
        clock=world.clock,
    )
    world.catalog.events = [make_event(1, "Jazz")]
    assert use_case("customer-token-abc", "req", 10).outcome == "ok"  # no history: no embedding
