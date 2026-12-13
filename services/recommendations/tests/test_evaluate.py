"""The offline hit-rate@5 evaluation (task 10.1): the pure pieces, with no model and no network.

A fake embedding provider that maps the category words of a text to a vector stands in for the
model, so the hybrid path runs here without Ollama. Real-model numbers live in the evidence file.
"""

import itertools
from collections.abc import Sequence
from datetime import timedelta

import pytest

import evaluate
from recommendations_service.domain import ranking
from recommendations_service.domain.embedding import EmbeddingKind, EmbeddingResult
from recommendations_service.domain.lexical import fold
from recommendations_service.domain.profile import Purchase, dense_cosine
from recommendations_service.settings import Settings

CATEGORY_WORDS = ("jazz", "teatro", "comedia", "futbol", "basquet", "familia", "software")


class CategoryEmbedding:
    """Vectors that point at the category words of the text, so same-category events are close."""

    def __init__(self) -> None:
        self.calls: list[EmbeddingKind] = []

    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        self.calls.append(kind)
        return EmbeddingResult.ok([self.vector(t) for t in texts])

    @staticmethod
    def vector(text: str) -> list[float]:
        folded = fold(text)
        return [0.05 + (1.0 if word in folded else 0.0) for word in CATEGORY_WORDS]


class RaisingEmbedding:
    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        raise ConnectionError("no model here")


class UnavailableEmbedding:
    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        return EmbeddingResult.unavailable("timeout")


class WrongCountEmbedding:
    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        return EmbeddingResult.ok([[1.0, 0.0]])


def run(port, users: int = 40, seed: int = 7, resamples: int = 50) -> evaluate.Report:
    return evaluate.evaluate(
        users=users,
        seed=seed,
        resamples=resamples,
        preference_share=0.5,
        port=port,
        model="fake-model",
        base_url="http://fake/v1",
    )


@pytest.fixture(scope="module")
def catalog():
    return evaluate.build_catalog()


# --- The simulated population ---------------------------------------------------------------


def test_the_population_is_deterministic_for_a_seed_and_changes_with_it(catalog):
    first = evaluate.generate_population(catalog, 30, seed=3)
    assert first == evaluate.generate_population(catalog, 30, seed=3)
    assert first != evaluate.generate_population(catalog, 30, seed=4)


def test_every_user_follows_the_generation_rules(catalog):
    for user in evaluate.generate_population(catalog, 80, seed=11):
        ids = [p.event_id for p in user.purchases]
        assert evaluate.MIN_PURCHASES <= len(ids) <= evaluate.MAX_PURCHASES
        assert len(set(ids)) == len(ids), "an event is bought once"
        assert 1 <= len(user.taste) <= 2 and set(user.taste) <= set(evaluate.TASTE_CATEGORIES)
        times = [p.last_purchased_at for p in user.purchases]
        assert all(b - a >= timedelta(days=1) for a, b in itertools.pairwise(times))
        assert times[-1] < evaluate.NOW
        assert all(1 <= p.tickets <= 3 for p in user.purchases)


def test_most_purchases_follow_the_taste_and_some_explore_outside_it(catalog):
    population = evaluate.generate_population(catalog, 200, seed=5)
    flags = [
        evaluate.category_of(p.event_id) in user.taste
        for user in population
        for p in user.purchases
    ]
    share = sum(flags) / len(flags)
    assert 0.7 < share < 0.98, share


def test_a_share_of_the_users_has_a_preference_text_built_from_the_taste(catalog):
    population = evaluate.generate_population(catalog, 200, seed=5, preference_share=0.5)
    with_text = [u for u in population if u.preference_text is not None]
    assert 70 < len(with_text) < 130
    for user in with_text:
        assert user.preference_text == evaluate.preference_text(user.taste)
    assert all(
        u.preference_text is None
        for u in evaluate.generate_population(catalog, 20, seed=5, preference_share=0.0)
    )


# --- The hold-out never leaks -----------------------------------------------------------------


def test_the_held_out_event_is_the_latest_purchase_and_not_in_the_history(catalog):
    for user in evaluate.generate_population(catalog, 80, seed=2):
        latest = max(user.purchases, key=lambda p: p.last_purchased_at)
        assert user.held_out == latest.event_id
        assert user.held_out not in {p.event_id for p in user.history}
        assert len(user.history) == len(user.purchases) - 1 >= 2


