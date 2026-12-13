# Stage II QA review (orq-lite qa role): PR #117, recommendations and cache

- **Reviewer:** AI agent (Claude Opus 5.5) acting in the orq-lite `qa` role (`examples/governed-pack/pack-v6/prompts/qa.md` of `collectiveai-team/orquesta-lite`), requested by the team on 2026-12-13. Not a human team member. I did not see the `critic` review, the authoring session's notes, or any earlier review of this change.
- **Date:** 2026-12-13
- **Reviewed revision:** PR #117 head `4182dd3c9ca1e373adca81cf579d5ea0978b70a6` (tree `860d407f529f0562e85a2e4f9a4a794cc1201542`), base `main`, Stage II commits `9189037..4182dd3`. I worked from a `git archive` snapshot. All 760 blobs matched the commit (0 mismatches). The SHA-256 of the `git ls-tree -r` listing is `8794202e87a5da99787ef654efe764ac8d49ddcfa1935d1f1e31e85407e8ab02` (`lstree.txt`). The images I tested had the same IDs as images rebuilt from a second verified snapshot, and the Gateway configuration inside the container matched the snapshot byte for byte (`step04b-provenance.log`).
- **Scope:** behavior against the 7 delta specs of `openspec/changes/stage-ii-recommendations-cache/`, the demo guide `docs/ETAPA-II-DEMO-GUIA.md`, and ADR-0015/0016. I treated the author's evidence folder, `ENTREGA-ETAPA-II.md`, the ticks in `tasks.md` and the PR text as claims to check, not as proof.
- **Artifacts:** `qa-artifacts/` next to this report, cited by file name below. My own scripts are in `qa-artifacts/qa-tools/`.

## How I ran it

- **Stack:** Compose project `h5-gateway-uat` with the guide's three files, Gateway on `127.0.0.1:8091`. Legacy did not run.
- **Secrets:** `H3_INTERNAL_TOKEN`, `H4_SALES_TOKEN`, `H5_SIGNALS_TOKEN` (`openssl rand -hex 32`), `H3_TEST_PASSWORD` (hex 12) and `DEMO_SEED_PASSWORD` (hex 16). They existed only in the memory of one driver process (`qa-tools/driver.sh`), which ran every command. I did not read or write `~/.h5-demo.env`. A final scan found none of the five values in any artifact, script or container log (`secret-scan.log`).
- **Two phases:**
  - **No model** (`EMBEDDING_PROVIDER=disabled`): guide sections 4 to 9, then my own probes, then the browser.
  - **Real model:** the `docker-compose.h5-ollama.yml` overlay on CPU, with the `ollama` volume mounted read-only (`H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro`). Nothing was pulled. `docker inspect` shows the mount with `RW=false`.
- **Browser:** Playwright 1.62.0 with Chromium 151 headless shell, against Vite on `127.0.0.1:5183`, proxied to the H5 Gateway. Before testing I checked that 5183 reached the H5 Gateway: `server: nginx`, and `/api/v1/route-not-extracted` returned the H5 503 body.
- **Deviations from the guide and from CI.** Each one was needed on this machine and none changes product code:
  1. The guide writes `/tmp/h5-rec.*`. I used a scratch path instead (`guide/sections-6-8.sh` is the exact script I ran).
  2. Section 2 (the secrets file) was replaced by the in-memory driver described above.
  3. Vite ran on 5183, not 5173.
  4. CI pins Playwright 1.56. I used 1.62 because only its Chromium build was already installed, so nothing was downloaded.
  5. With a 34-event catalog under heavy CPU load, the model phase's warm-up needed `EMBEDDING_TIMEOUT_SECONDS=60` on the `reindex` call. See F-QA-04.
- **Environment incidents:**
  - The scratch directory was shared with other concurrent sessions. At 13:13 another process deleted my first snapshot, in the middle of the browser UAT. I re-extracted and re-verified it, proved that the running images were built from pristine sources (identical image IDs), and re-ran everything that read the snapshot: the smokes, the correlation, the fault script, the browser UAT and the frontend checks.
  - From 13:24 on, another session's container (`u29-ollama`, not mine and not touched) kept 12 CPU cores busy (load 12 to 16). That load slowed my CPU Ollama.

## Runs performed

