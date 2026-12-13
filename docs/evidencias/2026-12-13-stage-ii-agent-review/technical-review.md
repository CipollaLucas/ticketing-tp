# Stage II technical review (orq-lite critic role)

- **Reviewer:** an AI agent (Claude Opus 5.5) in the orq-lite `critic` role (`examples/governed-pack/pack-v6/prompts/critic.md`). The team requested it on 2026-12-13 as task 9.3 of `stage-ii-recommendations-cache`. It is not a human team member.
- **Date:** 2026-12-13
- **Reviewed revision:** PR #117 head `4182dd3c9ca1e373adca81cf579d5ea0978b70a6`, git tree `860d407f529f0562e85a2e4f9a4a794cc1201542`. I made the review snapshot with `git archive`. It matched all 760 tracked blobs of the commit (0 mismatches), and it matched again after the test runs.
- **Scope:** the Stage II commits `9189037..4182dd3`, compared with `origin/fix/h5-review-conditions`. The #110 and #115 content is out of scope, except where Stage II depends on it. The specs are the authority: the change's proposal, its 7 delta specs, design D1-D14 and tasks, ADR-0015 and ADR-0016.
- **Independence:** I treated the evidence folder, `ENTREGA-ETAPA-II.md`, the tick marks and the PR text as claims. I re-ran what I could, and I name what I did not run. I did not read `.superpowers/`, and I did not read the QA reviewer's work.
- **Result file:** `critic.json` (`review-result@2`). `orq-lite flow check-result schema:review-result@2` prints `valid`.

## Merge and CI facts verified

| Claim | What I checked | Result |
| --- | --- | --- |
| PR #117 is open against `main` with head `4182dd3` | `gh pr view 117` | Confirmed: OPEN, MERGEABLE, not a draft. |
| CI is green on the head | `gh run list --commit 4182dd3`, `gh run view 49130394805` | [Run 49130394805](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49130394805) (`pull_request`) `success`, with 13 of 13 jobs `success`, including the new `recommendations` job. |
| Test counts | Job logs (`gh api …/jobs/<id>/logs`) compared with my local runs | Recommendations had 697 passed in CI and locally. Ticketing had 164 in both, and Events had 191 in both. No test was skipped locally, with PostgreSQL and Redis configured. |
| OpenSpec validation covers the change | `openspec` job log | `✓ change/stage-ii-recommendations-cache`, `Totals: 26 passed`. |
| Stage II smoke and fault injection in CI | `h5-gateway-stage-i` job log | `PASS: all 48 Stage II recommendation and cache checks` and `PASS: all 26 Stage II fault-injection checks`. The correlation check passed for the recommendation request on all five hops. The Stage II browser UAT also printed its PASS lines. This resolves the 8.4 caveat "not yet run on GitHub". |

## Scope-disposition register

The register covers what `tasks.md` § "Descoped / deferred" defers and the known limits that the design and ADRs record.

| # | Item and proposed disposition | Decision | Reason and evidence |
| --- | --- | --- | --- |
| 1 | 2.1, 7.2, 7.4: done with real Ollama, with caveats (synthetic data, a GPU cold start above 3 s, `embeddinggemma-2` not runnable, image pin `0.32.5`) | **CONFIRM, not re-verified** | I ran no model (see Limitations). The caveats are stated honestly. The code degrades a slow cold start to `unavailable` instead of failing. |
| 2 | Known limit: the `similar_to_purchase` and `matches_preferences` labels overstate the relation | **CONFIRM** | `domain/reasons.py:53` adds `similar_to_purchase` whenever the nearest similarity is above 0, and dense cosines are almost always above 0. The spec only asks that a reason name the purchased event, which holds. This is a quality limit, not a contract break. |
| 3 | 7.7: record the green CI run | **CONFIRM, can be closed** | Run 49130394805 is green on the head with 13 of 13 jobs (table above). |
| 4 | 9.2 and 9.3: deferred until the PR exists | **9.2 can be closed; 9.3 is in progress** | PR #117 exists and is green. This review is half of 9.3. |
| 5 | 10.1 and 10.2: "could" tier, not started | **CONFIRM** | No delta spec requires them. D13 marks the evaluation optional, and D14 keeps the chat panel outside the spec set. During this review, 10.1 was implemented in local commits `b6ca0ad` and `4a35dea`, which are not pushed and which I did not review (see Limitations). |
| 6 | Design D4, ADR-0016 and ENTREGA: only the newest 50 purchased events are excluded | **CONFIRM ONLY WITH A SPEC CONDITION** | The `event-recommendations` spec says "SHALL NOT recommend an event for which the customer holds tickets" with no limit, and `tasks.md` § Descoped does not list this limit. See F-002. |
| 7 | ADR-0016 Rollback: a list HIT can report `semantic: ok` for up to 120 s after switching to `disabled` | **CONFIRM** | It is documented in ADR-0016:108 and in the `application/cache.py` docstring. The cached list really was computed with the semantic signal, and the window is bounded by the TTL. |
| 8 | Design non-goals: no Gateway purge, no Redis HA, no backup of the Recommendations DB | **CONFIRM** | Each is consistent with the cache policy table. The Gateway staleness is bounded by `s-maxage=30`. Redis is optional at runtime (BYPASS was verified in CI). The Recommendations DB holds only preferences and derived vectors. |

