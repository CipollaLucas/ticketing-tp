# Tasks 4.1-4.4 - Pure ranking domain

Date: 2026-12-12. Branch: `feat/stage-ii-recommendations-cache`. Results below are the real outputs of each command (host virtualenv, Python 3.12, run in `services/recommendations`). The domain uses only the standard library: no framework, ORM, HTTP client, clock or randomness. `now` is always an input; ties break by earlier start, then event id.

## Modules (all under `recommendations_service/domain/`)

| Task | Module | Content |
|---|---|---|
| 4.1 | `lexical.py` | `fold`, `tokenize` (accent folding, Spanish and English stopwords), `venue_token`, `organizer_token`, `event_tokens`, `TfidfModel` (sublinear tf, smoothed idf `ln((1+N)/(1+df))+1`), sparse `cosine` |
| 4.2 | `profile.py` | `Purchase`, `history_weight` = `(1 + ln tickets) * 0.5^(age_days/90)`, `purchase_weights` (latest 50), `weighted_centroid`, `dense_cosine`, `dense_score` (mean over the parts present), `lexical_profile` |
| 4.3 | `ranking.py`, `catalog.py` | `EventInfo`, `DenseSignal`, `eligible_candidates`, `competition_ranks`, `popularity_ranks`, `fuse` (RRF `k = 60`, weights 1.0 / 0.7 / 0.3), `mmr_select` (`lambda = 0.7`, top 30), `recommend` (strategy `hybrid` or `popularity`) |
| 4.4 | `reasons.py` | `Reason`, `build_reasons` in the D4 order: `same_venue`, `same_organizer`, `similar_to_purchase`, `matches_preferences`, `popular`, `starting_soon` only when nothing else applies |

Decisions worth knowing:
- Events with the same score share a rank (1, 1, 3, ...). Without this, "equal sales" would still rank one event first by tie-break and offset the dense ranking, because `w_lexical + w_popularity = w_dense`.
- A ranking enters the fusion only when it exists: dense when `DenseSignal` is given and scores a candidate, lexical when the profile is not empty (only events with cosine > 0 are ranked), popularity only for events with at least one ticket.
- `strategy` is `popularity` when neither dense nor lexical ranking exists (cold start or degraded without a usable profile), and then MMR is not applied, so the order is by tickets sold. Otherwise it is `hybrid`.
- MMR relevance is the fused score divided by the best fused score; similarity is the dense cosine when both vectors are known, else the lexical cosine.

## Task 0 - architecture guard (gap deferred from the U2 review)

`from urllib import request` and `from http import client` were not detected. Self-test cases were added first.

```
$ pytest -q tests/test_architecture.py        # RED
E           AssertionError: from urllib import request
E            +  where [] = forbidden_imports('from urllib import request')
FAILED tests/test_architecture.py::test_detector_flags_frameworks_orms_http_and_outer_layers
1 failed, 3 passed in 0.03s
$ pytest -q tests/test_architecture.py        # GREEN
4 passed in 0.02s
```
The detector now also tests `f"{module}.{alias.name}"` for every `from X import Y`. Negative cases `from urllib import parse` and `from http import HTTPStatus` stay allowed. Commit `37b992e`.

## RED (each test file, written before its module)

```
$ pytest -q tests/test_lexical.py
E   ModuleNotFoundError: No module named 'recommendations_service.domain.lexical'
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 error in 0.07s
$ pytest -q tests/test_profile.py
E   ModuleNotFoundError: No module named 'recommendations_service.domain.profile'
1 error in 0.08s
$ pytest -q tests/test_ranking.py
E   ModuleNotFoundError: No module named 'recommendations_service.domain.ranking'
1 error in 0.09s
$ pytest -q tests/test_reasons.py
E   ModuleNotFoundError: No module named 'recommendations_service.domain.reasons'
1 error in 0.09s
```

## GREEN

