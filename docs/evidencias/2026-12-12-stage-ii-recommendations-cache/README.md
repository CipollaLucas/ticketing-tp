# Evidence: stage-ii-recommendations-cache

Date of this index: 2026-12-13. Branch: `feat/stage-ii-recommendations-cache`.

| Item | Status |
| --- | --- |
| Pull request | [#117](https://github.com/CipollaLucas/ticketing-tp/pull/117) (merged into `main` on 2026-12-13 as `1dcc948`, after a rebase on `main` once #115 and #116 were merged; the change was archived in the follow-up PR `chore/openspec-archive-stage-ii`) |
| GitHub Actions run | [run 49152293757](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49152293757): all 13 jobs green on `b9183de`, the final head of the PR. Earlier: [run 49150658974](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49150658974): all 13 jobs green on `bb59c6c`, the head after the rebase on `main`. Before the rebase: [run 49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568): all 13 jobs green on `515fdbb` (includes 10.1, hardening and the review fixes); the first run, [49130394805](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49130394805), was green on `4182dd3` when the PR was opened. Commits after `515fdbb` that change code need their own run |

This folder is the index of all the evidence of the OpenSpec change `stage-ii-recommendations-cache`: a Recommendations service with hybrid, explainable event recommendations, and a caching policy per type of data (browser, Gateway `proxy_cache`, and the Redis cache of the Recommendations service). It lists every run with its command class and its real result, says what was NOT verified, and records the known limits. Every number below is copied from a file in this folder; nothing is estimated.

**The demo data is synthetic.** Organizers, venues, events, descriptions, prices and customers in `services/recommendations/demo/` are invented for the demonstration (see [7.3-demo-seed.md](7.3-demo-seed.md)). They resemble no real person or event, and the demo shows that the pipeline works (seed, Gateway, signals, ranking, cache), not how good real recommendations are.

## What is and is not verified

| Claim | State |
| --- | --- |
| Unit, integration and contract tests of every layer, the live stack without a model (smoke, faults, correlation), the React client tests | Verified, with the numbers in the task table below |
| CI as a local simulation (14 steps, and the `recommendations` job commands) | Simulated locally only |
| CI on GitHub | [run 49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568) green (13 of 13 jobs) on `515fdbb`; earlier run [49130394805](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49130394805) green on `4182dd3` |
| Task 2.1, the spike with a real embedding model (Ollama `embeddinggemma`) | Done and ticked, with the amended text ([spike-embeddings.md](spike-embeddings.md)): `embeddinggemma:300m` measured on CPU and GPU (768 dimensions, related texts ranked first); `embeddinggemma-2:270m` attempted, not runnable here (MLX runtime missing, 512 dimensions). Caveats: synthetic data, a small sample, GPU cold start 26 s above the 3 s adapter timeout |
| Semantic ranking quality (the `dense` signal with a real model) | Measured on synthetic data only: query margins +0.236, +0.266, +0.115 on 10 texts, and per-profile and per-preference lists on the 24 demo events with `embeddinggemma:300m` ([spike-embeddings.md](spike-embeddings.md), [7.4-smoke.md](7.4-smoke.md)). Not real-world quality; hit-rate@5 (task 10.1) was run on a synthetic population, see its row below. The reasons shown with the model on are only a hint (`similar_to_purchase` overstated). Earlier live runs used `EMBEDDING_PROVIDER=disabled` or a throwaway stub provider |
| A `HIT` on a recommendation list (`X-Recommendations-Cache: HIT`) | Observed with the real model on 2026-12-13, also with the repository's overlay and no override (`H5_EXPECT_SEMANTIC=ok`: `H5_RECOMMENDATIONS_HIT_OBSERVED=true`, 50 checks, exit 0; [7.4-smoke.md](7.4-smoke.md)). Without a model it cannot happen: a degraded list is never cached |
| Task 7.2, the live `reindex` with `H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro` | Done and ticked: 24 of 24 events embedded, a second run 0, with the repository's overlay and no override (the overlay image is now `${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}`; the original pin 0.40.5 could not read the volume) ([7.1-7.2-compose.md](7.1-7.2-compose.md)) |
| Task 8.4, browser UAT (Chromium) and the Recommendations OpenAPI check | Done locally, with caveats: OpenAPI check 15 operations, UAT exit 0 in real Chromium (Playwright 1.62), two screenshots ([8.4-browser-uat.md](8.4-browser-uat.md)). Not run on GitHub: the CI pins Playwright 1.56 |
| Task 9.3, the orq-lite `critic` and `qa` reviews on the PR head | Done and ticked. First pass done by two AI agents on `4182dd3`: both ACCEPT WITH CONDITIONS, 7 LOW findings, all fixed ([the record](../2026-12-13-stage-ii-agent-review/README.md), [13-review-fixes.md](13-review-fixes.md)); a scoped re-review (AI agent, on `4182dd3..a3dc7e5`) then verified the fixes, including on the live stack, and found one documentation defect (the placement of section 11 in tasks.md), fixed afterwards and confirmed by the controller (`openspec validate --strict` valid, section order checked) ([record](../2026-12-13-stage-ii-agent-review/README.md)) |
| Review fixes after the AI-agent reviews (gateway request id, Identity `no-store`, reindex timeout, spec limit, fingerprint test, deadline reserve, 10.1 wording, frontend) | Done and verified locally, with the numbers in [13-review-fixes.md](13-review-fixes.md) and [12-qa-frontend-fixes.md](12-qa-frontend-fixes.md); not re-run on GitHub; the scoped re-review ran them on the live H5 stack (smoke 48/48, faults 26/26, correlation, `no-store` and distinct HIT ids through the Gateway) |
| Task 9.4, the Spanish demo guide verified command by command on a fresh stack | Done: all 21 `bash` blocks run as written, without Ollama ([9.4-guide-run.md](9.4-guide-run.md)); section 10 (Ollama) was run separately on 2026-12-13 with the real model and a different image, see the rows for 2.1, 7.2 and 7.4 |
| Task 9.5, the delivery documents | Done ([9.5-delivery-docs.md](9.5-delivery-docs.md)); resynced after the final whole-branch review |
| Production cutover | Still NO-GO, as before this change |

## How to read this folder

- One file per task or group of tasks, named after the task id: `1.3-scaffold.md`, `4-ranking-domain.md`, `7.4-smoke.md`, ... Each has the commands run and their real output. Failing runs (RED) are kept next to the passing ones (GREEN).
- Task ids are those of [`tasks.md`](../../../openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/tasks.md); design decisions (D1 to D14) are in [`design.md`](../../../openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/design.md) and the binding scenarios in the specs under `openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/specs/`.
- Decision records: [ADR-0015, caching strategy by type of data](../../ADR-0015-caching-strategy.md) and [ADR-0016, hybrid content-based recommender and embedding providers](../../ADR-0016-hybrid-recommender.md). Both say `Status: Proposed — implemented in this change; acceptance pending PR review and CI`; the change to Accepted is part of the archive commit, after the PR is approved and CI is green. The delivery documents ([ENTREGA-ETAPA-II.md](../../ENTREGA-ETAPA-II.md), [BITACORA.md](../../BITACORA.md)) say the same.
- Test counts depend on what the environment offered. "with PG" means a disposable PostgreSQL (pgvector) was available through `TEST_POSTGRES_URL`; "with Redis" means `TEST_REDIS_URL`. Skipped tests are the ones that need them and are counted as skipped, not as passed.

## Method

1. **OpenSpec first.** Proposal, specs (the scenarios are the acceptance criteria), design (decisions D1 to D14) and tasks were written before the code. Where design and specs disagreed, the specs won. Two spec/design changes were made on purpose while implementing, both visible in the git history: the near-duplicate scenario of the MMR diversity requirement was reworded and a "weakly relevant event" scenario added (see [4-ranking-domain.md](4-ranking-domain.md), fix round 2), and the `caching-policy` spec was amended so that degraded recommendation lists are never cached (commit `753162f`; the consequence for the smoke is Decision 3 of [7.4-smoke.md](7.4-smoke.md)).
2. **Subagent-driven development.** The tasks were grouped into work units. Each unit was built by one implementer agent working on its own commits, then checked by an independent reviewer agent against the spec scenarios and the code quality. A review that found problems produced a fix round, which was re-reviewed, until the reviewer approved. The review reports are working notes and are not part of this folder; the fix rounds they caused are recorded in the evidence files: [4-ranking-domain.md](4-ranking-domain.md) (three rounds), [5.2-pg-store.md](5.2-pg-store.md), [7.1-7.2-compose.md](7.1-7.2-compose.md), [7.4-smoke.md](7.4-smoke.md), [8.1-8.3-react.md](8.1-8.3-react.md) and [8.4-browser-uat.md](8.4-browser-uat.md) (one round each). The AI-agent reviews of the delivered PR (task 9.3) are separate and PENDING.
3. **TDD.** The tests were written first. The RED output (failing before the code) and the GREEN output are in each evidence file. Several files add mutation checks: a defect is introduced on purpose and the tests must fail ([2.2](2.2-embedding-port.md), [3](3-ticketing-signals.md), [4](4-ranking-domain.md), [5.2](5.2-pg-store.md), [6.1](6.1-events-cache-headers.md), [7.3](7.3-demo-seed.md)).
4. **Live runs on a disposable Compose project.** The stack runs as the project `h5-gateway-uat` (the CI project name is `h5-gateway-ci`), always with `down --remove-orphans` and never with `-v`, so no volume of any other project is touched. Databases are tmpfs. The `ollama` volume was never mounted and no Ollama container was started in any run.
5. **Process-only secrets.** Every secret of the live runs (`H3_INTERNAL_TOKEN`, `H4_SALES_TOKEN`, `H5_SIGNALS_TOKEN`, `H3_TEST_PASSWORD`, `DEMO_SEED_PASSWORD`) was generated inside the single process that ran the stack and was never written to a file or printed. The folder is checked for secrets at the end of this file.

## Results by task

Command classes: **pytest** = `pytest -q -rs` in the service directory (Python 3.12 virtualenv); **lint** = `ruff check .` and `mypy`; **live** = Compose project `h5-gateway-uat`, Gateway on host port 8091; **vitest** = `npx vitest run` in `frontend/`.

| Task | Evidence | Command class | Real result |
| --- | --- | --- | --- |
| 1.1, 1.2 | [ADR-0015](../../ADR-0015-caching-strategy.md), [ADR-0016](../../ADR-0016-hybrid-recommender.md) | documents | Written; no run. Status: Proposed, acceptance pending PR review and CI |
| 1.3 | [1.3-scaffold.md](1.3-scaffold.md) | pytest, lint, `docker build` and `docker run` | RED: 1 failed, 3 passed (architecture test). GREEN: ruff clean, `9 passed` on the host and in the image; `/health` answered from the container |
| 1.4 | [1.4-migration.md](1.4-migration.md) | pytest with PG; `alembic upgrade/downgrade` | RED: `No 'script_location' key`. GREEN: migration tests `6 passed` with PG, 9 passed and 6 skipped without; upgrade creates the `vector` extension and both tables, downgrade removes them |
| 2.1 | [spike-embeddings.md](spike-embeddings.md) | spike with Ollama, `/v1/embeddings` | Done. `embeddinggemma:300m`: 768 dims, related queries ranked first (margins +0.236, +0.266, +0.115); latency CPU cold 1687 ms, warm 308.0 ms per text (median of 20); GPU cold 26207 ms, warm 299.5 ms; 10-text batch 577.1 ms CPU, 444.3 ms GPU. `embeddinggemma-2:270m` attempted: does not run (MLX) and has 512 dims. The original image pin 0.40.5 did not find the model (spike ran on 0.32.5, now the overlay default) |
| 2.2 | [2.2-embedding-port.md](2.2-embedding-port.md) | pytest with `httpx.MockTransport` | `36 passed` for the adapters; whole service `45 passed, 6 skipped`; mutation checks fail as expected (batch 64 to 65, prompt not applied). No network, no model |
| 3.1, 3.2 | [3-ticketing-signals.md](3-ticketing-signals.md) | pytest in `services/ticketing`, with and without PG | RED shown. Route tests `31 passed`; full Ticketing suite `164 passed` with PG, `142 passed, 22 skipped` without; ruff and mypy clean |
| 4.1 to 4.4 | [4-ranking-domain.md](4-ranking-domain.md) | pytest (pure domain, no PG) | First round `115 passed, 6 skipped`; after three fix rounds the whole service was `278 passed, 24 skipped`. The fix round 3 corrected the recorded RED count to `12 failed, 107 passed` and records a mutation-kill table (M1 to M7 killed) |
| 5.1 | [5.1-adapters.md](5.1-adapters.md) | pytest with fake transports | RED `5 failed, 103 passed`; GREEN `108 passed` for the adapters; whole service `223 passed, 6 skipped` |
| 5.2 | [5.2-pg-store.md](5.2-pg-store.md) | pytest with PG (pgvector) | `22 passed` first, `28 passed` after fix round 1; whole service `276 passed` with PG, `252 passed, 24 skipped` without; SQL cosine against the NumPy reference, max difference `2.5e-8` (as recorded in that file) |
| 5.3 | [5.3-use-cases.md](5.3-use-cases.md) | pytest with fakes | `65 passed` for the use case; whole service `382 passed, 24 skipped`; also the RED of four hardening commits (13 failures against `7093e31`, all green after) |
| 5.4 | [5.4-http-routes.md](5.4-http-routes.md) | pytest (HTTP tests) | `96 passed` for the routes; whole service `478 passed, 24 skipped` |
| 5.5 | [5.5-reindex.md](5.5-reindex.md) | pytest | Reindex `13 passed` (a second run embeds nothing); whole service `513 passed, 24 skipped` |
| 6.1 | [6.1-events-cache-headers.md](6.1-events-cache-headers.md) | pytest in `services/events` | RED `32 failed, 1 passed`; GREEN `33 passed`; Events suite `190 passed, 1 skipped`, `191 passed` with PG |
| 6.2 | [6.2-redis-cache.md](6.2-redis-cache.md) | pytest, with and without a real Redis | `562 passed, 32 skipped` without Redis; `570 passed, 24 skipped` with Redis |
| 6.3 | [6.3-gateway.md](6.3-gateway.md) | `unittest`, `nginx -t`, stub upstream | Contract check: RED `failures=15, errors=10`; GREEN 25 tests OK; `nginx -t` OK in a throwaway container; behaviour against a stub upstream: MISS, HIT, BYPASS, EXPIRED, STALE (transcript below) |
| 7.1, 7.2 | [7.1-7.2-compose.md](7.1-7.2-compose.md) | `docker compose config`; live | Live without Ollama: 9 services healthy plus the Gateway (no healthcheck), `nginx -t` OK inside the Gateway, schema and `vector` extension present. On 2026-12-13 with the real model (ro mount of the `ollama` volume, image 0.32.5): `config` OK with and without the GPU file, `reindex` 24 of 24 embedded then 0, 24 vectors of 768 dimensions. Re-run with the repository's overlay and no override (image default `0.32.5`): `reindex` 24 of 24 then 0. Ticked |
| 7.3 | [7.3-demo-seed.md](7.3-demo-seed.md) | pytest; live seed | Suite `606 passed, 32 skipped`. Seed: `users created 7`, `organizers promoted 3`, `events created 24`, `purchases placed 10`; the second run is a no-op (`users created 0, existing 7`, `events created 0, existing 24`, `purchases placed 0, already recorded 10`) |
| 7.4 | [7.4-smoke.md](7.4-smoke.md) | live, `h5-recommendations-smoke` | No model: `PASS: all 48 Stage II recommendation and cache checks`, exit 0, `H5_RECOMMENDATIONS_HIT_OBSERVED=false`. With a throwaway stub provider (mode `ok`): `all 50 ... checks`, exit 0, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`. Negative runs fail as expected (pinning `ok` without a model: exit 1; refused environments: exit 2). With the real model (`H5_EXPECT_SEMANTIC=ok`, image 0.32.5): `PASS: all 50 Stage II recommendation and cache checks`, exit 0, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`; a second run with the 61 s cold wait and `verify_h5_correlation.py`: the trace ID in five logs. Re-run with the repository's overlay and no override: `all 50 ... checks`, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`, exit 0. Ticked |
| 7.5 | [7.5-faults.md](7.5-faults.md) | live, `scripts/verify_stage_ii_faults.py` from the host | `PASS: all 26 Stage II fault-injection checks`, exit 0, on two separate fresh stacks. A SIGTERM during the Redis outage restarted Redis (`redis state after: running healthy`) and the script exited 1. Refusals exit 2. Unit tests of the script: `Ran 32 tests ... OK` when it was recorded. After the final review, `StopGuard.restore` also survives a `TimeoutExpired`/`OSError` and ignores a second SIGINT/SIGTERM (two new unit tests, covered by unit tests only, no live rerun) |
| 7.6 | [7.6-correlation.md](7.6-correlation.md) | live, `scripts/verify_h5_correlation.py` | The recommendation request ID is found in the logs of five processes (Gateway, Recommendations, Identity, Events, Ticketing): exit 0 on a cold catalog copy; exit 1 with a clear message when the warm copy means Events is never called, and on the two negative controls. 17 new unit tests; all `scripts/` tests `Ran 80 tests ... OK` when it was recorded (108 after task 8.4, 110 after the final-review `StopGuard` fix) |
| 7.7 | [7.7-ci.md](7.7-ci.md) | local simulation of `ci.yml` | `recommendations` job commands: ruff clean, mypy `no issues found in 61 source files`, `697 passed` with PG and Redis and nothing skipped, `0001_recommendations (head)`. The 14 steps of the extended `h5-gateway-stage-i` job ran live, all `exit=0`. Later confirmed on GitHub: [run 49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568), 13 of 13 jobs green on `515fdbb` |
| 8.1 to 8.3 | [8.1-8.3-react.md](8.1-8.3-react.md) | vitest, `tsc`, `eslint`, `vite build` | `67 passed` in 9 test files after one fix round (64 before it); `tsc`, `eslint` and `vite build` clean. Components render on the server: effects and real DOM focus are left to 8.4 |
| 8.4 | [8.4-browser-uat.md](8.4-browser-uat.md), [8.4-carousel.png](8.4-carousel.png), [8.4-focus-ring.png](8.4-focus-ring.png) | `verify_h5_frontend_openapi.py`, `h5_react_browser_uat.py` in real Chromium; live | Done locally, with caveats. OpenAPI: `PASS: 15 React operations match independently owned OpenAPI methods`. UAT: exit 0 (carousel keyboard, preferences, ETag/304, `Vary`, 401 banner, owner/admin see nothing), two screenshots. One defect found and fixed in this change (the focus ring was clipped by `.reco-list`). Unit tests of `scripts/`: `Ran 108 tests ... OK`. Caveats: Playwright 1.62 locally, CI pins 1.56 and has not run; 404/503 hiding through the Gateway, demo mode and a server-side 422 are not verified in the browser; the production-build probe used a scratch script outside the repository |
| 9.1 | this file | grep and link check | See the last section. The spike section is [spike-embeddings.md](spike-embeddings.md) (task 2.1 done) |
| 9.2, 9.3 | none; first-pass reviews in [the review folder](../2026-12-13-stage-ii-agent-review/README.md) | PR, CI, AI-agent reviews | PR [#117](https://github.com/CipollaLucas/ticketing-tp/pull/117) open; CI run [49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568) green (13 of 13) on `515fdbb`; 9.2 and 7.7 ticked. 9.3 done: the first pass of the AI-agent reviews (on `4182dd3`) is recorded, its 7 LOW findings are fixed and the scoped re-review (see the review record) confirmed them |
| 9.4 | [9.4-guide-run.md](9.4-guide-run.md) | the 21 `bash` blocks of the guide, run as written on a fresh stack | Done, without Ollama; the run printed 0 occurrences of each of the five process-only secrets; run 3 OK after four guide defects were found and fixed in runs 1 and 2 |
| 9.5 | [9.5-delivery-docs.md](9.5-delivery-docs.md) | delivery documents and link check | Done: [ENTREGA-ETAPA-II.md](../../ENTREGA-ETAPA-II.md), the root README line, the bitácora row; ADR status is Proposed (see above) |
| 10.1 | [10.1-evaluation.md](10.1-evaluation.md) | `evaluate.py`, offline; hybrid with a throwaway Ollama 0.32.5 container (`embeddinggemma:300m`) | Done, on SYNTHETIC data only (events, tastes and purchases come from rules the same author wrote, so it checks that the pipeline recovers them, not real-user quality). 200 simulated customers, latest purchase held out, hit-rate@5 with a 95% bootstrap interval: popularity 73/200 = 36.5% [30.0%, 43.0%]; lexical plus popularity 131/200 = 65.5% [58.5%, 72.0%]; hybrid 130/200 = 65.0% [58.5%, 71.5%] (hybrid minus lexical -0.005, interval [-0.055, +0.045]: no difference seen). Also a weight sensitivity table, nearest-purchase similarity ranges and the 3 personas (anecdotal). Two runs gave identical output. 31 new tests, whole service `696 passed, 32 skipped` without PG/Redis, ruff and mypy clean |
| 11 | [11-hardening.md](11-hardening.md) | pytest, stub-server checks, throwaway PG and Redis | Embedding warm-up, `/ready`, a 4 s request deadline and the route table; later, the deadline reserve (review fixes). Warm-up not run against a real cold Ollama; deadline and `/ready` not run through the Gateway |
| 12 | [12-qa-frontend-fixes.md](12-qa-frontend-fixes.md) | vitest, real Chromium | The two frontend findings of the QA review (F-QA-02 overflow, F-QA-03 preference load error), fixed by FW-B |
| 13 | [13-review-fixes.md](13-review-fixes.md) | pytest, `unittest`, isolated nginx probe, `openspec validate` | The backend, gateway and spec findings of the two AI-agent reviews and of the 10.1 and hardening task reviews, with real counts. Probe: [13-artifacts/gateway-request-id-probe.log](13-artifacts/gateway-request-id-probe.log) |

## Cache header transcript

Real lines, copied from the evidence files named in each block. The first three blocks come from live runs of the stack; the fourth from the stub-upstream run of 6.3. Header names are shown as each tool printed them.

**Gateway to Events (public catalog, anonymous), excerpt.** Live stack, [7.1-7.2-compose.md](7.1-7.2-compose.md):

```
### catalog #1 (expect MISS)
cache-control: public, max-age=10, s-maxage=30
etag: "15cd292ae2a2f84ebebb6e23f9758c92"
X-Cache-Status: MISS
### catalog #2 (expect HIT)
cache-control: public, max-age=10, s-maxage=30
etag: "15cd292ae2a2f84ebebb6e23f9758c92"
X-Cache-Status: HIT
```

**Recommendations (private, authenticated).** Live stack, [7.1-7.2-compose.md](7.1-7.2-compose.md). No model, so the list is degraded and the cache reports `MISS` twice:

```
cache-control: private, no-cache
vary: Authorization
etag: "1bf0aee83e245ceb7667d232d536ce40"
x-recommendations-cache: MISS
```

**Fault injection, live (excerpt)**, [7.5-faults.md](7.5-faults.md) (the response body summary that follows `Vary` on each line is omitted here):

```
[prime] GET /api/v1/events?limit=61 -> 200 X-Cache-Status=MISS X-Recommendations-Cache=<absent> Cache-Control=public, max-age=10, s-maxage=30 ETag="5ae5801cb1c7a08fb1c7361f15c7ca5f" Vary=<absent>
[redis down #1] GET /api/v1/me/recommendations -> 200 X-Cache-Status=<absent> X-Recommendations-Cache=BYPASS Cache-Control=private, no-cache ETag="5b671275b2bc1f6f7fc06ad30fcf0649" Vary=Authorization
[redis back] GET /api/v1/me/recommendations -> 200 X-Cache-Status=<absent> X-Recommendations-Cache=MISS Cache-Control=private, no-cache ETag="5b671275b2bc1f6f7fc06ad30fcf0649" Vary=Authorization
[events down] GET /api/v1/events?limit=61 -> 200 X-Cache-Status=STALE X-Recommendations-Cache=<absent> Cache-Control=public, max-age=10, s-maxage=30 ETag="5ae5801cb1c7a08fb1c7361f15c7ca5f" Vary=<absent>
[events down, no copy] GET /api/v1/me/recommendations -> 503 X-Cache-Status=<absent> X-Recommendations-Cache=<absent> Cache-Control=no-store ETag=<absent> Vary=<absent>
[events back] GET /api/v1/events?limit=61 -> 200 X-Cache-Status=REVALIDATED X-Recommendations-Cache=<absent> Cache-Control=public, max-age=10, s-maxage=30 ETag="5ae5801cb1c7a08fb1c7361f15c7ca5f" Vary=<absent>
```

**Smoke assertions, live (excerpt)**, [7.4-smoke.md](7.4-smoke.md). The `304` and the `HIT` of a recommendation list are recorded only as the smoke's own check lines (there is no raw header dump of them in this folder; the 304 route behaviour is also covered by the HTTP tests of [5.4](5.4-http-routes.md) and [6.1](6.1-events-cache-headers.md)). The `HIT` line comes from the run with the throwaway stub provider, not from Ollama:

```
PASS: a matching If-None-Match gets 304 without a body and keeps the ETag
PASS: the repeated request reports HIT (complete list, cached; 1 request)
PASS: the published detail is read through the Gateway: MISS, then HIT
PASS: the Gateway still shows the unpublished event from its cache (HIT, 200)
PASS: an authenticated read bypasses the cache and sees the truth (BYPASS, 404)
PASS: the anonymous public catalog is a MISS, then a HIT
PASS: the catalog read with Authorization is a BYPASS
PASS: no /api/v1/me/* response was served from the Gateway cache (23 seen)
```

In the run without a model the same smoke prints `PASS: the repeated request reports MISS (degraded list, never cached; 1 request)`.

**Gateway against a stub upstream (excerpt)**, [6.3-gateway.md](6.3-gateway.md) (a stub that answers `Cache-Control: public, max-age=10, s-maxage=2`; it is not the real Events service):

```
anon 1:      200 X-Cache-Status: MISS
anon 2:      200 X-Cache-Status: HIT
bearer:      200 X-Cache-Status: BYPASS
anon 3:      200 X-Cache-Status: HIT           (the bearer response was not stored)
expired:     200 X-Cache-Status: EXPIRED       (after 3 s, s-maxage=2)
events down: 200 X-Cache-Status: STALE         (stub stopped)
internal:    404 Cache-Control: no-store
fallback:    503 Cache-Control: no-store
```

A `HIT` of `X-Cache-Status` never appears on a `/api/v1/me/*` response: the smoke recorded 23 such responses in one run and none was a `HIT`.

## Runs without a model, and what they cannot show

Every live run of this folder except the one of 2026-12-13 (see [7.4-smoke.md](7.4-smoke.md), "Run with real Ollama") used `EMBEDDING_PROVIDER=disabled`, so the `semantic` signal is `disabled`, the response is `degraded: true` and the strategy is lexical plus popularity (hybrid for customers with purchases, popularity for a cold start). With this in mind:

- The lexical and popularity rankings, the exclusion of already purchased events, the reasons, the cache keys and invalidation, the Redis and Events fault handling, the correlation of the request ID and the React client are verified.
- The dense (embedding) ranking is verified only with fixed vectors (unit tests, NumPy against SQL on pgvector) and with the throwaway stub provider (a 40-line OpenAI-compatible server that hashes words into 768 dimensions, kept outside the repository). It was run with the real model once, on 2026-12-13, on synthetic data only (see the next two bullets); the stub is not reproducible from the repository, and its run says nothing about the quality of `embeddinggemma`.
- The recommendation list `HIT` was first observed in run 2 of the 7.4 smoke with that stub, and on 2026-12-13 with the real model: `H5_EXPECT_SEMANTIC=ok` printed `H5_RECOMMENDATIONS_HIT_OBSERVED=true` (it is printed only if a `HIT` was seen, and a pinned `ok` run cannot pass without one).
- Task 2.1 (the spike) and task 7.2's live reindex ran on 2026-12-13 after the user approved mounting the `ollama` volume read-only, and are ticked. The image the overlay pinned (`ollama/ollama:0.40.5`) could not read that volume's model manifests, so the overlay now defaults to `${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}` and the live run was repeated with repository files only; `embeddinggemma-2:270m` was attempted and cannot run here (MLX runtime missing, 512 dimensions). The choice (`embeddinggemma:300m`, ADR-0016) is measured on a small synthetic sample.
- With the semantic signal on, the reasons are only a hint: `matches_preferences` is built from shared words (absent when the match comes only from the model) and `similar_to_purchase` is added whenever the nearest purchase has a similarity above 0 (almost always with dense cosines). The ranking is sound; the two labels overstate the relation ([7.4-smoke.md](7.4-smoke.md), "Findings and limits"). Not changed.

## Known limits and caveats

- **Scaling.** Ticketing indexes `orders.customer_id` and `orders.event_id`, but there is no index on `orders.created_at`; the popularity query filters on it over a time window (`orders.created_at >= since`, in `services/ticketing/ticketing_service/purchase_signals_persistence.py`; see [3-ticketing-signals.md](3-ticketing-signals.md)). Fine for the demo size, a scan on a large table. The Recommendations service also reads up to 500 candidate vectors per uncached request.
- **Alembic `env.py`.** `services/recommendations/alembic/env.py` prefers a URL injected through `config.attributes["url"]` (the tests use it) and falls back to the settings; the Ticketing `env.py` reads only the settings. The difference is intentional but worth knowing.
- **Degraded lists are never cached.** Only a complete list (every signal `ok`) is stored. This amended the `caching-policy` spec during the change; it is why, without a model, a repeated request is a `MISS`, never a `HIT`.
- **The stub provider is not reproducible.** See above: it lives outside the repository.
- **Weights and popularity dominance.** The RRF weights `1.0 / 0.7 / 0.3` (dense, lexical, popularity, design D4) are starting values. In the live seed the personas' own purchases are the only sales in the stack, so another persona's best seller appears in each persona's top 3 as a `popular` item next to the items that match their own theme ([7.3-demo-seed.md](7.3-demo-seed.md), "Recommendations through the Gateway"). This is a calibration observation, not a defect of the contract; the offline evaluation of task 10.1 ([10.1-evaluation.md](10.1-evaluation.md)) can compare weight settings but, on synthetic data written by the same author as the rules, it is not a reason to change them (the defaults were not tuned).
- **Only the latest 50 purchases are excluded.** Recommendations fetches `PURCHASES_LIMIT = 50` purchased events from Ticketing and the domain excludes exactly those. A customer who holds tickets for more than 50 distinct events (ordered by last purchase) can be recommended one they own. The `event-recommendations` spec was qualified to say so (the exclusion covers the customer's 50 most recent purchased events; critic finding `S2-REC-OWNED-EVENT-BEYOND-50-PURCHASES`, see [13-review-fixes.md](13-review-fixes.md)), and it is also in design D4, ADR-0016 and the tasks' deferred list, instead of changing the code late; fetching up to 200, Ticketing's maximum, while the profile keeps 50, is a one-line follow-up that was not taken.
- **Provider switch versus a list `HIT`.** The list fingerprint does not include whether the provider is enabled. After switching to `EMBEDDING_PROVIDER=disabled`, a cached list can still be served as a `HIT` with `semantic: ok` for up to 120 s (the list TTL); a `MISS` reports `disabled` at once (documented in `application/cache.py` and ADR-0016, Rollback).
- **Request-level deadline (a limit that the hardening closed).** The hop timeouts are per call while the Gateway has `proxy_read_timeout 5s`; `GET /api/v1/me/recommendations` now runs under an overall 4 s deadline that caps every outbound call, and the optional Ticketing purchases call keeps a 1 s reserve for the required catalog ([11-hardening.md](11-hardening.md), review fixes). Still open: a PostgreSQL statement that never returns is not capped, and the deadline was not exercised through the Gateway.
- **An OpenAI-compatible provider must return 768 dimensions.** The store is `vector(768)` and the adapter sends no `dimensions` parameter; otherwise the semantic signal is always `unavailable`. The OpenAI case has never been run.
- **Reason terms in Redis.** The cached list value holds `reasons[].terms`, words derived from the customer's preference text (accepted in `application/cache.py`). They are words that also occur in public event text. The preference text itself is never stored in Redis.
- **Privacy of preference text.** Preference text is kept out of store errors (see [5.2-pg-store.md](5.2-pg-store.md), fix round 1) and out of cache keys ([5.5-reindex.md](5.5-reindex.md), item 5). The local variables of a failing frame could still hold it if an error tracker captured locals; none is configured in this change.
- **CI.** The new and extended CI jobs have been simulated locally only. The first GitHub run may show differences listed in [7.7-ci.md](7.7-ci.md), "What was only locally simulated, or not run at all" (for example the runner's Python version and the Chromium UAT on a stack that the smoke has already seeded).

## Spec scenarios covered by construction

Two scenarios have no test that asserts them directly; the evidence is the shape of the configuration and the code, read in the final review.

- **`customer-preferences`, "Logs omit the text" (the Gateway half).** The Gateway's only access log format, `h5_access` in `gateway/three-service-preview.conf` (lines 9 and 10), writes `request_id`, `method`, `$uri` (path without the query), `status`, `request_time` and `upstream_response_time`: no request body and no query arguments, so the preference text cannot reach it. The Recommendations half is asserted by `test_the_preference_text_is_never_logged` ([5.4-http-routes.md](5.4-http-routes.md)). The Gateway half has no live check of its own.
- **`hexagonal-modules`, "holds no credentials for their databases".** The Compose service `h5-recommendations` (`docker-compose.h5-gateway-preview.yml`) receives one `DATABASE_URL`, its own (`h5-recommendations-db`); the other settings are three service URLs, the two service tokens and `REDIS_URL`. Its adapters reach Identity, Events and Ticketing over HTTP only, and the architecture test forbids frameworks, ORM and HTTP in `domain/`.

## Deferred minors

Items the reviews found and the team consciously left for a hygiene pass or a later stage; none breaks a spec scenario.

- **Gateway contract check:** it can be evaded in a few ways (an `include`, quoted directive names, `proxy_store`/`fastcgi_cache`, nested location attribution); harden if time.
- **Events:** the OpenAPI does not advertise `304`; `NO_STORE` is defined twice; no test for the catalog ETag changing when an event starts.
- **Recommendations:** the vector dimension `768` is repeated in four places, one of them the overridable setting `EMBEDDING_DIMENSIONS` (add a drift test or share one constant; a different value makes the semantic signal `unavailable`, not a startup failure); a corrupt non-UTF-8 cache value is reported as `BYPASS`, not as a miss; the exception `PreferencesUnavailable` is not picklable; two tests depend on `REDIS_URL` not being exported in the shell.
- **Smoke and faults:** the smoke checks the `403` only for an `event_owner`, not for an administrator; the smoke service has no Compose profile; `__pycache__` is copied into the image (no `.dockerignore`, pre-existing); the correlation check matches the log field by substring.
- **React:** a mixed-language 422 message; focus loss when a card is unmounted or the textarea is disabled; the over-limit message styling. The 401 banner and the mount effects were checked in the 8.4 browser UAT.
- **Evidence wording:** corrected in the final-review pass (`7.3-demo-seed.md` dataset tests 17 to 18, `7.6-correlation.md` wording, `7.5-faults.md` excerpt label, `8.4-browser-uat.md` stale sentence).

## Verification of this README

### Secrets scan

Command, run from this folder on 2026-12-13 over every file including this README (the patterns are written with a bracket around one letter so that this README does not match its own patterns):

```
grep -rEin 'passw[o]rd=|toke[n]=|secre[t]=|api[_-]?ke[y]|bearer [a-z0-9]|ey[J]|[0-9a-f]{64}' . | cut -d: -f1,2 | sort -V
```

Real output (file and line of each match; 26 matches, none is a secret; run again on 2026-12-13 after the review fixes: the README match moved from line 139 to 143 because of the new rows, and `13-artifacts/gateway_request_id_probe.sh:33` is new, a fake authentication value; `10.1-evaluation.md`, `11-hardening.md`, `12-qa-frontend-fixes.md` and `13-review-fixes.md` have no match):

```
1.4-migration.md:10
2.2-embedding-port.md:9
2.2-embedding-port.md:54
3-ticketing-signals.md:24
5.1-adapters.md:25
5.1-adapters.md:60
5.2-pg-store.md:26
5.4-http-routes.md:99
6.3-gateway.md:65
6.3-gateway.md:72
7.1-7.2-compose.md:13
7.1-7.2-compose.md:366
7.3-demo-seed.md:58
7.4-smoke.md:24
7.4-smoke.md:117
7.4-smoke.md:174
7.4-smoke.md:374
7.4-smoke.md:448
7.4-smoke.md:580
7.4-smoke.md:1026
9.4-guide-run.md:227
9.4-guide-run.md:540
9.5-delivery-docs.md:64
13-artifacts/gateway_request_id_probe.sh:33
README.md:143
spike-embeddings.md:47
```

Every match was read and is harmless:

- `1.4-migration.md:10`, `3-ticketing-signals.md:24`, `5.2-pg-store.md:26`: a `docker run` for a disposable PostgreSQL whose password is the placeholder `<throwaway>`, not a value.
- `2.2-embedding-port.md:9` and `:54`: the name of the setting that holds the embedding provider's credential and the name of a test that mentions it; no value.
- `5.1-adapters.md:25` and `:60`, `5.4-http-routes.md:99`, `6.3-gateway.md:65`, `7.3-demo-seed.md:58`, `7.4-smoke.md:117`, `:174`, `:374`, `:448`, `:580`, `:1026`, `9.5-delivery-docs.md:64` and `README.md:143`: the word for the authentication scheme, in prose or in a check label ("401 with a ... challenge"); the pattern matches that word followed by a space and a letter.
- `13-artifacts/gateway_request_id_probe.sh:33`: an `Authorization` header with the scheme word and the fake value `probe-not-a-token`, sent to a stub nginx in the probe; not a credential.
- `6.3-gateway.md:72`: an `Authorization` header of the form scheme plus the dummy word `test-token`, which a stub upstream saw; a fixed dummy word used in the test, not a credential.
- `7.1-7.2-compose.md:13`: an environment assignment whose right side is a reference to a process variable (no value). `:366`: an `export` of the signals-token variable with the placeholder `<that value>`.
- `7.4-smoke.md:24`: a call signature in prose whose password argument is the literal ellipsis.
- `spike-embeddings.md:47`: the SHA-256 digest of an Ollama model blob (a content hash printed in an Ollama log line about a missing file), not a credential.
- `9.4-guide-run.md:227`: an environment assignment whose right side is a reference to a process variable (`$H3_TEST_...`), no value. `:540`: a negative test of the guide that sends the scheme word plus the made-up word `inventado` (Spanish for "invented") to show a 401; not a credential.

No match is a token, password, API key or JWT (`ey` plus `J`); the only 64-character hexadecimal string is the Ollama blob digest above. The folder holds 32-character hexadecimal request and trace IDs and ETags, which are not secrets. The evidence files state that the live-run secrets were generated per process and never written down. The scan covers the files that exist today (including `9.4-guide-run.md` and `9.5-delivery-docs.md`, which the first version of this scan predated); any evidence file added later has to be scanned again.

### Relative links

A small script (kept outside the repository; the method is the one of [9.5-delivery-docs.md](9.5-delivery-docs.md)) resolved every relative Markdown link of this README and of every document touched by the final-review fix wave against the file system, on 2026-12-13:

```
python3 -I check_links.py <the files listed below>
evidence/README.md: relative links 66, resolved 66, missing 0
evidence/7.3-demo-seed.md: relative links 0, resolved 0, missing 0
evidence/7.5-faults.md: relative links 0, resolved 0, missing 0
evidence/7.6-correlation.md: relative links 0, resolved 0, missing 0
evidence/8.4-browser-uat.md: relative links 2, resolved 2, missing 0
evidence/9.5-delivery-docs.md: relative links 0, resolved 0, missing 0
docs/ENTREGA-ETAPA-II.md: relative links 38, resolved 38, missing 0
docs/BITACORA.md: relative links 11, resolved 11, missing 0
README.md: relative links 22, resolved 22, missing 0
docs/ADR-0015-caching-strategy.md: relative links 5, resolved 5, missing 0
docs/ADR-0016-hybrid-recommender.md: relative links 2, resolved 2, missing 0
openspec/changes/stage-ii-recommendations-cache/design.md: relative links 2, resolved 2, missing 0
openspec/changes/stage-ii-recommendations-cache/proposal.md: relative links 0, resolved 0, missing 0
TOTAL: relative links 148, resolved 148, missing 0
(in the listing, `evidence/` stands for this folder; the root `README.md` line is the repository's)
```

The links to the pending PR and CI run are text lines, not links. The `9.4` and `9.5` evidence files are linked from the tables above.

### Real-Ollama additions (2026-12-13)

After the real-Ollama run (spike, live stack, smoke) the same secrets scan was run again (the list above is its output) and
the relative links of the files touched by that run were checked with the same kind of script (kept outside the repository,
`python3 -I check_links.py <files>`; `evidence/` stands for this folder):

```
evidence/README.md: relative links 75, resolved 75, missing 0
evidence/spike-embeddings.md: relative links 1, resolved 1, missing 0
evidence/7.1-7.2-compose.md: relative links 1, resolved 1, missing 0
evidence/7.4-smoke.md: relative links 4, resolved 4, missing 0
openspec/changes/stage-ii-recommendations-cache/tasks.md: relative links 35, resolved 35, missing 0
docs/ETAPA-II-DEMO-GUIA.md: relative links 8, resolved 8, missing 0
docs/ENTREGA-ETAPA-II.md: relative links 41, resolved 41, missing 0
docs/BITACORA.md: relative links 11, resolved 11, missing 0
docs/ADR-0016-hybrid-recommender.md: relative links 2, resolved 2, missing 0
openspec/changes/stage-ii-recommendations-cache/design.md: relative links 2, resolved 2, missing 0
TOTAL: relative links 180, resolved 180, missing 0
```

The live runs (the first run and the re-run with the repository's overlay) also counted, inside the process that held them, the occurrences of each of the five generated secret
values in every log kept outside the repository for the run: 0 for `H3_INTERNAL_TOKEN`, `H4_SALES_TOKEN`,
`H5_SIGNALS_TOKEN`, `H3_TEST_PASSWORD` and `DEMO_SEED_PASSWORD`. `~/.h5-demo.env` was never read. After the last edit,
`openspec validate stage-ii-recommendations-cache --strict` printed `Change 'stage-ii-recommendations-cache' is valid`.

After the task 10.1 additions (2026-12-13) the same checks were run again: the secrets scan above printed 25 matches (the same 25; `10.1-evaluation.md` has none), the link check resolved every relative link of this README (77 of 77), of `10.1-evaluation.md` (0 links), of `docs/ENTREGA-ETAPA-II.md` (42 of 42) and of `tasks.md` (36 of 36), with 0 missing, and `openspec validate stage-ii-recommendations-cache --strict` printed `Change 'stage-ii-recommendations-cache' is valid`. The 10.1 run did not use any secret: the embedding provider was a local container with no API key.