## Technical assessment by area

### Ranking: correct

- **Weighted RRF** (`domain/ranking.py:101-107`) uses `RRF_K=60` and the weights 1.0, 0.7 and 0.3, and fuses only the rankings that exist.
- **Competition ranks** (`:82-93`) give scores that are equal to 9 decimals the same best rank (1, 1, 3). Popularity ranks only events with at least one sale, and lexical ranks only positive cosines.
- **Ordering and ties:** the fused score is rounded once (`:237`). `order_by_score` breaks ties by earlier start, then by id. `mmr_select` rounds its objective and breaks ties with the same key.
- **MMR relevance** (`:114-150`) follows D4. It uses the magnitude of the signals with the weights renormalized over the signals present, and it divides by the best relevance in the pool. MMR runs over the top 30 events by fused score that have a signal. Events with no signal fill the remaining slots, in start order.
- **Cold start:** with no purchases and no preferences, `_dense_signal` returns no dense signal, so the strategy is `popularity`. The order is tickets sold, then earliest start. Without sales, the order is earliest start, and every item gets the `starting_soon` reason only.
- **Mutation checks:** every ranking mutant I tried was killed by a named test. I tried ordinal ranks, λ=1, flat relevance, ties by id, RRF k changed, no rounding, purchased events not excluded, started events not filtered, `popular` always true and no recency decay.

### Distributed cache and invalidation: correct

- **Fingerprint** (`application/recommend.py:260-279`): it covers the algorithm version, model, `limit`, purchases (event, tickets, last purchase), the preferences' `updated_at`, the catalog sha and the popularity sha.
  - Purchases are read fresh on every request, so a purchase made moments earlier always misses the cache.
  - Under concurrent preference saves, a list stored from older inputs can never match the newer fingerprint, so the DEL on save is not needed for correctness.
- **Cache hits** additionally require that no item has started (`:302`).
- **Degraded lists are never stored** (`:245`).
  - With the default `disabled` provider, every list is degraded, so CI never observes a list HIT (the smoke says so).
  - The HIT path is covered by the use-case tests and by `test_cache_composition.py` against a real Redis.
- **RequestCache** switches to bypass at the first `CacheUnavailable` and never logs the key.
  - The Redis adapter maps every client error to `CacheUnavailable` without chaining.
  - With redis-py 7.4.1 there is no client-level retry. A refused connection fails in 2 ms, a blackholed one in 201 ms and an unresolvable host in about 50 ms, so the 200 ms budget holds.
- **Unpublished events disappear within 60 s:** the catalog copy has a 60 s TTL and is part of the fingerprint. Recommendations calls Events directly (`EVENTS_SERVICE_URL=http://h3-events:8002`), not through the Gateway cache, so the 60 s bound holds.
- **Gap (F-003):** I removed the model id from the fingerprint, and no test failed.

### HTTP caching: correct, one Gateway defect

