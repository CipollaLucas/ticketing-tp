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

Date: 2026-12-12. Tests first; the new tests failed against the previous code (`11 failed, 78 passed` against the base code 6ad926f, across `test_lexical`, `test_profile`, `test_ranking` and `test_reasons`; an earlier draft of this log said 12, which was wrong), then the fixes below made them pass.

| # | Finding | Fix | Covering tests |
|---|---|---|---|
| 1 (Important) | MMR relevance `fused / best_fused` compressed RRF scores (rank 30 still ~0.68), so the redundancy term decided. With a jazz buyer, a jazz club, a blues and jazz festival and a football match, the football match came before the festival. | `mmr_relevance`: min-max of the fused scores over the pooled items that have one (best 1.0, worst scored 0.0, all equal or a single item 1.0). Items with no fused score are never chosen before one with a signal: MMR runs over the scored items, then the unscored ones fill any remaining slots in fused order. | `test_festival_ranks_above_football_whatever_the_catalog_and_the_sales` (dense and lexical, with and without equal sales), `test_a_near_duplicate_at_rank_2_beats_a_distinct_item_at_rank_30`, `test_a_more_relevant_mildly_redundant_item_beats_a_distinct_far_item`, `test_a_single_candidate_is_returned`, `test_candidates_with_the_same_fused_score_are_all_fully_relevant`, `test_events_with_no_signal_never_outrank_events_with_one` |
| 2 | `order_by_score` sorted raw floats while ranks use 9 decimals. | Sort on `round(score, SCORE_DECIMALS)`. | `test_fused_scores_that_are_equal_in_exact_arithmetic_tie_on_start_then_id` (`0.7/61 + 0.3/61 != 1.0/61` by ~1e-18) |
| 3 | `similar_to_purchase` vanished when purchased events had no dense vectors. | If the dense nearest purchase cannot be computed, fall back to the lexical nearest purchase. | `test_without_dense_vectors_for_purchases_the_nearest_purchase_falls_back_to_lexical` |
| 4 | `limit <= 0` returned `n - 1` items in the popularity path. | `limit = max(limit, 0)`. | `test_a_limit_of_zero_or_less_returns_nothing` (0, -1, -5; popularity and hybrid) |
| 5 | A purchase with `tickets <= 0` weighed 1. | `history_weight` returns 0.0; `purchase_weights` skips such purchases before taking the latest 50. | `test_tickets_at_or_below_zero_weigh_nothing`, `test_purchases_without_tickets_are_skipped_before_the_latest_50_are_taken`, `test_a_purchase_without_tickets_is_not_part_of_the_profile` |
| 6 | A punctuation-only venue produced and matched `venue:`. | `venue_token` returns `None` when the slug is empty; `event_tokens` and `build_reasons` use it. | `test_a_venue_with_no_letters_or_digits_has_no_token`, `test_punctuation_only_venues_never_count_as_the_same_venue` |

Near-duplicate scenario (superseded by fix round 2: the claim below that the failure was an intended trade-off was wrong, and min-max over RRF ranks was replaced): its fixtures were replaced, with the scenario unchanged. The old dense fixture put the fourth event at cosine 0.8 from the three clones, which only passed because relevance was flat. With a profile that mixes two interests (clones along the larger one, the fourth along the other, similarity to the clones about 0.1) and near-identical but not exact clone texts in the lexical variant, the fourth event is selected. With exact duplicate texts all three clones tie at relevance 1.0 and standard MMR at lambda 0.7 keeps the third clone, which is the intended trade-off.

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

## Fix round 2 (re-review of round 1, design ruling)

Date: 2026-12-12. The re-review proved two things. First, min-max over RRF ranks only fixed the exact 3-event catalog: with one filler less related than football the result was `['club','football','festival','f00']`, and with 27 fillers festival landed at index 9, because a rank cannot tell "much more relevant" from "slightly more relevant". Second, my round-1 claim that the old near-duplicate fixtures fail by design was wrong: on the base code they passed because relevance was flat.