| # | Step | Command (abridged) | Exit | Key observed output |
|---|------|--------------------|------|---------------------|
| 1 | Build | `dc build h3-identity h3-events h4-ticketing h5-recommendations h5-recommendations-smoke h5-gateway-smoke` | 0 | 6 images (`step04-build.log`). A rebuild from the second snapshot gave the same IDs (`step04b-provenance.log`). |
| 2 | Bring-up (guide §4) | DBs and Redis `up --wait`; 3 × `alembic upgrade head`; 2 seeds; services and Gateway `up --wait` | 0 | `{"status":"ok","mode":"three-service-preview"}`; all 10 containers `Healthy` in `up --wait`; `0001_recommendations (head)` (`step04-up.log`). |
| 3 | Demo seed ×2, reindex without a model (§5) | `python -m demo.seed …`; `python -m recommendations_service.reindex` | 0 / 0 / 1 | `users created 7 … events created 24 … purchases placed 10`; repeat: `created 0, existing 7 … already recorded 10`; reindex `provider is disabled`, exit 1 as documented (`step05-*`). |
| 4 | Guide §6 to §8.5, literally | `guide/sections-6-8.sh` | 0 | The four lists, the exclusion of a bought event, `matches_preferences` after a save, 304, catalog `MISS`/`HIT`/`BYPASS`, `STALE` then `REVALIDATED`, Redis `BYPASS` (same ETag before and after), internal routes 404. Every line matches the guide's "Salida observada" apart from ETags (`step06-08-guide.log`). |
| 5 | Stage I and Stage II smokes (§9.1) | `dc run --rm --no-deps h5-gateway-smoke`; `H5_TRACE_COLD_WAIT_SECONDS=61 … h5-recommendations-smoke` | 0 / 0 | 8 Stage I PASS lines; `PASS: all 48 Stage II recommendation and cache checks`, `HIT_OBSERVED=false` (expected without a model) (`h5-smoke.log`, `h5-recs-smoke.log`). |
| 6 | Correlation (§9.2) | `python3 scripts/verify_h5_correlation.py h5-gateway-uat …` | 0 | `PASS: H5 recommendation request correlated across five process logs` and the four-log publication and purchase checks (`step09-smoke-correlation.log`). |
| 7 | Fault injection (§9.3) | `H5_DISPOSABLE_UAT=yes python3 scripts/verify_stage_ii_faults.py` | 0 | `PASS: all 26 Stage II fault-injection checks`, with everything restored (`step09-faults.log`). |
| 8 | Steps 5 to 7 again from the re-verified snapshot | same | 1 / 0 / 0 / 0 | Stage II 48/48, correlation PASS, faults 26/26 (`step09-rerun-summary.log`). The Stage I smoke failed at `assert mine["total"] == 1`: it is not idempotent on a stack that already ran it. That is pre-existing Stage I behavior, not Stage II. |
| 9 | My API probes, part 1 | `qa-tools/qa_probe1.py` | 1 | 76 of 77 PASS. The one FAIL is F-QA-01 (`qa-probe1.log`, `qa_probe1-*.json`). |
| 10 | Identity header matrix | `qa-tools/qa_auth_headers.py` | 0 | Only `POST /auth/login` sends `no-store` (`qa-auth-headers.log`). |
| 11 | My probes, part 2: time and faults | `qa-tools/qa_probe2.py` | 0 | 13/13: unpublished event gone after ≥60 s; started event gone; Identity paused gives 503; Ticketing paused gives a degraded 200; signals flag off gives 404 and a degraded 200, then restored (`qa-probe2.log`). |
| 12 | Frontend checks | `npm install --no-audit --no-fund --no-package-lock`; `npx vitest run`; `npx tsc -b`; `npx eslint .` | 0 ×4 | `Tests 67 passed (67)`; tsc and eslint print nothing (`vitest.log`, `tsc.log`, `eslint.log`). |
| 13 | CI browser UAT | `H5_DISPOSABLE_BROWSER_UAT=yes H5_UAT_BASE=http://127.0.0.1:5183 python scripts/h5_react_browser_uat.py` | 0 | Every PASS line, including carousel, keyboard, focus ring, Enter and Space, `Vary`, ETag revalidation after a save, 501-character block, owner and admin with no carousel, and session expiry on load and on save (`step10-browser-uat.log`, `h5-browser/*.png`). |
| 14 | My exploratory browser checks | `qa-tools/qa_browser.py`, `qa_browser_prefs.py`, `qa_overflow*.py` | 1 / 0 / 0 | 10 PASS, 2 FAIL (BR-16 is F-QA-02, BR-15 is F-QA-03). The first script stopped on a re-login problem in my harness after BR-8; the preference checks re-ran as `qa_browser_prefs.py`, 8/8 (`qa-browser*.log`, `qa-overflow*.log`, `qa-browser/*.png`). |
| 15 | Unit tests in the built image | `docker run --rm --network none h5-gateway-uat-h5-recommendations sh -c 'pytest -q -rs; ruff check .; mypy recommendations_service'` | 0 | `665 passed, 32 skipped` (PostgreSQL and Redis integration tests skip without URLs); ruff `All checks passed!`; mypy `no issues found in 32 source files` (`recommendations-unit-tests.log`). |
| 16 | Script checks | `python3.12 scripts/h5_gateway_contract_check.py`; `python3.12 -m unittest discover -s scripts -p 'test_*.py'` | 0 / 0 | `PASS: H5 preview routing declaration…`; `Ran 110 tests … OK` (`scripts-unit-tests.log`; the first run did not capture stderr, so I re-ran it with stderr captured and appended the summary). |
| 17 | Ollama overlay, CPU, volume read-only (§10) | `F+=(-f docker-compose.h5-ollama.yml)`; `dc config -q` (also with the GPU file, config only); `dc up -d --wait h5-ollama h5-recommendations h5-gateway`; `ollama list`; `reindex` ×2 | 0 / 0 / 1 / 1 | `embeddinggemma:300m` listed; mount `RW=false`. Both `reindex` runs: `events seen: 34 … embedded: 0, failed: 34` (`timeout`). See F-QA-04 (`step-m1-ollama-up.log`). |
| 18 | Embedding latency under load | batch POSTs to `h5-ollama /v1/embeddings` | 0 | batch 1: 0.4 s; 8: 1.6 s; 24: 4.4 s; 34: 3.9 s; 64: 6.9 s (`embed-latency-cpu-contended.log`). Personalized requests took 3.1 s and were degraded every time (`qa-latency-cpu-contended.log`). |
| 19 | Reindex with a longer timeout | `dc exec -T -e EMBEDDING_TIMEOUT_SECONDS=60 h5-recommendations python -m recommendations_service.reindex`, then the default | 0 / 0 | `embedded: 34, failed: 0` in 6.7 s; second run `already stored: 34, embedded: 0`; 34 vectors of 768 dimensions in `event_embeddings` (`step-m2-reindex.log`). |
| 20 | Smoke with the model | `H5_EXPECT_SEMANTIC=ok H5_TRACE_COLD_WAIT_SECONDS=61 … h5-recommendations-smoke` | 0 | `H5_RECOMMENDATIONS_SEMANTIC_MODE=ok degraded=false`, `HIT_OBSERVED=true`, `PASS: all 50 …` (`h5-recs-smoke-ollama.log`). The trace ID appears with a duration in the Gateway, Recommendations, Identity, Events and Ticketing logs (`step-m3-correlation-ollama.log`). |
| 21 | My probes with the model, parts 3 and 4 | `qa-tools/qa_probe3.py`, `qa_probe4.py` | 0 / 0 | Part 3: 14 of 16 PASS. Its 2 FAILs were my own wrong expectation (see Limitations), and part 4 re-ran that scenario correctly, 5/5 PASS (`qa-probe3.log`, `qa-probe4.log`). |
| 22 | Browser with the model | `qa-tools/qa_browser_model.py` | 0 | Not degraded, no degraded notice, cards in API order, no JS errors (`qa-browser-model.log`, `qa-browser/brm1-carousel-model-on.png`). |
| 23 | Shutdown (§11) | `dc down --remove-orphans` with the same `F` | 0 | 0 containers and 0 networks left in the project; the external `ollama` volume still exists (`step11-down.log`). Vite and the driver were stopped by PID. Ports 8091 and 5183 are free. |