- **Events:** the catalog answers `public, max-age=10, s-maxage=30` and detail answers `public, max-age=15, s-maxage=30`, with a strong ETag over a deterministic body. `If-None-Match` uses weak comparison and supports lists and a lone `*`. A 404 is `no-store`. Five mutants were all killed.
- **Recommendations:**
  - Responses are `private, no-cache` with `Vary: Authorization` and an ETag that excludes `generated_at`, so a HIT and a MISS of the same list share an ETag (tested).
  - Preferences and every error are `no-store`.
  - A request without a bearer gets 401 before any 304.
- **Gateway:**
  - The cache is scoped to the two public Events locations and bypassed for requests that carry `Authorization`. `/api/v1/me/*` never showed `X-Cache-Status: HIT` in my probe (stub upstreams) or in the CI smoke (23 responses).
  - The static contract check enforces the directive set.
  - **Defect (F-001):** cache HITs return the `X-Request-ID` of the request that filled the cache.

### Security of the signal routes and the services: correct

- **Ticketing** (`recommendation_signals_http.py:69-81`):
  - When the flag is off, every call answers 404 before the token is checked. A secret shorter than 32 characters answers 503.
  - The token is checked with `compare_digest` on bytes.
  - The checks run as a route-level dependency, so they run before the database session dependency.
  - Responses are `no-store`, including 422s (`NoStoreRoute`).
  - The SQL counts only `valid` tickets, through `order_items` and `orders`. It returns only `event_id`, `tickets` and `last_purchased_at`.
  - Eight mutants were all killed, including removing the flag check, removing the token check and accepting a short secret.
- **Gateway `/api/v1/internal/`:** nine variants (`//`, `%69`, `..`, `%2e%2e`, `..%2f`, uppercase, via `/me/…/..`) got the Gateway's own 404, or 503 for the uppercase path, with 0 upstream hits.
- **Identity:**
  - Introspection fails closed (`identity_http.py`). It rejects tokens outside printable ASCII without calling Identity, which prevents header injection.
  - It needs a UUID id and a `customer` role. A 403 from Identity becomes 503, because it means the service credential was refused.
- **Preference text:**
  - It is never logged: the code has only fixed log messages, and the audit line records the path only.
  - It is never echoed in a 422: the validation handler drops `input`/`ctx`.
  - It is never part of a cache key: the query vector key hashes the model, the prompt version and the text.
  - It is validated after authentication (500 code points, no NUL, no lone surrogate). The database enforces the same limit with a CHECK constraint.
- **SQL and pgvector:** every statement uses SQLAlchemy Core with bound parameters. The rank query excludes NaN distances. Vectors are checked for 768 finite float4 values before insert.

### Hexagonal boundaries: correct

- `domain/` imports only pure modules, and `test_architecture.py` kills an `httpx` import and an adapter import in `domain/`.
- `application/` is free of framework imports today, but nothing tests that (mutant A03 survives). Design D1 asks only for domain purity, so this is an observation, not a finding.
- Recommendations holds no credentials for another service's database (it receives only its own `DATABASE_URL`).
- Ticketing keeps its SQL behind `PurchaseSignalsPort`.

### Failure modes and configuration defaults: correct

- **Identity:** a timeout gives 503 (fail closed).
- **Ticketing:** a failure degrades history and popularity, and Ticketing is not asked again in the same request (`ask_ticketing`, killed mutant R25).
- **Events:** without a copy the answer is 503. With a copy, the request uses the copy.
- **Provider:** `disabled` is reported as `disabled`, a failure as `unavailable`, and nothing is retried in the request path.
- **Redis:** any failure gives BYPASS.
- **Defaults fail closed:**
  - the provider is `disabled`;
  - an empty Redis URL selects the null cache;
  - empty service tokens make the adapters report `unavailable` without calling;
  - the Ticketing flag is off;
  - Compose requires `H5_SIGNALS_TOKEN`.
- **Fault scoping:** the fault script refuses to run without `H5_DISPOSABLE_UAT=yes` and an allowed project, and it touches only containers prefixed with that project.

### CI workflow: sound