Design ruling (D4 updated, commits b580dda and c89c16a): MMR relevance keeps the magnitude of the signals. A first spike of the ruling (scratch copy, not committed) showed the three original near-duplicate fixtures cannot pass under it, with `lambda = 0.7`: for the old dense fixture the third clone scores 0.7 * 0.9982 - 0.3 * 0.9998 = 0.3988 against 0.7 * 0.8 - 0.3 * 0.8 = 0.3200 for the fourth event; for the old lexical fixtures 0.4000 against 0.2201 and 0.0401. The fourth event needs about 0.91 of a clone's relevance to displace the third clone. The controller accepted this (option 1) and changed the spec: scenario "Near-duplicate events" now says the fourth event matches the profile about as well as the three and is not a near-duplicate of them, and the new scenario "Weakly relevant event does not displace a strong one" documents the trade-off.

| Finding | Fix | Covering tests |
|---|---|---|
| Relevance from RRF ranks is nearly flat or too steep (important) | `mmr_relevance`: `sum of w_s * v_s / sum of w_s` over the signals present, `v_dense` and `v_lexical` clipped to [0, 1], `v_popularity` = tickets / best tickets in the pool, divided by the best relevance in the pool (1.0 for everyone when that best is 0; a single item gets 1.0). RRF decides who enters the pool of 30 and stays the reported `score`; the final order is MMR (lambda 0.7, redundancy = max similarity to the picked items). Events with no signal only fill leftover slots. | `test_history_drives_semantic_similarity_with_any_number_of_less_related_events` (dense and lexical, with no sales and equal sales, 0, 1, 5 and 27 fillers less related than football), `test_mmr_relevance_*` (formula, clipping, popularity, best 0, single item, empty pool), `test_a_dense_pool_with_no_positive_cosine_still_returns_the_diverse_items`, `test_a_zero_relevance_single_item_is_returned`, `test_equal_dense_scores_keep_the_start_order`, `test_a_single_dense_candidate_is_returned`, `test_events_with_no_signal_never_outrank_events_with_one` |
| Near-duplicate scenario (restated) | Fixtures where the fourth event is about as relevant as the clones and not a near-duplicate of them | `test_near_duplicate_dense_clones_leave_room_for_an_equally_relevant_distinct_event` (identical vectors, same show on three dates, mixed-interest profile), `test_near_identical_dense_clones_leave_room_for_a_relevant_event_at_any_distance` (similarity 0.0, 0.2, 0.4 and 0.6 angle), `test_near_identical_text_clones_leave_room_for_an_equally_relevant_distinct_event` (lexical: an orchestra and a ballet bought) |
| New scenario "Weakly relevant event does not displace a strong one" | No code: documents the lambda 0.7 trade-off | `test_near_identical_dense_clones_keep_out_a_weakly_relevant_event`, `test_exact_duplicate_text_clones_keep_out_a_weakly_relevant_event` (same venue and owner, and a distinct venue and owner) |
| Float noise decided ties (minor) | Fused scores are rounded to 9 decimals once; `mmr_relevance` and the MMR value are rounded too; `mmr_select` takes a `tie_break` key (earlier start, then id) that `recommend` passes. | `test_float_noise_never_decides_between_events_tied_in_the_hybrid_path` (both start orders; x has lexical plus popularity rank 1, y has dense rank 1 with a dense score built to give the same relevance), `test_fused_scores_that_are_equal_in_exact_arithmetic_tie_on_start_then_id` |
| Test names that claimed more than they covered | `test_dense_outweighs_lexical_when_each_ranks_a_different_event_first` became `test_fused_score_favours_dense_rank_1_over_lexical_rank_1` and asserts the reported scores, not the final order (which is now MMR); `test_candidates_with_the_same_fused_score_are_all_fully_relevant` became `test_equal_dense_scores_keep_the_start_order`; `test_a_single_candidate_is_returned` became `test_a_single_dense_candidate_is_returned`; `test_festival_ranks_above_football_whatever_the_catalog_and_the_sales` and `test_diversity_also_works_on_lexical_similarity_alone` were replaced by the tests above. | - |