I did not re-run CI. I read run `49130394805` on `4182dd3` with `gh`: 13 of 13 jobs `pass`, including `recommendations` and `h5-gateway-stage-i`.

## Acceptance scenarios, one by one

PASS means I observed it myself on the stack or in the browser. "Not run live" means I did not build the precondition end to end. The 665 unit tests I ran (step 15) do include the ranking tests, but those are the author's tests, so I mark the scenario as not run live and do not count it as a PASS.

### caching-policy (20)

| Scenario | Result | Evidence |
|---|---|---|
| First read | PASS | Catalog `public, max-age=10, s-maxage=30` with an ETag (guide §8.1, `CA-3`). |
| Revalidation without changes | PASS | Detail 304 on a matching ETag (§8.1); catalog 304 with an empty body (`CA-2b`). |
| Revalidation after a change | PASS | A new event was published; revalidating with the old ETag returned 200, a new ETag and total 30→31 (`CA-3`). |
| Missing or draft event | PASS | 404 with `no-store` for a random id, for a draft, and for a draft read with the owner's bearer (`CA-4a/b/c`). |
| Repeated anonymous read | PASS | `MISS` then `HIT`; the Events log has exactly 1 line for that key (`CA-5`); an anonymous `HEAD` is also a `HIT` (`CA-5b`). |
| Authenticated read | PASS | `BYPASS`, and the next anonymous read is a `MISS`, so nothing was stored (`CA-6`); `HEAD` with a bearer is `BYPASS` (`CA-6b`). |
| Routes outside the public event reads | PASS | No `X-Cache-Status` on inventory, `/me/tickets`, `/auth/me`, `/me/recommendations`, `/me/preferences`, login or `POST /orders` (`CA-7-*`). The smoke saw 23 `/me/*` responses and none was a HIT. |
| Events stops after a read | PASS | 200 `STALE`, then `REVALIDATED` (§8.3); fault script. |
| Recommendations are private | PASS | `private, no-cache`, an ETag and `Vary: Authorization` (`CA-8`). |
| Recommendations revalidated without changes | PASS | 304 with no body on both a MISS list (`CA-9`) and a HIT list (`CA-9b`). |
| Inventory stays uncached | PASS | `no-store` (`CA-7-inventory`). |
| *Requirement text: "… preference and **authentication** responses SHALL carry `Cache-Control: no-store`"* | **FAIL** | `/auth/me`, `/auth/register`, `/auth/logout`, Identity's 401s and the admin role `PATCH` send no `Cache-Control` at all. See **F-QA-01**. |
| Unpublished event still shown from cache | PASS | The smoke showed the Gateway `HIT` for the unpublished event, then a 403 on purchase and no ticket. |
| Revoked session | PASS | The smoke got 401 after logout; the CI UAT showed the expired-session banner. |
| Catalog copy expires | PASS | The `rec:v1:catalog` TTL was ≤60 s (`CA-10`: 59 s). The cold-wait correlation reached Events. New events appeared after 61 s (`ER-L1`, `ER-T0`). |
| Same preference text | PASS | Two customers with the same text: the Ollama log shows +1 and then +0 `POST /v1/embeddings` (`CA-12`). |
| Repeated request | PASS | `MISS`, then `HIT`, not degraded (`CA-11`), with the model on. |
| Degraded list is not cached | PASS | Repeated `MISS` without a model (§7.3), with Ticketing paused (`ER-D2c`), and with the provider paused (`CA-14b`). |
| Request after a purchase | PASS | `HIT`, then a purchase, then `MISS`, and the bought event is excluded (`CA-13`). |
| Request after the cached list expires | PASS | `MISS`, `HIT`, then after 122 s `MISS` (`CA-15`). |
| Cache server down | PASS | Redis stopped: 200 `BYPASS`. Redis back with an empty cache: `MISS` with the same items and the same ETag, both without the model (§8.4) and with it (`CA-16`). |

