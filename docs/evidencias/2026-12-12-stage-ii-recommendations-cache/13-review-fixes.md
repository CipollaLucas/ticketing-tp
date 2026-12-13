# 13. Review fixes (backend, gateway, spec and docs)

Dated 2026-12-13, branch `feat/stage-ii-recommendations-cache`. These are the fixes for the findings of the two AI-agent reviews of PR #117 ([the record](../2026-12-13-stage-ii-agent-review/README.md)) and of the task reviews of 10.1 and of the hardening unit. The frontend findings are in [12-qa-frontend-fixes.md](12-qa-frontend-fixes.md). All numbers below are real outputs of the runs described; where something was not run it says so.

## What was fixed

| Finding | Fix | Commit | Test that fails without it |
| --- | --- | --- | --- |
| critic `S2-GW-CACHE-HIT-STALE-REQUEST-ID` | The two cached Events locations hide the stored `X-Request-ID` and add the current `$request_id` | `8002dd8` | 5 new tests in `scripts/test_h5_gateway_contract_check.py` (RED: `failures=16`) and the isolated nginx probe |
| QA F-QA-01 | A middleware in Identity sets `Cache-Control: no-store` on every `/api/v1` response, errors included | `13a84fe` | `services/identity/tests/test_no_store.py`, 4 tests (RED: 3 failed, 1 passed) |
| QA F-QA-04 | `reindex` builds its provider with `EMBEDDING_REINDEX_TIMEOUT_SECONDS` (default 60) | `1ed1451` | 4 new tests in `tests/test_reindex.py` |
| critic `S2-REC-OWNED-EVENT-BEYOND-50-PURCHASES` | The spec was qualified (the code is not changed) | `7d611ad`, `692c5d2` | `test_the_50_most_recent_purchases_are_excluded_and_the_oldest_beyond_them_is_not` |
| critic `S2-REC-FINGERPRINT-MODEL-UNTESTED` | New test: another model id is a list-cache MISS | `d9c02cf` | The test itself, checked by mutation (below) |
| U28 review I1, I2, M1, M2 | A deadline reserve for the catalog call; production-shaped tests; no wall-clock lower bounds; tidy | `21faf8e` | 2 tests fail without the reserve (below) |
| U27 review I1, M1 to M7 | design D13, softer wording, descriptive similarity table, parity and popularity notes, "done later" links, the `Settings()` default in a test | `d9c02cf` (M7), `7d611ad` (the rest) | M7: the test now passes with `EMBEDDING_MODEL=other` set |
| QA F-QA-02, F-QA-03 | Frontend (FW-B) | see [12-qa-frontend-fixes.md](12-qa-frontend-fixes.md) | there |

## 1. Gateway: the current `X-Request-ID` on a cache HIT

**Problem (critic).** A HIT replays the headers stored with the entry, among them the `X-Request-ID` that the upstream echoed for the request that filled it. The response of a later request therefore carried an id the Gateway had never logged for it.

**Change.** In both cached locations of `gateway/three-service-preview.conf`, after the `X-Cache-Status` header:

```nginx
proxy_hide_header X-Request-ID;
add_header X-Request-ID $request_id always;
```

The server-level `proxy_set_header X-Request-ID $request_id;` is unchanged, so every upstream still receives the id the Gateway generated and logs; correlation (task 7.6) is not affected. The non-cached locations keep the upstream's echo, which is the same id. The contract check `scripts/h5_gateway_contract_check.py` now requires both directives in each of the two public locations (they are in `REQUIRED_CACHE_DIRECTIVES`); the test file mutates the real configuration (the first directive removed, the second removed, the second without `always`) and also asserts that both locations carry them and that the upstream still receives the Gateway id.

**RED, then GREEN (real).** With the new tests and the old configuration: `Ran 30 tests ... FAILED (failures=16)`. After the change: `Ran 30 tests ... OK` and `PASS: H5 preview routing declaration and fail-closed defaults`.