RED, with the new tests run against the round-1 code (real output):

```
$ pytest -q tests/test_ranking.py tests/test_reasons.py tests/test_profile.py tests/test_lexical.py tests/test_architecture.py
FAILED test_near_duplicate_dense_clones_leave_room_for_an_equally_relevant_distinct_event
FAILED test_near_identical_dense_clones_leave_room_for_a_relevant_event_at_any_distance[0.2]
FAILED test_history_drives_semantic_similarity_with_any_number_of_less_related_events[dense-none-1]
FAILED ...[dense-none-5]  ...[dense-none-27]  ...[dense-equal-1]  ...[dense-equal-5]  ...[dense-equal-27]
FAILED test_float_noise_never_decides_between_events_tied_in_the_hybrid_path[2-5]
9 failed, 107 passed in 0.25s   <- CORRECTED in fix round 3: the real count is 12 failed, 107 passed (see below)
```
(The lexical jazz variants, the weakly-relevant tests and the `[5-2]` float-noise case passed before the change; they lock the behaviour in. The `[2-5]` case fails on the old code because there the noise favours the later-starting event.)

GREEN:

```
$ pytest -q tests/test_architecture.py   -> 4 passed
$ pytest -q tests/test_lexical.py        -> 13 passed
$ pytest -q tests/test_profile.py        -> 18 passed
$ pytest -q tests/test_ranking.py        -> 68 passed
$ pytest -q tests/test_reasons.py        -> 16 passed
$ pytest -q                              -> 278 passed, 24 skipped, 1 warning   (whole service, includes the other units' tests)
$ ruff check .                           -> All checks passed!
$ mypy recommendations_service           -> Success: no issues found in 20 source files
```

Mutation checks of fix round 2 (run with `-B`): the claim made here that the rounding and `tie_break` mutants were all killed was WRONG: six of them survived the committed tests. See fix round 3 for the real results.

Known behaviour, by design: the reported `score` is the fused RRF score and is not monotonic with the final order. With lambda 0.7 a fourth event needs about 0.9 of a clone's relevance to displace a third near-duplicate.

## Fix round 3 (test and evidence integrity)

Date: 2026-12-12. No production change. The re-reviewer confirmed `ranking.py` is correct per D4 and found that the evidence of round 2 overstated the tests.

Corrections to this log:
- The real RED count of the committed round-2 tests against the round-1 code (69f531a) is **12 failed, 107 passed** (not 9 failed; the 3 extra are the `test_mmr_relevance_*` unit tests). Reproduced by running the five test files of commit 7093e31 against the `domain/` of 69f531a:
  ```
  12 failed, 107 passed in 0.30s
  ```
- The round-2 claim that the rounding and `tie_break` mutants were killed was not true. Six mutants survived the round-2 tests (119 passed each): M1 MMR value not rounded, M2 raw relevance not rounded, M3 normalised relevance not rounded, M4 `fused` not rounded, M5 `tie_break` not passed at the call site, M5b `tie_break` logic removed from `mmr_select`. The round-2 test `test_float_noise_never_decides_between_events_tied_in_the_hybrid_path` gave x and y bitwise-identical relevance and `order_by_score` already ordered them by start, so it never exercised float noise; it was deleted.
- The round-2 lexical near-duplicate test was vacuous: the ballet was the best match (relevance 1.0 against 0.64, 0.58, 0.52), so it passed even with lambda = 1, and the mutant "lexical `similarity()` returns 0.0" survived the ranking and reasons tests. The dense "weakly relevant" fixture was not clearly weak (relevance 0.8).

New tests (all in `tests/test_ranking.py`):