### customer-preferences (9)

| Scenario | Result | Evidence |
|---|---|---|
| No preferences yet | PASS | `{"text":"","updated_at":null}`, `no-store` (`CP-1`). |
| Save and read back | PASS | Same text and the same `updated_at` (`CP-2`). Boundaries: 500 accented characters (565 UTF-8 bytes) read back identical; 500 emoji accepted, 501 emoji rejected with 422; NUL, a non-string and malformed JSON all give 422, never 500 (`CP-X1..X7`). |
| Text too long | PASS | 501 characters gives 422, `no-store`, the text is not echoed, and the stored text and time are unchanged (`CP-3`, `CP-3b`). |
| Account without the customer role | PASS | GET and PUT give 403 for an event owner and for an administrator (`CP-4-*`). I did not inspect the database for "stores nothing"; the 403 path never reaches the store. |
| Missing or rejected bearer | PASS | 401 with `WWW-Authenticate: Bearer` on GET and PUT (`CP-5-*`). |
| Preferences change after a cached response | PASS | `HIT`, then a save, then `MISS` computed from the new preference (the monologue night now 5th, above the opera), then `HIT` (`CP-6`). |
| Responses are not stored by caches | PASS | `no-store` on GET and PUT (`CP-PRIV-1a/b`). |
| Logs omit the text | PASS | The Gateway and Recommendations lines have method, path, status, duration and id, and the marker text is absent from all five service logs (`CP-PRIV-2/2b`). Redis keys and values do not contain it either (`CP-PRIV-3b`, with the model on: 10 keys including list and query vectors). |
| External embedding provider | Not run live | I did not capture provider request bodies. The adapter posts only `{"model", "input"}` (`adapters/embedding.py:86-89`), and the author's MockTransport tests are in the 665 that passed. |

### event-recommendations (20)

