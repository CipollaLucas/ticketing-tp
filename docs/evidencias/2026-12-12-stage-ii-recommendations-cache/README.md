# Evidence: stage-ii-recommendations-cache

Date of this index: 2026-12-13. Branch: `feat/stage-ii-recommendations-cache`.

| Item | Status |
| --- | --- |
| Pull request | PENDING (no PR yet; the link is added when it exists, task 9.2) |
| GitHub Actions run | PENDING (nothing has run on GitHub; the run link and the status of every job are added after the push, task 7.7 / 9.2) |

This folder is the index of all the evidence of the OpenSpec change `stage-ii-recommendations-cache`: a Recommendations service with hybrid, explainable event recommendations, and a caching policy per type of data (browser, Gateway `proxy_cache`, and the Redis cache of the Recommendations service). It lists every run with its command class and its real result, says what was NOT verified, and records the known limits. Every number below is copied from a file in this folder; nothing is estimated.

**The demo data is synthetic.** Organizers, venues, events, descriptions, prices and customers in `services/recommendations/demo/` are invented for the demonstration (see [7.3-demo-seed.md](7.3-demo-seed.md)). They resemble no real person or event, and the demo shows that the pipeline works (seed, Gateway, signals, ranking, cache), not how good real recommendations are.

## What is and is not verified

| Claim | State |
| --- | --- |
| Unit, integration and contract tests of every layer, the live stack without a model (smoke, faults, correlation), the React client tests | Verified, with the numbers in the task table below |
| CI as a local simulation (14 steps, and the `recommendations` job commands) | Simulated locally only |
| CI on GitHub | PENDING: not run, run link PENDING |
| Task 2.1, the spike with a real embedding model (Ollama `embeddinggemma`) | PENDING the user's approval to mount the `ollama` volume; not run |
| Semantic ranking quality (the `dense` signal with a real model) | NOT verified: every live run used `EMBEDDING_PROVIDER=disabled`, or a throwaway stub provider (below) |
| A `HIT` on a recommendation list (`X-Recommendations-Cache: HIT`) | Observed only with a throwaway stub embedding provider, NOT Ollama. Without a model it cannot happen: a degraded list is never cached |
| Task 8.4, browser UAT (Chromium) and the Recommendations OpenAPI check | PENDING |
| Task 9.3, the orq-lite `critic` and `qa` reviews on the PR head | PENDING (they need the PR) |
| Task 9.4, the Spanish demo guide verified command by command on a fresh stack | PENDING (guide verification in progress; its evidence file is not part of this index yet) |
| Production cutover | Still NO-GO, as before this change |

## How to read this folder

- One file per task or group of tasks, named after the task id: `1.3-scaffold.md`, `4-ranking-domain.md`, `7.4-smoke.md`, ... Each has the commands run and their real output. Failing runs (RED) are kept next to the passing ones (GREEN).
- Task ids are those of [`tasks.md`](../../../openspec/changes/stage-ii-recommendations-cache/tasks.md); design decisions (D1 to D14) are in [`design.md`](../../../openspec/changes/stage-ii-recommendations-cache/design.md) and the binding scenarios in the specs under `openspec/changes/stage-ii-recommendations-cache/specs/`.
- Decision records: [ADR-0015, caching strategy by type of data](../../ADR-0015-caching-strategy.md) and [ADR-0016, hybrid content-based recommender and embedding providers](../../ADR-0016-hybrid-recommender.md). Both still say `Status: Proposed`; the change to Accepted is part of the delivery task 9.5.
- Test counts depend on what the environment offered. "with PG" means a disposable PostgreSQL (pgvector) was available through `TEST_POSTGRES_URL`; "with Redis" means `TEST_REDIS_URL`. Skipped tests are the ones that need them and are counted as skipped, not as passed.

## Method