**Probe in an isolated container (not the Compose stack).** [13-artifacts/gateway_request_id_probe.sh](13-artifacts/gateway_request_id_probe.sh) runs the REAL `gateway/three-service-preview.conf` in `nginx:1.27-alpine` in front of stub upstreams that echo the `X-Request-ID` they receive ([13-artifacts/gateway-stub-upstreams.conf](13-artifacts/gateway-stub-upstreams.conf)); it is adapted from the critic's probe (`critic-artifacts/gateway_probe.sh`) and uses its own network and containers (`fwa-probe-*`, port 58181), removed by name at exit. Real output, [13-artifacts/gateway-request-id-probe.log](13-artifacts/gateway-request-id-probe.log):

```text
X-Cache-Status: MISS X-Request-ID: 261af29ca598d2b165049ac7a4b9f198
X-Cache-Status: HIT X-Request-ID: f370d031e2442cd3adf8a1973764833a
X-Cache-Status: HIT X-Request-ID: 71bb03c83ecc661887b6f57d320ad11e
-- gateway access log request ids: 261af29c... f370d031... 71bb03c8...
RESULT: response ids == logged ids (3/3, including the HITs)
RESULT: the three ids are distinct
stub port=8002 uri=/api/v1/events rid=261af29ca598d2b165049ac7a4b9f198 auth=- inm=-
Authorization => X-Cache-Status: BYPASS, X-Request-ID: 492f706c...
```

The critic's probe of the old configuration returned the same id (`ec1c7bea...`) on the MISS and both HITs while the Gateway logged three different ones. After the fix the response id equals the logged id on every request, and the one request that reached the upstream (the MISS) carried that same id. `docker ps -a` and `docker network ls` listed no `fwa-` container or network afterwards.

## 2. Identity: `Cache-Control: no-store` on every response

**Problem (QA F-QA-01).** Only `POST /auth/login` set the header. `/auth/me` (id, username, display name and role), register, logout, the profile and admin role routes and every 401 had none, although the `caching-policy` spec ("authentication responses SHALL carry `Cache-Control: no-store`") and ADR-0015 claim it. The Gateway does not cache these paths, so the harm was the browser's private cache.

**Change.** One `@app.middleware("http")` in `services/identity/identity/main.py` sets the header on every response whose path starts with `/api/v1/` (all Identity routes, introspection included); `/health` and unknown paths are untouched. Because it wraps the whole request, the 401, 403, 409 and 422 error responses and the 204 of logout carry it too. This is the smallest mechanism that cannot miss a future route.

**Tests** (`tests/test_no_store.py`, 4): every success (register 201, login, `/auth/me`, profile PATCH, introspection, logout 204); the errors (duplicate register 409, wrong password 401, no token 401, bad token 401, invalid body 422, introspection with a wrong service token 403); the admin role route (403, 401 and 200); and a path outside `/api/v1` is not given the header. RED before the change: `3 failed, 1 passed`. The Gateway does not cache `/api/v1/auth/`, `/users/` or `/admin/users/`: the contract check permits `proxy_cache*` only in the two public Events locations.

## 3. `reindex` timeout

**Problem (QA F-QA-04).** `reindex` used the 3 s per-request embedding timeout. With the CPU loaded a batch of up to 64 documents takes longer, so every batch timed out and nothing was stored.

**Change.** New setting `EMBEDDING_REINDEX_TIMEOUT_SECONDS` (default `60.0`, `embedding_reindex_timeout_seconds`) used only by `python -m recommendations_service.reindex` through `reindex_port(settings)`, built like the warm-up port. A user request keeps `EMBEDDING_TIMEOUT_SECONDS` (3 s) and the warm-up keeps its own. The setting is documented in [11-hardening.md](11-hardening.md) (settings table) and in the demo guide ([ETAPA-II-DEMO-GUIA.md](../../ETAPA-II-DEMO-GUIA.md), section 10 and the troubleshooting table, in Spanish).

**Tests** (`tests/test_reindex.py`, 4 new, fake provider): the port has 60 s while the settings still say 3 s for requests; the timeout is configurable through the environment (120 s); `main` hands the provider the reindex timeout (45 s set, seen 45.0); a fake provider that needs 10 s fails every batch with the 3 s limit (`failed: 3`, exit non-zero) and completes under the reindex timeout (`embedded: 3`, exit 0).