def test_candidates_exclude_the_history_but_still_contain_the_held_out_event(catalog):
    sales = {}
    for user in evaluate.generate_population(catalog, 15, seed=2):
        everything = evaluate.top_events(
            evaluate.LEXICAL, catalog, user.history, None, sales, None, limit=100
        )
        assert user.held_out in everything
        assert not {p.event_id for p in user.history} & set(everything)
        assert len(everything) == len(catalog) - len(user.history)


def test_the_held_out_purchase_never_counts_in_the_sales(catalog):
    now = evaluate.NOW
    a = evaluate.SimUser(
        0,
        (),
        None,
        (Purchase("jazz-cuarteto", 2, now - timedelta(days=9)), Purchase("rock-tributo", 5, now)),
    )
    b = evaluate.SimUser(
        1,
        (),
        None,
        (Purchase("rock-tributo", 1, now - timedelta(days=9)), Purchase("jazz-big-band", 4, now)),
    )
    assert evaluate.training_sales([a, b]) == {"jazz-cuarteto": 2, "rock-tributo": 1}


def test_popularity_lists_the_best_sellers_the_user_has_not_bought(catalog):
    sales = {
        "jazz-big-band": 9,
        "rock-tributo": 7,
        "tango-milonga": 5,
        "tech-conferencia-software": 3,
    }
    history = [Purchase("jazz-big-band", 1, evaluate.NOW - timedelta(days=3))]
    top = evaluate.top_events(evaluate.POPULARITY, catalog, history, None, sales, None, limit=3)
    assert top == ["rock-tributo", "tango-milonga", "tech-conferencia-software"]


def test_the_lexical_strategy_uses_the_history(catalog):
    history = [Purchase("jazz-cuarteto", 1, evaluate.NOW - timedelta(days=3))]
    sales = {"futbol-clasico-barrio": 50}
    top = evaluate.top_events(evaluate.LEXICAL, catalog, history, None, sales, None, limit=3)
    assert top[0] in {k for k in catalog if k.startswith("jazz-")} | {"futbol-clasico-barrio"}
    assert sum(k.startswith("jazz-") for k in top) >= 2


def test_the_hybrid_strategy_needs_embeddings(catalog):
    with pytest.raises(ValueError, match="needs embeddings"):
        evaluate.top_events(evaluate.HYBRID, catalog, [], None, {}, None)


# --- The dense signal is the service's ----------------------------------------------------------


def test_the_dense_score_is_the_mean_of_the_history_and_the_preference_cosines(catalog):
    embeddings, reason = evaluate.embed_all(
        CategoryEmbedding(), catalog, ["Me gustan el teatro y las obras con actores."]
    )
    assert embeddings is not None and reason == ""
    text = "Me gustan el teatro y las obras con actores."
    history = [Purchase("jazz-cuarteto", 1, evaluate.NOW - timedelta(days=2))]

    with_text = evaluate.dense_signal(catalog, history, text, embeddings)
    without_text = evaluate.dense_signal(catalog, history, None, embeddings)

    assert with_text is not None and without_text is not None
    docs, query = embeddings.documents, embeddings.queries[text]
    for key in ("jazz-big-band", "teatro-obra-casa"):
        from_history = dense_cosine(docs["jazz-cuarteto"], docs[key])
        from_text = dense_cosine(query, docs[key])
        assert without_text.scores[key] == pytest.approx(from_history)
        assert with_text.scores[key] == pytest.approx((from_history + from_text) / 2)
    assert "jazz-cuarteto" not in with_text.scores, "a purchased event is not a candidate"
    assert evaluate.dense_signal(catalog, [], None, embeddings) is None


def test_the_documents_are_embedded_as_documents_and_the_texts_as_queries(catalog):
    port = CategoryEmbedding()
    embeddings, _ = evaluate.embed_all(port, catalog, ["a", "b", "a"])
    assert port.calls == ["document", "query"]
    assert embeddings is not None and set(embeddings.queries) == {"a", "b"}
    assert set(embeddings.documents) == set(catalog)


# --- Hit-rate and bootstrap -------------------------------------------------------------------


def test_hit_rate_counts_hits_over_trials():
    assert evaluate.hit_rate([True, False, True, True]) == 0.75
    assert evaluate.hit_rate([]) == 0.0