- The new `recommendations` job runs PostgreSQL with pgvector and Redis as service containers. It sets `TEST_POSTGRES_URL` and `TEST_REDIS_URL`, so the integration tests run instead of skipping. It also runs ruff, mypy, pytest, alembic, a health probe and `docker build`.
- `h5-gateway-stage-i`:
  - generates and masks the new secrets;
  - builds, migrates and starts Recommendations with the `disabled` provider;
  - seeds through the Gateway and runs the browser UAT, the smoke, the five-hop correlation check (with a cold catalog after the 61 s wait) and the fault script;
  - runs the unit tests of the five scripts.
- No step contacts a model provider.

## Findings

### F-001 (`S2-GW-CACHE-HIT-STALE-REQUEST-ID`), low: Gateway cache HITs return the `X-Request-ID` of another request (open)

- **Location:** `gateway/three-service-preview.conf:21,63-84`, and `services/events/events_service/http_audit.py:26`.
- **Trigger:** two anonymous `GET /api/v1/events` (or `/api/v1/events/{id}`) within 30 s. A 304 from a fresh entry behaves the same.
- **Expected vs observed:**
  - The Gateway generates `$request_id`, logs it and forwards it. Events echoes it in the response, and NGINX stores that response with its headers.
  - Every later HIT returns the stored `X-Request-ID` of the first request, which may come from another client. The Gateway log has a different `request_id` for the HIT.
  - In my probe, three requests returned `f86d743f…` three times, while the Gateway logged `f86d743f…`, `96480d60…` and `b13ff08d…`.
- **Harm:**
  - Anyone who correlates a public read by its response header lands on the wrong request.
  - This change introduced it, because there was no shared cache before.
  - The correlation check does not see it, because the traced recommendation request is not cached.
- **Evidence:** `critic-artifacts/gateway_probe.sh`, `gateway-stub-upstreams.conf` and `gateway-probe.log` (probes 1 and 3).
- **Suggested fix:**
  - In both cached locations, add `proxy_hide_header X-Request-ID;` and `add_header X-Request-ID $request_id always;`.
  - I verified both directives: each response then carries its own logged ID (probe 2), and `h5_gateway_contract_check.check()` still passes.
  - Add both directives to `REQUIRED_CACHE_DIRECTIVES`, and assert in the smoke that a HIT's `X-Request-ID` differs from the MISS's.

### F-002 (`S2-REC-OWNED-EVENT-BEYOND-50-PURCHASES`), low: an owned event can be recommended when the customer holds tickets for more than 50 events (open)

- **Location:**
  - `application/recommend.py:91,336-339`;
  - `domain/ranking.py:64-72`;
  - `specs/event-recommendations/spec.md:38-39`.
- **Trigger:** a customer holds valid tickets for 51 or more distinct events, and the event of their oldest purchase is still upcoming.
- **Expected vs observed:**
  - The spec says "SHALL NOT recommend an event for which the customer holds tickets", with no limit.
  - Only the newest `PURCHASES_LIMIT = 50` purchased events are requested (Ticketing returns them newest first, with a `LIMIT`) and excluded.
  - My repro, which uses the repository's fakes with a Ticketing fake that honours `limit`, recommends the owned "Concierto 1". The response still reports `history: ok` and `degraded: false`.
- **Context:** design D4, ADR-0016:20 and ENTREGA-ETAPA-II.md:160 document the limit, but neither the spec delta nor `tasks.md` § Descoped does. Archiving would put an unmet SHALL into `openspec/specs/event-recommendations`.
- **Evidence:** `critic-artifacts/repro_purchase_limit.py` and `.log` (`VIOLATION`).
- **Suggested fix:**
  - Before the archive, either qualify the requirement in the spec ("among the latest N purchased events", with a scenario) and list the limit under Descoped, or exclude completely.
  - Exclude completely with a separate Ticketing query: either a "held among these event ids" query over the candidates, or a list of held event ids without the profile limit.
  - Raising the limit to 200 only moves the threshold.

### F-003 (`S2-REC-FINGERPRINT-MODEL-UNTESTED`), low: no test covers the model id in the list fingerprint (open)

- **Location:** `application/recommend.py:260-279`, and `tests/test_recommend_use_case.py:623-760`.
- **Trigger:** delete `self._model` from the fingerprint.
- **Expected vs observed:** at least one test should fail. Instead, 697 tests pass (mutant R03).
  - Every other fingerprint input is guarded by a test that the mutation kills: purchases (R04), preferences (R05), catalog (R06) and popularity (R07).
  - `limit` has `test_another_limit_is_a_miss`.