## 4. The 50-purchase limit, qualified in the spec

**Controller ruling: qualify the spec, do not change the code.** The `event-recommendations` requirement "Bought and unavailable events are not recommended" now speaks of the customer's 50 most recent purchased events (`PURCHASES_LIMIT`), and a new scenario, "More than 50 purchased events", says that for a customer with tickets for 51 distinct upcoming events none of the 50 most recent is recommended and the oldest is outside the guarantee. Design D4 states the limit (it was already there as a known limit), `## Descoped / deferred` in tasks.md lists it, and ADR-0016, the evidence README and `docs/ENTREGA-ETAPA-II.md` point to the qualified spec. The code is untouched; a test now documents it: a fake Ticketing that honours the limit newest first, 51 owned events, the 50 newest never appear and the oldest does. `openspec validate stage-ii-recommendations-cache --strict` printed `Change 'stage-ii-recommendations-cache' is valid`.

## 5. The embedding model in the list fingerprint

`test_another_embedding_model_is_a_miss` (`tests/test_recommend_use_case.py`): a list cached under one model id is a MISS under another and a HIT again under the other model. **Mutation check (real):** with `self._model` removed from `_fingerprint`, `1 failed` (`test_another_embedding_model_is_a_miss`, at the assertion that the switched model is a MISS); restored, `1 passed`; `git diff` of `recommend.py` is empty.

## 6. Deadline reserve and deadline tests (U28 review)

Described in [11-hardening.md](11-hardening.md), "Review fixes". In short: `deadline.cap(timeout, reserve=0.0)` and `_remote.get(..., reserve=0.0)`; only `HttpPurchaseSignals.customer_purchases` passes `CATALOG_RESERVE_SECONDS = 1.0`; `recommend.py` is not changed. The deadline test file went from 15 to 22 tests: 4 for `cap(..., reserve)`, a stub-server test of the starvation case with scaled numbers (deadline 2 s, Identity 1 s, a hung Ticketing, no cached catalog: 200 degraded), and two on a simulated clock with the production numbers (deadline 4 s, adapter timeouts 2 s): a lone hung Ticketing is cut at its own 2 s, and Identity at 1.9 s with a hung Ticketing gives 200 degraded with Ticketing capped at 1.1 s. **Mutation check (real):** passing `reserve=0.0` from `customer_purchases` makes `test_a_hung_ticketing_never_leaves_the_catalog_without_time` and `test_production_numbers_slow_identity_and_hung_ticketing_still_leave_the_catalog_time` fail (`2 failed, 20 passed`); restored, `22 passed`. Three consecutive runs of the file: `22 passed` each, about 5.7 s each (the stub-server tests no longer have wall-clock lower bounds).

## 7. 10.1 evaluation (U27 review)

Wording and notes only, plus one test. design D13 describes what `evaluate.py` really does (simulated population, bootstrap intervals, weight sensitivity, similarity summary, personas as 3 trials). [10.1-evaluation.md](10.1-evaluation.md) says "no difference detected; differences larger than about 5 points are unlikely" instead of "statistically indistinguishable", that the sensitivity differences were not tested for significance, that the similarity table is descriptive and not a threshold estimate, that popularity uses global sales with no temporal split, and that the service computes the dense score in pgvector (`1 - cosine distance`) while `evaluate.py` uses the domain `dense_score` helper: the same arithmetic, parity not tested. tasks.md and the Spanish delivery document follow. [7.4-smoke.md](7.4-smoke.md) and [spike-embeddings.md](spike-embeddings.md) say "done later" with a link. `test_the_arguments_default_to_the_settings_and_reject_nonsense` compares with `Settings().embedding_model` (the file passes with and without `EMBEDDING_MODEL=other` in the environment).

## Verification (real, at the end of the work)