def test_the_bootstrap_interval_of_constant_trials_collapses_to_the_value():
    assert evaluate.bootstrap_interval([1.0] * 30, seed=1, resamples=200) == (1.0, 1.0)
    assert evaluate.bootstrap_interval([0.0] * 30, seed=1, resamples=200) == (0.0, 0.0)
    assert evaluate.bootstrap_interval([], seed=1) == (0.0, 0.0)


def test_the_bootstrap_interval_brackets_the_rate_and_narrows_with_more_trials():
    small = [float(i % 2) for i in range(20)]
    large = [float(i % 2) for i in range(800)]
    low_s, high_s = evaluate.bootstrap_interval(small, seed=9, resamples=1000)
    low_l, high_l = evaluate.bootstrap_interval(large, seed=9, resamples=1000)
    assert low_s < 0.5 < high_s and low_l < 0.5 < high_l
    assert (high_l - low_l) < (high_s - low_s) / 3
    # A 95% interval of 800 fair trials is about +-0.035 (1.96 * sqrt(0.25 / 800)).
    assert 0.45 < low_l and high_l < 0.55


def test_the_bootstrap_is_reproducible_for_a_seed():
    values = [float(i % 3 == 0) for i in range(50)]
    first = evaluate.bootstrap_interval(values, seed=4, resamples=300)
    assert first == evaluate.bootstrap_interval(values, seed=4, resamples=300)
    assert first != evaluate.bootstrap_interval(values, seed=5, resamples=300)


def test_a_paired_difference_is_per_trial_and_needs_the_same_users():
    assert evaluate.paired_difference([True, False, True, False], [False, False, True, True]) == [
        1.0,
        0.0,
        0.0,
        -1.0,
    ]
    with pytest.raises(ValueError, match="same length"):
        evaluate.paired_difference([True], [True, False])


def test_the_summary_reports_count_min_median_max():
    assert evaluate.summarize([0.5, 0.1, 0.9, 0.3]) == evaluate.Summary(4, 0.1, 0.4, 0.9)
    assert evaluate.summarize([]) is None


# --- Weights are only changed inside the block ---------------------------------------------------


def test_fusion_weights_are_set_inside_the_block_and_restored_after_it_even_on_error():
    before = (ranking.WEIGHT_DENSE, ranking.WEIGHT_LEXICAL, ranking.WEIGHT_POPULARITY)
    assert before == (1.0, 0.7, 0.3)
    with evaluate.fusion_weights(0.2, 0.4, 0.6):
        assert (ranking.WEIGHT_DENSE, ranking.WEIGHT_LEXICAL, ranking.WEIGHT_POPULARITY) == (
            0.2,
            0.4,
            0.6,
        )
    with pytest.raises(RuntimeError), evaluate.fusion_weights(0.0, 0.0, 0.0):
        raise RuntimeError("boom")
    assert (ranking.WEIGHT_DENSE, ranking.WEIGHT_LEXICAL, ranking.WEIGHT_POPULARITY) == before


def test_the_default_weight_set_is_the_services_default():
    assert evaluate.WEIGHT_SETS[0] == ("default", (1.0, 0.7, 0.3))


# --- The evaluation end to end -----------------------------------------------------------------


@pytest.mark.parametrize(
    "port", [RaisingEmbedding(), UnavailableEmbedding(), WrongCountEmbedding()]
)
def test_without_a_provider_hybrid_is_skipped_and_the_other_two_are_reported(port):
    report = run(port)

    assert report.rates[evaluate.HYBRID] is None
    assert report.rates[evaluate.POPULARITY] is not None
    assert report.rates[evaluate.LEXICAL] is not None
    assert report.sensitivity == {} and report.similarity is None
    assert report.hybrid_reason
    text = evaluate.format_report(report)
    assert evaluate.HYBRID_SKIPPED in text
    assert text.count("skipped") >= 4
    assert all(PERSONA in text for PERSONA in evaluate.persona_names())


def test_the_main_function_exits_zero_and_says_so_when_the_provider_raises(capsys):
    status = evaluate.main(
        ["--users", "12", "--resamples", "20"], port_factory=lambda args: RaisingEmbedding()
    )
    out = capsys.readouterr().out
    assert status == 0
    assert "hybrid: skipped (no embedding provider)" in out