| Test | What it pins |
|---|---|
| `test_mmr_relevance_values_are_rounded_to_9_decimals` | relevance `0.3 / 0.7` is returned as `round(0.3 / 0.7, 9)` |
| `test_mmr_relevance_ties_inputs_that_differ_by_less_than_the_9th_decimal` | `0.1 + 0.2` against `0.3`, and `0.3000000004` against `0.2999999996`, give equal relevance |
| `test_the_reported_score_is_the_fused_score_rounded_to_9_decimals` | the reported `score` is `round(RRF, 9)` |
| `test_mmr_ties_are_decided_by_the_tie_break_key_not_by_float_noise` (4 cases) | relevance/similarity pairs whose MMR values are equal in exact arithmetic but differ in floating point (`0.7 * 0.1 - 0.3 * 0.0` against `0.7 * 0.4 - 0.3 * 0.7`), both input orders and both preferred events |
| `test_dense_scores_equal_up_to_float_noise_tie_on_start` (probe p4) | `0.1 + 0.2` against `0.3`, the later-starting event holding the larger float, through `recommend` |
| `test_equal_mmr_values_with_a_different_fused_order_are_decided_by_the_start` (probe p5) | equal relevance (`0.5 / 1.3`) with a fused order that differs from the start order, both start orders |
| `test_near_identical_text_clones_leave_room_for_an_equally_relevant_distinct_event` (new fixture) | lexical: the fourth event (ballet) has 0.87 of the best clone's relevance, the other clones 0.88, and is not a near-duplicate; expects `['clone0', 'other', 'clone1']` |
| `test_near_identical_dense_clones_keep_out_a_weakly_relevant_event` (fixture strengthened) | the fourth event has relevance 0.4 of a clone's (was 0.8) |

Mutation results against the new tests (command: for each mutant, edit one line of `domain/ranking.py`, run `python -B -m pytest -q -p no:cacheprovider tests/test_ranking.py tests/test_reasons.py tests/test_profile.py tests/test_lexical.py tests/test_architecture.py`, restore the file; the runner is outside the repo). Real output:

```
KILLED   M1 MMR value not rounded            | 2 failed, 126 passed | test_mmr_ties_are_decided_by_the_tie_break_key_not_by_float_noise[b-...]
KILLED   M2 raw relevance not rounded        | 1 failed, 127 passed | test_mmr_relevance_ties_inputs_that_differ_by_less_than_the_9th_decimal
KILLED   M3 normalised relevance not rounded | 1 failed, 127 passed | test_mmr_relevance_values_are_rounded_to_9_decimals
KILLED   M4 fused not rounded                | 1 failed, 127 passed | test_the_reported_score_is_the_fused_score_rounded_to_9_decimals
KILLED   M5 tie_break not passed             | 1 failed, 127 passed | test_equal_mmr_values_with_a_different_fused_order_are_decided_by_the_start[2-5]
KILLED   M5b tie_break logic removed         | 3 failed, 125 passed | ...different_fused_order...[2-5], test_mmr_ties_are_decided_by_the_tie_break_key_not_by_float_noise[a-...]
KILLED   M6 lambda = 1 (MMR_LAMBDA)          | 9 failed, 119 passed | includes test_near_identical_text_clones_leave_room_for_an_equally_relevant_distinct_event
KILLED   M7 lexical similarity() returns 0.0 | 1 failed, 127 passed | test_near_identical_text_clones_leave_room_for_an_equally_relevant_distinct_event
```
M6 and M7 were also run against the two near-duplicate tests alone: `1 failed, 1 passed` each, the failing one being the lexical test.

Honest note on M2 and M3: in the full pipeline the three roundings overlap (the MMR value rounding hides most noise), so M2 and M3 are only observable through `mmr_relevance` itself; the tests that kill them call it directly, which is the contract (relevance is rounded to 9 decimals, once, before any comparison).

Final run:

```
$ pytest -q tests/test_architecture.py -> 4 passed
$ pytest -q tests/test_lexical.py      -> 13 passed
$ pytest -q tests/test_profile.py      -> 18 passed
$ pytest -q tests/test_ranking.py      -> 77 passed
$ pytest -q tests/test_reasons.py      -> 16 passed
$ pytest -q                            -> 294 passed, 24 skipped, 1 warning   (whole service, includes other units)
$ ruff check .                         -> All checks passed!
$ mypy recommendations_service         -> Success: no issues found in 20 source files
```