Python 3.12 virtualenv in a scratch directory; throwaway containers `fwa-pg` (`pgvector/pgvector:pg16`, 127.0.0.1:55434) and `fwa-redis` (`redis:7-alpine`, 127.0.0.1:56381), removed by name afterwards (no `fwa-` container is left). Environment as in the `recommendations` CI job (`DATABASE_URL`, `TEST_POSTGRES_URL`, `TEST_REDIS_URL`).

```text
services/recommendations
  ruff check . (--ignore EXE002, see below)                 -> All checks passed!
  mypy recommendations_service tests demo h5_recommendations_smoke.py evaluate.py
                                                            -> Success: no issues found in 68 source files
  pytest -q -rs, PG and Redis set                           -> 780 passed, 1 warning   (nothing skipped)
  pytest -q, without them                                   -> 746 passed, 34 skipped, 1 warning
  baseline before this wave (11-hardening.md)               -> 767 passed / 733 passed, 34 skipped
services/identity
  pytest -q                                                 -> 34 passed (30 before; 4 new)
  ruff check . (--ignore EXE002); mypy identity             -> All checks passed!; Success: no issues found in 18 source files
scripts (python3 -m unittest discover -p 'test_*.py')       -> Ran 115 tests ... OK   (110 before; 5 new)
scripts gateway contract check                              -> Ran 30 tests OK; PASS: H5 preview routing declaration and fail-closed defaults
openspec validate stage-ii-recommendations-cache --strict   -> Change 'stage-ii-recommendations-cache' is valid
```

Docs checks, run after the last edit:

```text
relative-link check over the evidence README, 13-review-fixes.md, docs/ENTREGA-ETAPA-II.md, tasks.md and the review-folder README
                                                            -> 199 relative links, 199 resolved, 0 missing
secrets scan of the evidence folder (the command of the README, "Verification of this README")
                                                            -> 26 matches (25 before); the new one is the fake value in 13-artifacts/gateway_request_id_probe.sh:33; none is a secret
secrets scan of ../2026-12-13-stage-ii-agent-review/        -> 123 matches in 134 files, all read, none is a secret (see that README)
```

The 13 new Recommendations tests are the 4 reindex, 1 fingerprint, 1 limit-of-50, and 7 in the deadline file (767 + 13 = 780). `ruff` 0.17.7 in this virtualenv reports `EXE002` on every file because this checkout lives on a mount where all files have the executable bit; that is an artefact of the local filesystem, not of the code, and the check was run with `--ignore EXE002` (all other rules are the repository's own configuration).

## Not verified

- **When this file was written (before the scoped re-review)** nothing had been re-run through the live H5 stack: the Gateway change was verified by the contract check and by an isolated nginx 1.27 with stub upstreams (the same image the Compose Gateway uses), the Identity header by unit tests through the ASGI app, and the `reindex` timeout with a fake provider, not against a real loaded Ollama. The scoped re-review below then ran the live stack.
- Nothing ran on GitHub (the CI is green only for the earlier `4182dd3`).
- The guide's `dc exec -T -e EMBEDDING_REINDEX_TIMEOUT_SECONDS=180 ...` command was written, not run.
- The reviewers reviewed `4182dd3`. The later commits (10.1, the hardening, and these fixes) are covered by the task reviews and by the scoped re-review. Scoped re-review (an AI agent, 2026-12-13, on the range `4182dd3..a3dc7e5`) verified each fix by reverting the changed lines in a scratch copy, re-ran ruff, mypy and pytest (Recommendations 780 passed with PostgreSQL and Redis), Identity (34 passed), the scripts tests (115), vitest (73), `tsc`, `eslint` and `openspec validate --strict` (valid), and ran the live H5 stack with rebuilt images: Stage II smoke 48/48 without a model, the Stage I smoke, the fault script 26/26, and the correlation check including the five logs. It also saw Identity authentication responses carry `Cache-Control: no-store` through the Gateway, and three cache HITs return three distinct current `X-Request-ID` values, each present in the Gateway log. Its verdict was NEEDS FIXES for one documentation defect only (section 11 of `tasks.md` had been inserted inside the header bullet "Unfinished work"); that defect is fixed in the commit that records this paragraph, and a final confirmation of that one fix is the controller's quick check.