def test_with_a_provider_all_three_strategies_sensitivity_and_similarity_are_reported():
    report = run(CategoryEmbedding(), users=60)

    assert all(report.rates[name] is not None for name in evaluate.STRATEGIES)
    assert list(report.sensitivity) == [name for name, _ in evaluate.WEIGHT_SETS]
    assert report.sensitivity["default"] == report.rates[evaluate.HYBRID]
    assert report.similarity is not None
    assert report.similarity.same_category and report.similarity.different_category
    # The category fake makes same-category events closer: the metric must see that.
    assert report.similarity.same_category.median > report.similarity.different_category.median
    assert (ranking.WEIGHT_DENSE, ranking.WEIGHT_LEXICAL, ranking.WEIGHT_POPULARITY) == (
        1.0,
        0.7,
        0.3,
    )
    for rate in report.rates.values():
        assert rate is not None and rate.low <= rate.rate <= rate.high
        assert rate.hits == round(rate.rate * rate.trials)


def test_the_history_beats_popularity_on_a_population_that_has_tastes():
    report = run(CategoryEmbedding(), users=120, resamples=100)
    popularity, lexical = report.rates[evaluate.POPULARITY], report.rates[evaluate.LEXICAL]
    assert popularity is not None and lexical is not None
    assert lexical.rate > popularity.rate + 0.1
    difference = report.differences[f"{evaluate.LEXICAL} minus {evaluate.POPULARITY}"]
    assert difference is not None and difference[1] > 0, "the interval excludes 0"


def test_the_report_is_reproducible_byte_for_byte():
    first = evaluate.format_report(run(CategoryEmbedding()))
    assert first == evaluate.format_report(run(CategoryEmbedding()))
    assert first != evaluate.format_report(run(CategoryEmbedding(), seed=8))


def test_the_personas_hold_out_their_latest_purchase_and_the_cold_start_is_left_out(catalog):
    report = run(CategoryEmbedding(), users=10)
    held = {t.persona: t.held_out for t in report.personas}
    assert held == {
        "demo-jazz": "jazz-bossa-trio",
        "demo-escena": "comedia-impro",
        "demo-futbol": "futbol-femenino-semifinal",
    }
    assert "demo-recien-llegado" not in held
    for trial in report.personas:
        assert set(trial.positions) == set(evaluate.STRATEGIES)
        assert all(p is None or 1 <= p <= evaluate.LIMIT for p in trial.positions.values())


# --- Formatting ---------------------------------------------------------------------------------


def test_the_report_starts_with_the_synthetic_data_caveat_and_formats_the_rows():
    rate = evaluate.Rate(hits=73, trials=200, rate=0.365, low=0.3, high=0.43)
    report = evaluate.Report(
        users=200,
        seed=1,
        resamples=2000,
        preference_share=0.5,
        model="m",
        base_url="http://x/v1",
        tastes={"jazz": 200},
        with_preferences=100,
        mean_history=4.5,
        rates={evaluate.POPULARITY: rate, evaluate.LEXICAL: None, evaluate.HYBRID: None},
        differences={},
    )
    text = evaluate.format_report(report)
    lines = text.splitlines()
    assert lines[0] == "# Offline hit-rate@5 evaluation"
    assert lines[2] == f"> {evaluate.CAVEAT}"
    assert "NOT recommendation quality on real users" in lines[2]
    assert "| popularity | 73/200 | 36.5% | [30.0%, 43.0%] |" in lines
    assert f"| {evaluate.LEXICAL} | skipped | | |" in lines
    assert text.endswith("\n")


def test_a_group_without_values_is_formatted_as_not_available():
    assert evaluate._summary_cells(None) == "0 | n/a | n/a | n/a"
    assert (
        evaluate._summary_cells(evaluate.Summary(3, 0.1, 0.25, 0.5)) == "3 | 0.100 | 0.250 | 0.500"
    )


def test_the_arguments_default_to_the_settings_and_reject_nonsense():
    args = evaluate.parse_args([])
    assert args.users == evaluate.DEFAULT_USERS and args.seed == evaluate.DEFAULT_SEED
    assert args.embedding_model == Settings().embedding_model
    for bad in (["--users", "0"], ["--preference-share", "1.5"], ["--resamples", "0"]):
        with pytest.raises(SystemExit):
            evaluate.parse_args(bad)