- **Harm:** the code is correct today. A regression would merge green, and after an `EMBEDDING_MODEL` change a list built with the previous model would be served as a HIT, labelled `semantic: ok`, for up to 120 s.
- **Evidence:** `critic-artifacts/mutation-results.txt`.
- **Suggested fix:** add a use-case test in `test_recommend_use_case.py`. It should cache a complete list with model A, run the same inputs with model B, and assert a MISS and a store call.

## Observations (not defects)

- **Timeout budget versus the Gateway's 5 s `proxy_read_timeout`.** I reviewed it by reading only.
  - Each single failure stays under 5 s: Ticketing 2 s with no second ask, Events 2 s then 503, a hung provider 3 s on its first batch.
  - Two dependencies hanging at once can exceed 5 s, and the Gateway would then answer 504 instead of a degraded 200.
  - A provider that answers slowly but within its timeout, on a cold vector store, can too: up to 8 batches of 64 at 3 s each for 500 events.
  - The `reindex` warm-up and the 24-event demo make this unlikely in the demo. A request-level deadline would make it deterministic.
- **The database engine has no connect timeout** (`composition.py:68`). A blackholed (not refused) Recommendations database would hang a request on the OS TCP timeout. In Compose a stopped container fails fast, through DNS.
- **Default configuration:** with the default `disabled` provider, the 2-minute list cache never stores anything, because a `disabled` signal counts as degraded. The spec intends this, but the CI demo therefore never shows the list layer working. Only the local Ollama runs do.
- **Spec wording versus behaviour:** the scenario "Embedding provider unavailable" says the semantic signal is "reported unavailable" also when the provider is disabled. The code, design D4 and the smoke report `disabled`. Aligning the scenario text before the archive avoids a misleading spec.

## Limitations

- **H5 stack:** I did not bring up the H5 Compose stack, because port 8091, the full smoke, the fault script and the Chromium UAT belong to the QA reviewer. For those I relied on CI run 49130394805 and its logs.
- **Models:** I ran no embedding model and no Ollama overlay. I verified the dense path only through unit tests with fixed vectors and the real pgvector store.
- **Gateway probes:** I used NGINX stub upstreams. The probes show NGINX routing and caching decisions, not service behaviour. I did not re-run STALE serving locally; the CI fault-script PASS lines cover it.
- **Load:** I ran no load or latency measurement.
- **The branch moved during the review.** The local branch advanced past the reviewed commit, and I reviewed none of the new work:
  - first, as uncommitted changes at 16:09Z: `.github/workflows/ci.yml` and `services/recommendations/Dockerfile` were modified (`git diff` sha256 `89ae4085…`), and `evaluate.py` and `tests/test_evaluate.py` were untracked;
  - then, as the local commits `b6ca0ad` (`feat(recommendations)`, the offline hit-rate@5 evaluation, task 10.1) and `4a35dea` (`docs(evidence)`): 8 files, +1320/-11, not pushed. The `origin` head was still `4182dd3`.

  If these commits are pushed to the PR, the CI workflow, Dockerfile and `evaluate.py` changes need their own check and a green run. A changed head invalidates this verification for the files it touches.
- **Not reviewed:** the Legacy backend; the #110 and #115 content beyond what Stage II uses; the demo dataset's contents; and the frontend beyond `recommendationsApi.ts` and `recommendationsController.ts`. I did run Vitest, `tsc` and eslint on the frontend.

## Overall decision

**ACCEPT WITH CONDITIONS.** In `review-result@2` terms this is `warn`: three low findings are open, there is no blocker, and `approved=false`.

- **Strengths:**
  - The recommender, the three cache layers and the Ticketing signals match the specs and design D1-D14.
  - The test suite discriminates: 43 of the 45 mutants were killed, and the one survivor that matters is F-003.
  - CI on the head is green across 13 jobs.
