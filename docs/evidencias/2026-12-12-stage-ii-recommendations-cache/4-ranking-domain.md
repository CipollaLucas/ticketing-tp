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