| Scenario | Result | Evidence |
|---|---|---|
| Customer receives recommendations | PASS | 10 items, each checked against the published catalog and with a start in the future (`ER-1`); `limit=20` gives at most 20 and `limit=1` gives 1. |
| Limit above the maximum | PASS | `limit` = 50, 21, 0, -1, `abc` and `1.5` all give 422 `no-store`, with no Identity or Ticketing log line ("computes nothing") (`ER-2-*`). |
| Account without the customer role | PASS | 403 for an event owner and for an administrator, with no signal call (`ER-3-*`). |
| Missing or rejected bearer | PASS | 401 plus `WWW-Authenticate: Bearer` for a missing, rejected, malformed or Basic credential (`ER-4-*`). |
| Identity unavailable | PASS | Identity paused (a real timeout): 503 `no-store` after 2.0 s, no items (`ER-5`); preferences also give 503 (`CP-IDT`). |
| Event bought moments earlier | PASS | `ER-B1`, `CA-13`, guide §7.2, smoke. |
| Event already started | PASS | Without the model, an event recommended before its start was gone 3 s after it (`ER-B2`). With the model, the event sat in a `HIT` list; 90 s later (list TTL 120 s) the next response was a `MISS` without it (`ER-T2`, `ER-B2c`). |
| Event unpublished | PASS | Still listed right after unpublishing (allowed), gone 92 s later (`ER-T0`, `ER-B3`). |
| History drives semantic similarity | PASS | With the model on, after buying "noche de jazz con saxofón", the blues festival (no word shared) ranked 4th and the football match 6th (`ER-S1`; positions are 1-based here, the logs print 0-based indexes). |
| Exact names drive lexical similarity | PASS | Semantic disabled. Of two twin events, the one at "Teatro Colón" ranked 2nd and the one elsewhere 7th (`ER-L1`). |
| Preferences drive similarity without history | PASS | Lexical: comedy 1st, opera absent (`ER-P1`). Semantic with no word shared: "stand-up comedy" put the monologue night 9th and left the opera out of 20 (`ER-S2`). |
| New customer (cold start) | PASS | `popularity` strategy; ordered by tickets sold (I read them from the internal signals route), with ties by earliest start: (5), (2, 2), (1 ×8), (0 ×9) (`ER-C1`). |
| Near-duplicate events | Not run live | Diversity was not built on the stack. The `test_ranking.py` MMR scenarios are in the 665 that passed. |
| Weakly relevant event does not displace a strong one | Not run live | Same as above. |
| Reason names the purchased event | PASS | All 10 `similar_to_purchase` reasons name an event the customer bought (checked against Ticketing's purchases signal) (`ER-R1`). |
| Reason for a cold start | PASS (per item) | Every item with sales says `popular` (`ER-R2`). I did not build the precondition "every upcoming event has sales". |
| Reason when nothing has sold | PASS (per item) | Every unsold item says only `starting_soon`, never `popular` (`ER-R2`). I did not build the precondition "no event has sales". |
| Embedding provider unavailable | PASS | Disabled: degraded with `semantic=disabled` (§7.1, fault script). Timeout: Ollama paused while a new preference needs a query vector gives 200 after 3.1 s, degraded, `semantic=unavailable`, 10 items (`ER-D1c`). |
| Ticketing signals unavailable | PASS | Ticketing paused and the popularity key deleted: 200 after 2.0 s, degraded, `history` and `popularity` unavailable, preference matches first and the rest by date (`ER-D2`, `ER-D2b`). |
| Events catalog unavailable without a cached copy | PASS | Fault script state B: 503, no events invented, not stored. |

### gateway-stage-i (7)

| Scenario | Result | Evidence |
|---|---|---|
| Valid public route | PASS | Stage I smoke on its first run, and the CI UAT owner, customer and admin journeys. |
| Unsupported or internal route | PASS | `/internal/` variants (`..`, `%2e%2e`, `//`, `%2F` traversal) all give 404; `/INTERNAL/` gives the 503 fail-closed body (`GW-2:*`); contract check PASS. |
| Recommendation and preference routes | PASS | Only the Gateway and Recommendations logged those paths (`GW-1`). |
| Private purchase signals | PASS | 404 with or without a credential (§8.5, smoke, `GW-2`). |
| Authenticated and rejected calls | PASS | The valid call's id appears in the Gateway, Recommendations, Identity and Ticketing logs. The forged call's id appears in the Gateway, Recommendations and Identity logs, with 401, and the forged token string is in no log (`GW-AUD-1/2`). |
| Purchase correlated across every hop | PASS | `verify_h5_correlation.py`, twice. |
| Recommendation correlated across every hop | PASS | `verify_h5_correlation.py` twice without the model, plus a manual check of five logs with the model. |

### hexagonal-modules (2)

| Scenario | Result | Evidence |
|---|---|---|
| Services started separately | PASS | 4 services and 4 databases plus Redis are `healthy` (`step04-up.log`). |
| Recommendations reads other services only through their APIs | PASS | Database variables in the container: only `DATABASE_URL`, host `h5-recommendations-db` (`HX-2`). The other hops are HTTP, as the correlation shows. |

### recommendations-web (8)

| Scenario | Result | Evidence |
|---|---|---|
| Customer with recommendations | PASS | Real: 10 cards in the exact API order, each with name, venue, date and reason (`BR-1`, `BR-1b`). Synthetic 5 items in reversed order: 5 cards in that order (`BR-2`). |
| Keyboard navigation | PASS | ArrowRight ×2 lands on card 3, ArrowLeft on card 2, and Enter opens that event's detail with exactly 1 detail GET (`BR-3`). The CI UAT also covers Home, End, Tab, Space and the focus ring. |
| Not a customer | PASS | Anonymous visitor: no carousel and 0 calls (`BR-4`). Owner and admin: none either (CI UAT). |
| Degraded response | PASS | Notice "Algunas señales no están disponibles…" shown above the items (`BR-5`); no notice when not degraded (`BR-M1`). |
| Route not available | PASS (synthetic) | 404 and 503 fulfilled by Playwright: carousel and panel hidden, 20 catalog cards still shown (`BR-6-*`). Legacy did not run. A real Recommendations outage behind the H5 Gateway returns **504**, not 503, so the carousel shows its error state with "Reintentar" (allowed by the error state) (`BR-8`). See F-QA-03 for the panel. |
| Session expired | PASS | CI UAT, both on the carousel load and on save (`h5-browser/session-expired.png`). |
| Save preferences | PASS | Confirmation and exactly one carousel reload (`BR-17`). 500 accented characters show `500 / 500`, survive a page reload, and 501 disables saving (`BR-11*`). |
| Validation error | PASS | A real server 422 (NUL character) shows the error, keeps the text and claims no success (`BR-12`). A synthetic 422 behaves the same (`BR-13`). |

### ticketing-inventory-queries (5)

| Scenario | Result | Evidence |
|---|---|---|
| Customer's purchased events | PASS | 200 from inside the network with the service credential. Keys are only `event_id`, `tickets` and `last_purchased_at`, newest first (`TS-1`). I did not build the exact "yesterday / last month" fixture. |
| Tickets sold per event | PASS | 200, only `event_id` and `tickets`, most sold first (`TS-2`). I did not build orders outside the 90-day window. |
| Signals disabled | PASS | Ticketing recreated with `RECOMMENDATION_SIGNALS_ENABLED=false`: 404 with and without the credential. "Reads no orders" is not observable from outside (`TS-3`). |
| Wrong or missing credential | PASS | Missing, wrong-last-character and short credentials all give 401 (`TS-4`). |
| Responses are not cached | PASS | `no-store` on both 200 and 401 (`TS-5`). |

**Totals:**

- 71 scenarios: 68 PASS (1 of them only with synthetic responses, 2 checked per item without the full precondition) and 3 not run live.
- 1 FAIL against a SHALL clause of a requirement (F-QA-01).
- The rollback plan's flag-off path also works: with the flag off, Recommendations answers 200, degraded, with history and popularity unavailable, and recovers once the flag is restored (`RB-1`, `RB-2`).

## Exploratory results that are not defects

- The guide's commands reproduce its stated outputs on a fresh stack (step 4).
- Uppercase `/api/v1/INTERNAL/…` falls through to the fail-closed 503, not to Ticketing.
- HTML-looking preference text is stored and shown as text; nothing executes (`BR-14`).
- After a page reload the React session is lost (memory only). That is Stage I behavior.
- Server validation messages are English inside the Spanish UI ("No se guardaron tus preferencias: Preferences must be at most 500 characters"). Stage I already does this.
- The Ticketing audit line of a recommendation hop contains the customer's UUID in the path (`/customers/{uuid}/purchases`). It is a pseudonymous id, not a secret; noted for the critic's privacy review.
- With all vectors stored, a customer with purchases and no new preference text keeps `semantic=ok` while the provider is down, because no provider call is needed. That is truthful behavior; the spec's "provider times out" scenario only shows when an embedding is needed (`ER-D1c`).

## Scope-disposition register

| Pending item (tasks.md) | Proposed disposition | QA decision | Reason and evidence |
|---|---|---|---|
| 7.7 CI green run and link | Deferred until the PR exists | **CONFIRM, now satisfiable** | PR #117 is open on `4182dd3`. Run `49130394805` passed all 13 jobs (read with `gh`, not re-run). The task can be ticked with that link. |
| 9.2 Open the PR, CI green | Deferred | **CONFIRM, now satisfiable** | Same evidence as 7.7. |
| 9.3 orq-lite critic and qa reviews | Deferred to the PR head | **IN PROGRESS** | This is the qa half. Its result must be linked from tasks.md once both reviews are filed. |
| 10.1 hit-rate@5 evaluation | Could tier, not started | **CONFIRM defer** | Not part of any spec scenario. The only quality evidence is synthetic: 24 demo events plus my QA events. |
| 10.2 Conversational side panel | Stretch, not in specs | **CONFIRM exclude** | No requirement exists; nothing in the UI or the API exposes it. |
| Known limit: `similar_to_purchase` and `matches_preferences` overstate the relation with semantic on | Accepted, documented | **CONFIRM** | Every item still carries an allowed reason and purchase reasons name real purchases (`ER-R1`). The labels are explanations, not a ranking contract. Keep the caveat in the delivery documents. |
| 8.4 caveat: 404/503 hiding, demo mode and server 422 not verified in the browser | Accepted caveat | **PARTLY CLOSED** | I verified 404/503 hiding (synthetic) and a real server 422 in Chromium. Demo mode and Legacy were not run. A real H5 outage gives 504 and shows the error state, not hiding. F-QA-03 is a defect on that path. |
| 7.5 caveat: the fault script does not cover the `semantic: ok` path | Accepted caveat | **CLOSED by QA** | With the model on: provider timeout (`ER-D1c`), Redis down (`CA-16`) and recovery (`ER-D1d`). |
| GPU overlay only tried in the spike | Accepted caveat | **CONFIRM** | I only ran `config -q` with the GPU file; the model phase ran on CPU. |
| Model warm-up (`reindex`) and the 3 s timeout | Documented only for the GPU cold start (26 s) | **REVISE** | The same failure happens on a loaded CPU with 34 events and never recovers without a manual timeout override. See F-QA-04. The guide's remedy ("run reindex first") uses the same 3 s timeout. |
| Production cutover; Legacy untouched | NO-GO; excluded | **CONFIRM** | Nothing in the change routes to Legacy or enables payment. |

## Findings

### F-QA-01: Identity's authentication responses do not send `Cache-Control: no-store`, against the new caching-policy requirement

- **Severity:** low. **Category:** api-contract. **State:** open.
- **Location:**
  - `services/identity/identity/adapters/http.py:120-131`: `/auth/me` and `/auth/logout` set no header. Only login sets it, at `:116`.
  - The register and admin role routes, and Identity's 401 errors, set none either.
  - Requirement: `openspec/changes/stage-ii-recommendations-cache/specs/caching-policy/spec.md:57`.
  - Claims: `docs/ADR-0015-caching-strategy.md:11,32` ("Every other route sends `no-store`"; "auth | `no-store` (unchanged)") and the proposal's "Why".
- **Trigger:** `GET /api/v1/auth/me` with a valid bearer through the Gateway. The same holds for `POST /auth/register`, `POST /auth/logout`, `PATCH /admin/users/{id}/role`, and a 401 on `/auth/me`.
- **Expected:** `Cache-Control: no-store` ("… preference and authentication responses SHALL carry `Cache-Control: no-store`").
- **Observed:** no `Cache-Control` header at all. `/auth/me` returns `id`, `username`, `display_name` and `role`.
- **Impact:**
  - The ADR's policy table and the spec claim a state the code does not have.
  - A browser may keep the personal `/auth/me` body in its private cache. Without validators it is not served fresh, but it can be stored.
  - Shared-cache harm is unlikely, because the requests carry `Authorization` and the Gateway does not cache `/auth/`.
- **Why the guards miss it:** neither the smoke, the fault script nor the contract check asserts headers on Identity routes. The ADR assumed the pre-existing state.
- **Suggested fix:** either set `no-store` on every Identity response (a middleware, as Recommendations does with its error handler), or narrow the spec and ADR wording to "login" and record the remaining routes as unchanged.
- **Evidence:** `qa-auth-headers.log`, `qa-probe1.log` (`CA-7-auth/me`).

### F-QA-02: At viewport widths up to 980 px the recommendations section widens the whole page to about 2,470 px

- **Severity:** low. **Category:** ui-layout. **State:** open.
- **Location:** `frontend/src/App.css:43`: `@media(max-width:980px){.recommendations-section{grid-template-columns:1fr}}`.
- **Cause:** `1fr` means `minmax(auto,1fr)`, so the single column grows to the min-content width of the non-wrapping `.reco-list` (10 cards × 230 px plus gaps, about 2,456 px). The desktop rule at `:25` avoids this with `minmax(0,2fr)`.
- **Trigger:** a logged-in customer opens "Explorar" in an 800 px desktop window or on a 390 px mobile viewport.
- **Expected:** the 980 px rule's one-column layout fits the viewport; the carousel scrolls inside its own list (`overflow-x:auto`), as it does at 1,000 px.
- **Observed:**
  - At 800 px: `scrollWidth` is 2,494 and `.prefs-panel` ends at x=2,492, so the textarea and the "Guardar preferencias" button run off screen (`qa-browser/br16-section-800.png`).
  - At 390 px mobile: `scrollWidth` is 2,474.
  - At 1,000 px the page fits.
  - The anonymous catalog at 390 px does not overflow, so the overflow comes from this change.
- **Impact:** customers on phones, tablets or narrow windows get a page that scrolls sideways, and must scroll to reach the preferences button. No function is lost.
- **Suggested fix:** use `grid-template-columns:minmax(0,1fr)` in the 980 px media query, and add a narrow-viewport assertion to the browser UAT.
- **Evidence:** `qa-overflow.log`, `qa-overflow2.log`, `qa-browser/br16-*.png`.

### F-QA-03: When loading preferences fails, the panel says the preferences were not saved

- **Severity:** low. **Category:** ui-state. **State:** open.
- **Location:**
  - `frontend/src/PreferencesPanel.tsx:40-45`: `loadStoredPreferences` maps every non-404/503 load failure to the same `failed` action as a save.
  - `:87` renders it as ``No se guardaron tus preferencias: ${error}``.
- **Trigger:**
  - Real: the Recommendations container is stopped. The H5 Gateway returns **504** for both GETs, and the panel shows "No se guardaron tus preferencias: Error HTTP 504" before the customer has saved anything (`BR-8`).
  - Synthetic: a 500 shows "No se guardaron tus preferencias: x" (`BR-15`).
- **Expected:** a load failure is reported as a load failure. The spec asks the section to report its state truthfully, and the panel to "report success or the validation error" for saves.
- **Observed:**
  - The panel claims a failed save.
  - The textarea is enabled and empty, so a save made after the service recovers silently replaces the stored preferences the customer never saw.
  - The carousel next to it correctly shows its error state with "Reintentar".
- **Impact:** misleading feedback, and a possible accidental overwrite of stored preferences after an outage.
- **Why the guards miss it:** `PreferencesPanel.test.tsx` and the browser UAT cover load 404/503 (hidden) and save errors, not load errors such as 500 or 504.
- **Suggested fix:**
  - Give load failures their own state and message (for example "No pudimos cargar tus preferencias guardadas." with a retry).
  - Disable saving until a load succeeds, or say that saving replaces the stored text.
  - Optionally treat 502 and 504 like 503 and hide the section.
- **Evidence:** `qa-browser.log`, `qa-browser/br8-real-recommendations-down.png`, `qa-browser/br15-load-error-500.png`.

### F-QA-04: Catalog embedding is all-or-nothing under a fixed 3 s timeout, so a slow provider never recovers, and the warm-up meant to fix that uses the same timeout

- **Severity:** low. **Category:** robustness. **State:** open.
- **Location:**
  - `services/recommendations/recommendations_service/adapters/embedding.py:21,72-80`: `DEFAULT_TIMEOUT_SECONDS = 3.0` for the whole batch request.
  - `application/embedding_sync.py:72-79`: batches of up to 64 (`domain/embedding.py:18`); the first failed batch stops, so with fewer than 64 missing events nothing is stored.
  - `settings.py:27`.
  - `reindex.py:92` builds the same adapter through `build_embedding_port`, which passes `settings.embedding_timeout_seconds` (`adapters/embedding.py:146`).
  - Docs: `docs/ETAPA-II-DEMO-GUIA.md` §5.2/§10 ("conviene correr `reindex` primero").
- **Trigger:** the Ollama overlay on CPU, a catalog of 34 published events (24 seeded plus 10 QA events), and a host under load. Another session's Ollama container kept 12 cores busy, load 12 to 16.
- **Expected:** with a healthy model the warm-up embeds the catalog ("embedded: K, failed: 0"), and later requests use the semantic signal.
- **Observed:**
  - Both `reindex` runs printed `events seen: 34, already stored: 0, embedded: 0, failed: 34`, exit 1, `timeout`.
  - Every personalized request then took about 3.1 s and was degraded with `semantic=unavailable` (4 of 4 requests).
  - Nothing self-heals: each request retries the same 34-text batch and times out again.
  - A direct batch of 34 took 3.9 s; a batch of 64 took 6.9 s.
  - With `EMBEDDING_TIMEOUT_SECONDS=60` on the reindex alone, all 34 were embedded in 6.7 s, and every later check passed with the default 3 s.
- **Impact:**
  - On slower or busy CPU hosts, or with catalogs of a few dozen events, the optional model path silently stays degraded and adds about 3 s to every personalized request.
  - The guide's remedy cannot work, because the warm-up shares the request-path timeout.
  - The spec's degraded contract is met: the response is 200 and marked degraded.
- **Not shown:** whether an idle host also fails at this size. I could not measure one; see Limitations.
- **Suggested fix:** any of these:
  - give `reindex` its own, longer timeout (or document `-e EMBEDDING_TIMEOUT_SECONDS=…` in the guide);
  - use smaller batches (for example 8) so that partial progress is stored;
  - stop the request path from re-embedding the whole missing catalog on every request.
- **Evidence:** `step-m1-ollama-up.log`, `embed-latency-cpu-contended.log`, `qa-latency-cpu-contended.log`, `step-m2-reindex.log`.

## Limitations

- **Not run live:** the scenarios "External embedding provider" (request body contents), "Near-duplicate events" and "Weakly relevant event…". I did not build these end to end. I only ran the author's unit tests, which cover them, inside the image.
- **Not run at all:** Legacy (the "runs against Legacy" scenario was tested with synthetic 404/503), demo mode, the GPU overlay beyond `config -q`, the OpenAI provider, and the 32 PostgreSQL/Redis integration tests (skipped without URLs). I did not run the Identity, Events and Ticketing unit suites, or CI. For CI I read run `49130394805`.
- **CPU load:** the model phase ran while another process used about 12 CPU cores. The latency numbers are under load. Whether F-QA-04 also happens on an idle host was not measured.
- **Playwright version:** I used Playwright 1.62.0 with Chromium 151 headless shell, not the CI pin 1.56, on Linux only. There was no screen-reader or accessibility audit beyond keyboard and focus.
- **Harness errors (my test bugs, not product defects):**
  - `qa_probe3` ER-D1 and CA-14 expected a degraded response while the provider was paused, but that customer needed no provider call. `qa_probe4` re-tested the scenario correctly, with a new preference text (`ER-D1c`, `CA-14b`).
  - `qa_probe3` ER-B2b passed vacuously, because that customer had just bought the soon-starting event. `qa_probe4` re-ran it with a dedicated customer (`ER-B2c`).
  - The first `qa_browser.py` run stopped at a re-login step of my harness after BR-8. The preference checks were re-run in `qa_browser_prefs.py`.
  - A first browser UAT attempt failed because another process deleted my snapshot mid-run. It was re-run on the re-verified snapshot.
- **Stage I smoke:** it is single-use per stack (`assert mine["total"] == 1`), so its re-run failed. This is outside Stage II scope; its first run passed.
- **"Stores nothing":** I did not check the database contents for the 403 paths or for the disabled signals route.
- **Test state I created:** QA users, events and orders on the disposable stack; a Compose override that set the signals flag off for one test (`qa-signals-off.override.yml`), then restored; and `docker cp` of a latency script into my own Recommendations container. All of it was removed by `down`.

## Overall decision

**ACCEPT WITH CONDITIONS** (orq-lite: `status=complete`, `decision=warn`, `approved=false`).

On `4182dd3`:

- The guide reproduces as written.
- Both smokes pass: 48 checks without the model and 50 with it.
- The fault script passes 26/26, and the five-log correlation passes.
- The CI browser UAT passes in real Chromium.
- 68 of the 71 delta-spec scenarios passed under my own checks; the other 3 were not run live.
- I found no overselling path, no cached authorization, no reachable internal route, no preference text in logs or Redis, and no secret in any log.

Four low-severity defects are open. Production cutover stays **NO-GO**.

Conditions:

1. **F-QA-01:** add `no-store` to Identity's auth responses, or correct `caching-policy` spec line 57 and ADR-0015 lines 11 and 32 so that they match the code.
2. **F-QA-02:** fix the 980 px media query (`minmax(0,1fr)`), or record narrow viewports as a known limitation in `ENTREGA-ETAPA-II.md`.
3. **F-QA-03:** give the preferences panel a distinct load-failure state, or record the misleading message as a known limitation.
4. **F-QA-04:** document the `reindex` timeout override (or give the warm-up its own timeout and smaller batches), and state in the guide that a slow provider leaves recommendations degraded and about 3 s slower.
5. Tick 7.7 and 9.2 with CI run `49130394805`. Keep the three scenarios not run live (provider request body, the two MMR scenarios) as unit-level evidence only.