- **Conditions before the OpenSpec archive:**
  1. Resolve F-002 in one of two ways: qualify the "holds tickets" requirement in the delta spec and list the 50-event limit under Descoped, or implement a complete exclusion.
  2. Fix F-001 in the Gateway and add the two directives to the contract check. Alternatively, record it as a known limitation in `docs/ENTREGA-ETAPA-II.md`.
  3. Add the model-switch test for F-003.
  4. Optionally, align the "Embedding provider unavailable" scenario wording with the `disabled` value (observation above).
- **Re-review:** none of these items changes the ranking or the cache semantics. A re-review needs only the affected tests and the static contract check, plus a green CI run on the new head.

## Commands run (outcomes)

All the commands below ran on a fresh scratch copy of the reviewed commit, outside the repository. The disposable containers (`critic-rev-*` and `critic-probe-*`, with ports bound to 127.0.0.1) were removed afterwards.

- **Snapshot:** `git archive 4182dd3 | tar -x`, then a blob-hash comparison with `git ls-tree -r 4182dd3`: 760/760 matched, before and after the runs.
- **PR and CI:**
  - `gh pr view 117`: OPEN, MERGEABLE, head `4182dd3`, 13 checks SUCCESS.
  - `gh run list --commit 4182dd3`: run 49130394805 `success`.
  - The job logs show 697, 164 and 191 passed, OpenSpec 26 passed, and the smoke and fault totals given above.
- **Recommendations** (Python 3.12, `pgvector/pgvector:pg16` and `redis:7-alpine`):
  - `ruff check .`: exit 0.
  - `mypy recommendations_service tests demo h5_recommendations_smoke.py`: no issues in 61 files.
  - `pytest -q -rs`: 697 passed, 0 skipped.
  - `alembic upgrade head`: exit 0, at head `0001_recommendations`.
- **Ticketing:** ruff clean; mypy found no issues in 23 files; `pytest`: 164 passed (the signal tests: 36 passed, against PostgreSQL).
- **Events:** ruff clean; mypy found no issues in 20 files; `pytest`: 191 passed (`test_public_cache.py`: 33 passed).
- **Script unit tests** (`python -m unittest discover -s scripts -p <file>`): `test_h5_gateway_contract_check` 25 OK, `test_verify_h5_correlation` 17 OK, `test_verify_stage_ii_faults` 39 OK, `test_verify_h5_frontend_openapi` 12 OK, `test_h5_browser_uat_helpers` 11 OK. `h5_gateway_contract_check.py`: PASS.
- **Frontend** (a scratch copy, `npm install --no-audit --no-fund --no-package-lock`): `vitest run` 67 passed (9 files), `tsc -b` exit 0, `eslint .` exit 0.
- **Mutation spot checks** (`critic-artifacts/mutate.py`, one exact replacement each, `pytest -x` on a copy):
  - Recommendations: 30 of 32 killed. The survivors are R03 (F-003) and A03 (an application-layer import, not required).
  - Ticketing: 8 of 8 killed. Events: 5 of 5 killed.
  - Details are in `critic-artifacts/mutation-results.txt`.
- **Gateway probe** (`critic-artifacts/gateway_probe.sh`, nginx 1.27-alpine, the reviewed config, stub upstreams):
  - MISS then HIT, an `Authorization` request gets BYPASS, and `/me/*` is never a HIT.
  - The internal-route variants got 404 or 503 with 0 upstream hits.
  - The stale `X-Request-ID` reproduced twice. The candidate fix was verified (probe 2).
- **redis-py 7.4.1 client:** built with the adapter's settings, it has no client retry. Refused: 2 ms; blackholed: 201 ms; unresolvable: about 50 ms.
- **F-002 repro:** `python -I critic-artifacts/repro_purchase_limit.py <snapshot>/services/recommendations` prints `VIOLATION`.
- **Result validation:** `orq-lite flow check-result schema:review-result@2 critic.json` (orq-lite v0.8.0, pack from `orq-lite init` in scratch) prints `valid`.

**Artifacts** (in `critic-artifacts/`): `gateway_probe.sh`, `gateway-stub-upstreams.conf`, `gateway-probe.log`, `repro_purchase_limit.py`, `repro_purchase_limit.log`, `mutate.py` and `mutation-results.txt`.