```
$ pytest -q tests/test_lexical.py     -> 12 passed in 0.01s
$ pytest -q tests/test_profile.py     -> 16 passed in 0.02s
$ pytest -q tests/test_ranking.py     -> 27 passed in 0.03s
$ pytest -q tests/test_reasons.py     -> 15 passed in 0.02s
$ pytest -q tests/test_architecture.py -> 4 passed in 0.02s
$ pytest -q
115 passed, 6 skipped, 1 warning in 0.47s
$ ruff check .
All checks passed!
$ mypy recommendations_service
Success: no issues found in 14 source files
```
The 6 skipped tests are the migration tests that need `TEST_POSTGRES_URL` (unchanged). The warning is the known Starlette/httpx deprecation.

## Spec scenarios covered (acceptance tests)

| Scenario | Test |
|---|---|
| History drives semantic similarity | `test_profile.py::test_history_drives_semantic_similarity`, `test_ranking.py::test_history_drives_semantic_similarity` |
| Exact names drive lexical similarity | `test_ranking.py::test_exact_names_drive_lexical_similarity_when_the_semantic_signal_is_down`, `test_lexical.py::test_same_venue_event_ranks_above_an_equal_event_elsewhere` |
| Preferences drive similarity without history | `test_ranking.py::test_preferences_drive_similarity_without_history` |
| New customer (and `popularity` strategy) | `test_ranking.py::test_new_customer_gets_events_by_tickets_sold_and_the_popularity_strategy` |
| Near-duplicate events | `test_ranking.py::test_near_duplicate_events_do_not_crowd_out_another_relevant_event` (dense) and `test_diversity_also_works_on_lexical_similarity_alone` |
| Event bought moments earlier | `test_ranking.py::test_event_bought_moments_earlier_is_not_recommended` |
| Event already started | `test_ranking.py::test_event_already_started_is_not_recommended_even_if_it_was_before` |
| Reason names the purchased event | `test_reasons.py::test_the_purchased_event_is_named_in_a_lexical_similarity_reason`, `test_the_nearest_purchase_by_dense_similarity_is_named` |
| Reason for a cold start | `test_reasons.py::test_cold_start_with_sales_gives_the_popular_reason_to_every_item` |
| Reason when nothing has sold | `test_reasons.py::test_with_no_sales_every_item_is_starting_soon_and_none_is_popular` |

## Mutation checks (the tests detect the defects they claim to cover)

Each mutant was applied to one source line, the test suite run with `-B -p no:cacheprovider` (no stale bytecode), then the line restored. Every mutant was killed:

`MMR_LAMBDA 0.7 -> 1.0`, `RRF_K 60 -> 61`, each of the three weights changed, `start_at > now -> >=`, tie-break by id only (no start date), no shared ranks for ties, `MMR_POOL 30 -> 3`, no exclusion of bought events, strategy always `hybrid`, dense/lexical choice for the nearest purchase (three variants), `popular` always true, `nearest > 0 -> >= 0`, three preference terms -> two, no `starting_soon` fallback, half-life 90 -> 30, `ln` -> `log2` in the history weight, history limit 50 -> 40, idf smoothing removed, tf made linear, stopwords not removed.

Two weight mutants first survived; tests `test_ranking_weights_are_dense_1_lexical_07_popularity_03` and `test_dense_outweighs_lexical_when_each_ranks_a_different_event_first` were added and now kill them. A stale `.pyc` (same-size source rewritten within one second) briefly produced a misleading failure during the mutation runs; the final results above use `-B`.

## Commits

```
37b992e test(recommendations): detect submodule imports in the architecture guard
a7c360c feat(recommendations): add lexical similarity with accent folding and sublinear TF-IDF
50643fe feat(recommendations): add profile weights and the dense score
fee38d4 feat(recommendations): add weighted RRF, MMR, exclusion and cold start
9a9d0a1 feat(recommendations): add recommendation reasons in the design order
```

## Fix round 1 (independent review)

Date: 2026-12-12. Tests first; the new tests failed against the previous code (`12 failed` across `test_lexical`, `test_profile`, `test_ranking` and `test_reasons`), then the fixes below made them pass.