1. **OpenSpec first.** Proposal, specs (the scenarios are the acceptance criteria), design (decisions D1 to D14) and tasks were written before the code. Where design and specs disagreed, the specs won. Two spec/design changes were made on purpose while implementing, both visible in the git history: the near-duplicate scenario of the MMR diversity requirement was reworded and a "weakly relevant event" scenario added (see [4-ranking-domain.md](4-ranking-domain.md), fix round 2), and the `caching-policy` spec was amended so that degraded recommendation lists are never cached (commit `753162f`; the consequence for the smoke is Decision 3 of [7.4-smoke.md](7.4-smoke.md)).
2. **Subagent-driven development.** The tasks were grouped into work units. Each unit was built by one implementer agent working on its own commits, then checked by an independent reviewer agent against the spec scenarios and the code quality. A review that found problems produced a fix round, which was re-reviewed, until the reviewer approved. The review reports are working notes and are not part of this folder; the fix rounds they caused are recorded in the evidence files: [4-ranking-domain.md](4-ranking-domain.md) (three rounds), [5.2-pg-store.md](5.2-pg-store.md), [7.1-7.2-compose.md](7.1-7.2-compose.md), [7.4-smoke.md](7.4-smoke.md) and [8.1-8.3-react.md](8.1-8.3-react.md) (one round each). The AI-agent reviews of the delivered PR (task 9.3) are separate and PENDING.
3. **TDD.** The tests were written first. The RED output (failing before the code) and the GREEN output are in each evidence file. Several files add mutation checks: a defect is introduced on purpose and the tests must fail ([2.2](2.2-embedding-port.md), [3](3-ticketing-signals.md), [4](4-ranking-domain.md), [5.2](5.2-pg-store.md), [6.1](6.1-events-cache-headers.md), [7.3](7.3-demo-seed.md)).
4. **Live runs on a disposable Compose project.** The stack runs as the project `h5-gateway-uat` (the CI project name is `h5-gateway-ci`), always with `down --remove-orphans` and never with `-v`, so no volume of any other project is touched. Databases are tmpfs. The `ollama` volume was never mounted and no Ollama container was started in any run.
5. **Process-only secrets.** Every secret of the live runs (`H3_INTERNAL_TOKEN`, `H4_SALES_TOKEN`, `H5_SIGNALS_TOKEN`, `H3_TEST_PASSWORD`, `DEMO_SEED_PASSWORD`) was generated inside the single process that ran the stack and was never written to a file or printed. The folder is checked for secrets at the end of this file.

## Results by task

Command classes: **pytest** = `pytest -q -rs` in the service directory (Python 3.12 virtualenv); **lint** = `ruff check .` and `mypy`; **live** = Compose project `h5-gateway-uat`, Gateway on host port 8091; **vitest** = `npx vitest run` in `frontend/`.

| Task | Evidence | Command class | Real result |
| --- | --- | --- | --- |
| 1.1, 1.2 | [ADR-0015](../../ADR-0015-caching-strategy.md), [ADR-0016](../../ADR-0016-hybrid-recommender.md) | documents | Written; no run. ADR status still Proposed |
| 1.3 | [1.3-scaffold.md](1.3-scaffold.md) | pytest, lint, `docker build` and `docker run` | RED: 1 failed, 3 passed (architecture test). GREEN: ruff clean, `9 passed` on the host and in the image; `/health` answered from the container |
| 1.4 | [1.4-migration.md](1.4-migration.md) | pytest with PG; `alembic upgrade/downgrade` | RED: `No 'script_location' key`. GREEN: migration tests `6 passed` with PG, 9 passed and 6 skipped without; upgrade creates the `vector` extension and both tables, downgrade removes them |
| 2.1 | none | spike with Ollama | PENDING the user's approval of the `ollama` volume; not run |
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
| 7.1, 7.2 | [7.1-7.2-compose.md](7.1-7.2-compose.md) | `docker compose config`; live | Live without Ollama: 9 services healthy plus the Gateway (no healthcheck), `nginx -t` OK inside the Gateway, schema and `vector` extension present. The Ollama overlays were verified with `config` only |
| 7.3 | [7.3-demo-seed.md](7.3-demo-seed.md) | pytest; live seed | Suite `606 passed, 32 skipped`. Seed: `users created 7`, `organizers promoted 3`, `events created 24`, `purchases placed 10`; the second run is a no-op (`users created 0, existing 7`, `events created 0, existing 24`, `purchases placed 0, already recorded 10`) |
| 7.4 | [7.4-smoke.md](7.4-smoke.md) | live, `h5-recommendations-smoke` | No model: `PASS: all 48 Stage II recommendation and cache checks`, exit 0, `H5_RECOMMENDATIONS_HIT_OBSERVED=false`. With a throwaway stub provider (mode `ok`): `all 50 ... checks`, exit 0, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`. Negative runs fail as expected (pinning `ok` without a model: exit 1; refused environments: exit 2). The with-Ollama run is owed |
| 7.5 | [7.5-faults.md](7.5-faults.md) | live, `scripts/verify_stage_ii_faults.py` from the host | `PASS: all 26 Stage II fault-injection checks`, exit 0, on two separate fresh stacks. A SIGTERM during the Redis outage restarted Redis (`redis state after: running healthy`) and the script exited 1. Refusals exit 2. Unit tests of the script: `Ran 32 tests ... OK` |
| 7.6 | [7.6-correlation.md](7.6-correlation.md) | live, `scripts/verify_h5_correlation.py` | The recommendation request ID is found in the logs of five processes (Gateway, Recommendations, Identity, Events, Ticketing): exit 0 on a cold catalog copy; exit 1 with a clear message when the warm copy means Events is never called, and on the two negative controls. 17 new unit tests; all `scripts/` tests `Ran 80 tests ... OK` |
| 7.7 | [7.7-ci.md](7.7-ci.md) | local simulation of `ci.yml` | `recommendations` job commands: ruff clean, mypy `no issues found in 61 source files`, `697 passed` with PG and Redis and nothing skipped, `0001_recommendations (head)`. The 14 steps of the extended `h5-gateway-stage-i` job ran live, all `exit=0`. Not run on GitHub: run link PENDING |
| 8.1 to 8.3 | [8.1-8.3-react.md](8.1-8.3-react.md) | vitest, `tsc`, `eslint`, `vite build` | `67 passed` in 9 test files after one fix round (64 before it); `tsc`, `eslint` and `vite build` clean. Components render on the server: effects and real DOM focus are left to 8.4 |
| 8.4 | none | browser UAT | PENDING |
| 9.1 | this file | grep and link check | See the last section |
| 9.2, 9.3 | none | PR, CI, AI-agent reviews | PENDING (need the PR) |
| 9.4 | `9.4-guide-run.md` (expected, not part of this index yet) | guide verified on a fresh stack | PENDING (guide verification in progress) |
| 9.5 | none | delivery document | PENDING |

## Cache header transcript

Real lines, copied from the evidence files named in each block. The first three blocks come from live runs of the stack; the fourth from the stub-upstream run of 6.3. Header names are shown as each tool printed them.

**Gateway to Events (public catalog, anonymous).** Live stack, [7.1-7.2-compose.md](7.1-7.2-compose.md):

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

**Fault injection, live**, [7.5-faults.md](7.5-faults.md) (the response body summary that follows `Vary` on each line is omitted here):

```
[prime] GET /api/v1/events?limit=61 -> 200 X-Cache-Status=MISS X-Recommendations-Cache=<absent> Cache-Control=public, max-age=10, s-maxage=30 ETag="5ae5801cb1c7a08fb1c7361f15c7ca5f" Vary=<absent>
[redis down #1] GET /api/v1/me/recommendations -> 200 X-Cache-Status=<absent> X-Recommendations-Cache=BYPASS Cache-Control=private, no-cache ETag="5b671275b2bc1f6f7fc06ad30fcf0649" Vary=Authorization
[redis back] GET /api/v1/me/recommendations -> 200 X-Cache-Status=<absent> X-Recommendations-Cache=MISS Cache-Control=private, no-cache ETag="5b671275b2bc1f6f7fc06ad30fcf0649" Vary=Authorization
[events down] GET /api/v1/events?limit=61 -> 200 X-Cache-Status=STALE X-Recommendations-Cache=<absent> Cache-Control=public, max-age=10, s-maxage=30 ETag="5ae5801cb1c7a08fb1c7361f15c7ca5f" Vary=<absent>
[events down, no copy] GET /api/v1/me/recommendations -> 503 X-Cache-Status=<absent> X-Recommendations-Cache=<absent> Cache-Control=no-store ETag=<absent> Vary=<absent>
[events back] GET /api/v1/events?limit=61 -> 200 X-Cache-Status=REVALIDATED X-Recommendations-Cache=<absent> Cache-Control=public, max-age=10, s-maxage=30 ETag="5ae5801cb1c7a08fb1c7361f15c7ca5f" Vary=<absent>
```

**Smoke assertions, live**, [7.4-smoke.md](7.4-smoke.md). The `304` and the `HIT` of a recommendation list are recorded only as the smoke's own check lines (there is no raw header dump of them in this folder; the 304 route behaviour is also covered by the HTTP tests of [5.4](5.4-http-routes.md) and [6.1](6.1-events-cache-headers.md)). The `HIT` line comes from the run with the throwaway stub provider, not from Ollama:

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

**Gateway against a stub upstream**, [6.3-gateway.md](6.3-gateway.md) (a stub that answers `Cache-Control: public, max-age=10, s-maxage=2`; it is not the real Events service):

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

Every live run of this folder used `EMBEDDING_PROVIDER=disabled`, so the `semantic` signal is `disabled`, the response is `degraded: true` and the strategy is lexical plus popularity (hybrid for customers with purchases, popularity for a cold start). With this in mind:

- The lexical and popularity rankings, the exclusion of already purchased events, the reasons, the cache keys and invalidation, the Redis and Events fault handling, the correlation of the request ID and the React client are verified.
- The dense (embedding) ranking is verified only with fixed vectors (unit tests, NumPy against SQL on pgvector) and with the throwaway stub provider (a 40-line OpenAI-compatible server that hashes words into 768 dimensions, kept outside the repository). It is NOT verified with a real model. The stub is not reproducible from the repository, and its run says nothing about the quality of `embeddinggemma`.
- The recommendation list `HIT` was observed in run 2 of the 7.4 smoke with that stub only. With Ollama the smoke has to be run once more with `H5_EXPECT_SEMANTIC=ok`; the smoke prints `H5_RECOMMENDATIONS_HIT_OBSERVED=true` only if a `HIT` was seen, and a pinned `ok` run cannot pass without one.
- Task 2.1 (the spike: embed 8 to 10 Spanish event texts and two preference queries with a real model, and record the result) and task 7.2's live reindex with Ollama are PENDING the user's approval to mount the `ollama` volume read-only. Until then the model choice (`embeddinggemma:300m`, ADR-0016) is a documented default, not a measured one.

## Known limits and caveats

- **Scaling.** Ticketing indexes `orders.customer_id` and `orders.event_id`, but there is no index on `orders.created_at`; the popularity query filters on it over a time window (`orders.created_at >= since`, in `services/ticketing/ticketing_service/purchase_signals_persistence.py`; see [3-ticketing-signals.md](3-ticketing-signals.md)). Fine for the demo size, a scan on a large table. The Recommendations service also reads up to 500 candidate vectors per uncached request.
- **Alembic `env.py`.** `services/recommendations/alembic/env.py` prefers a URL injected through `config.attributes["url"]` (the tests use it) and falls back to the settings; the Ticketing `env.py` reads only the settings. The difference is intentional but worth knowing.
- **Degraded lists are never cached.** Only a complete list (every signal `ok`) is stored. This amended the `caching-policy` spec during the change; it is why, without a model, a repeated request is a `MISS`, never a `HIT`.
- **The stub provider is not reproducible.** See above: it lives outside the repository.
- **Weights and popularity dominance.** The RRF weights `1.0 / 0.7 / 0.3` (dense, lexical, popularity, design D4) are starting values. In the live seed the personas' own purchases are the only sales in the stack, so another persona's best seller appears in each persona's top 3 as a `popular` item next to the items that match their own theme ([7.3-demo-seed.md](7.3-demo-seed.md), "Recommendations through the Gateway"). This is a calibration observation, not a defect of the contract; the offline evaluation of task 10.1 (optional) is the place to tune it and has not been written.
- **Privacy of preference text.** Preference text is kept out of store errors (see [5.2-pg-store.md](5.2-pg-store.md), fix round 1) and out of cache keys ([5.5-reindex.md](5.5-reindex.md), item 5). The local variables of a failing frame could still hold it if an error tracker captured locals; none is configured in this change.
- **CI.** The new and extended CI jobs have been simulated locally only. The first GitHub run may show differences listed in [7.7-ci.md](7.7-ci.md), "What was only locally simulated, or not run at all" (for example the runner's Python version and the Chromium UAT on a stack that the smoke has already seeded).

## Deferred minors

Items the reviews found and the team consciously left for a hygiene pass or a later stage; none breaks a spec scenario.

- **Gateway contract check:** it can be evaded in a few ways (an `include`, quoted directive names, `proxy_store`/`fastcgi_cache`, nested location attribution); harden if time.
- **Events:** the OpenAPI does not advertise `304`; `NO_STORE` is defined twice; no test for the catalog ETag changing when an event starts.
- **Recommendations:** the vector dimension `768` is repeated in three places (add a drift test or share one constant); a corrupt non-UTF-8 cache value is reported as `BYPASS`, not as a miss; the exception `PreferencesUnavailable` is not picklable; two tests depend on `REDIS_URL` not being exported in the shell.
- **Smoke and faults:** the smoke checks the `403` only for an `event_owner`, not for an administrator; the smoke service has no Compose profile; `__pycache__` is copied into the image (no `.dockerignore`, pre-existing); `StopGuard.restore()` in the fault script handles `FaultError` but not every subprocess or OS error; the correlation check matches the log field by substring.
- **React:** a mixed-language 422 message; focus loss when a card is unmounted or the textarea is disabled; the over-limit message styling; the 401 banner and the mount effects need the browser UAT (8.4).
- **Evidence wording:** a few counts and phrases in the evidence files are queued for correction (for example `7.3-demo-seed.md` says 17 dataset tests where the suite has 18).

## Verification of this README

### Secrets scan

Command, run from this folder on 2026-12-13 over every file including this README (the patterns are written with a bracket around one letter so that this README does not match its own patterns):

```
grep -rEin 'passw[o]rd=|toke[n]=|secre[t]=|api[_-]?ke[y]|bearer [a-z0-9]|ey[J]|[0-9a-f]{64}' . | cut -d: -f1,2 | sort -V
```

Real output (file and line of each match; 19 matches, none is a secret):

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
7.1-7.2-compose.md:364
7.3-demo-seed.md:58
7.4-smoke.md:24
7.4-smoke.md:117
7.4-smoke.md:174
7.4-smoke.md:373
7.4-smoke.md:447
README.md:136
```

Every match was read and is harmless:

- `1.4-migration.md:10`, `3-ticketing-signals.md:24`, `5.2-pg-store.md:26`: a `docker run` for a disposable PostgreSQL whose password is the placeholder `<throwaway>`, not a value.
- `2.2-embedding-port.md:9` and `:54`: the name of the setting that holds the embedding provider's credential and the name of a test that mentions it; no value.
- `5.1-adapters.md:25` and `:60`, `5.4-http-routes.md:99`, `6.3-gateway.md:65`, `7.3-demo-seed.md:58`, `7.4-smoke.md:117`, `:174`, `:373`, `:447` and `README.md:136`: the word for the authentication scheme, in prose or in a check label ("401 with a ... challenge"); the pattern matches that word followed by a space and a letter.
- `6.3-gateway.md:72`: an `Authorization` header of the form scheme plus the dummy word `test-token`, which a stub upstream saw; a fixed dummy word used in the test, not a credential.
- `7.1-7.2-compose.md:13`: an environment assignment whose right side is a reference to a process variable (no value). `:364`: an `export` of the signals-token variable with the placeholder `<that value>`.
- `7.4-smoke.md:24`: a call signature in prose whose password argument is the literal ellipsis.

No match is a token, password, API key, JWT (`ey` plus `J`) or 64-character hexadecimal string. The folder holds 32-character hexadecimal request and trace IDs and ETags, which are not secrets. The evidence files state that the live-run secrets were generated per process and never written down. The scan covers the files that exist today; any evidence file added later (for example for task 9.4) has to be scanned again.

### Relative links

A small script resolved every relative Markdown link of this README against the file system:

```
python3 -I check_links.py README.md
relative links: 52, resolved: 52, missing: 0, external or anchor skipped: 0
```

The `9.4` evidence file is deliberately not linked above (it does not exist yet); the links to the pending PR and CI run are text lines, not links.