| # | Finding | Fix | Covering tests |
|---|---|---|---|
| 1 (Important) | MMR relevance `fused / best_fused` compressed RRF scores (rank 30 still ~0.68), so the redundancy term decided. With a jazz buyer, a jazz club, a blues and jazz festival and a football match, the football match came before the festival. | `mmr_relevance`: min-max of the fused scores over the pooled items that have one (best 1.0, worst scored 0.0, all equal or a single item 1.0). Items with no fused score are never chosen before one with a signal: MMR runs over the scored items, then the unscored ones fill any remaining slots in fused order. | `test_festival_ranks_above_football_whatever_the_catalog_and_the_sales` (dense and lexical, with and without equal sales), `test_a_near_duplicate_at_rank_2_beats_a_distinct_item_at_rank_30`, `test_a_more_relevant_mildly_redundant_item_beats_a_distinct_far_item`, `test_a_single_candidate_is_returned`, `test_candidates_with_the_same_fused_score_are_all_fully_relevant`, `test_events_with_no_signal_never_outrank_events_with_one` |
| 2 | `order_by_score` sorted raw floats while ranks use 9 decimals. | Sort on `round(score, SCORE_DECIMALS)`. | `test_fused_scores_that_are_equal_in_exact_arithmetic_tie_on_start_then_id` (`0.7/61 + 0.3/61 != 1.0/61` by ~1e-18) |
| 3 | `similar_to_purchase` vanished when purchased events had no dense vectors. | If the dense nearest purchase cannot be computed, fall back to the lexical nearest purchase. | `test_without_dense_vectors_for_purchases_the_nearest_purchase_falls_back_to_lexical` |
| 4 | `limit <= 0` returned `n - 1` items in the popularity path. | `limit = max(limit, 0)`. | `test_a_limit_of_zero_or_less_returns_nothing` (0, -1, -5; popularity and hybrid) |
| 5 | A purchase with `tickets <= 0` weighed 1. | `history_weight` returns 0.0; `purchase_weights` skips such purchases before taking the latest 50. | `test_tickets_at_or_below_zero_weigh_nothing`, `test_purchases_without_tickets_are_skipped_before_the_latest_50_are_taken`, `test_a_purchase_without_tickets_is_not_part_of_the_profile` |
| 6 | A punctuation-only venue produced and matched `venue:`. | `venue_token` returns `None` when the slug is empty; `event_tokens` and `build_reasons` use it. | `test_a_venue_with_no_letters_or_digits_has_no_token`, `test_punctuation_only_venues_never_count_as_the_same_venue` |

Near-duplicate scenario: its fixtures were replaced, with the scenario unchanged. The old dense fixture put the fourth event at cosine 0.8 from the three clones, which only passed because relevance was flat. With a profile that mixes two interests (clones along the larger one, the fourth along the other, similarity to the clones about 0.1) and near-identical but not exact clone texts in the lexical variant, the fourth event is selected. With exact duplicate texts all three clones tie at relevance 1.0 and standard MMR at lambda 0.7 keeps the third clone, which is the intended trade-off.

Controller rulings recorded: weights 1.0 / 0.7 / 0.3 unchanged; shared ranks for equal scores (1, 1, 3) kept; `score` stays the fused RRF score.

```
$ pytest -q tests/test_lexical.py tests/test_profile.py tests/test_ranking.py tests/test_reasons.py tests/test_architecture.py
93 passed in 0.08s
$ pytest -q            # whole service, includes the concurrent U8 tests
252 passed, 24 skipped, 1 warning in 0.79s
$ ruff check .
All checks passed!
$ ruff format --check <my domain modules and tests>
12 files already formatted
$ mypy recommendations_service
Success: no issues found in 20 source files
```

Mutation checks after the fix (run with `-B`, no stale bytecode): relevance as `fused / best`, relevance with a zero-span check without rounding, no fill with unscored events, MMR over unscored events, unrounded sort, no `limit` clamp, no lexical fallback, tickets guard removed, latest-50 filter removed, and empty venue slug allowed were all killed.
