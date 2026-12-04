# H5 QA review (orq-lite qa role)

- **Reviewer:** AI agent (Claude Opus 5.5) acting in the orq-lite `qa` role, requested by the team on 2026-12-04; not a human team member.
- **Date:** 2026-12-04
- **Reviewed revision:** `main` at `ca40c925c7ff23d4410396810d5db32f0dd764a2` (tree `79c41518ced40df2a734236efb937f1e5a2073a1`). The review ran on a `git archive` snapshot. I checked 173 files under `services/`, `gateway/`, `scripts/`, `frontend/`, `.github/`, the three compose files and `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md` against the git blobs: 0 mismatches. The SHA-256 of the `git ls-tree` listing for those paths is `50e6b4f8ba803a27e6198b3deaceb229bd69532749b162a9612d4e28bf2b3d2b` (`lstree.txt`).
- **Scope:** the QA side of `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`. The project owner's acceptance on 2026-11-25 was not used as evidence.
- **Artifacts:** `qa-artifacts/` next to this report. Files are cited by name below.

## Runs performed

I used disposable Compose project `h5-qa-review` with the same three `-f` files as CI (`docker-compose.h3-contract.yml`, `docker-compose.h4-live.yml`, `docker-compose.h5-gateway-preview.yml`). I generated `H3_INTERNAL_TOKEN`, `H4_SALES_TOKEN` and `H3_TEST_PASSWORD` with `openssl rand -hex` (32/32/24 bytes), as CI does. Legacy was not started. The Gateway was on `127.0.0.1:8091`.

**Deviations from CI (each one is needed to run on this machine, not a product change):**

1. **Port.** Port 5173 belongs to the user's Legacy frontend, so Vite ran on **5183**: `VITE_API_PROXY_TARGET=http://127.0.0.1:8091 npm run dev -- --host 127.0.0.1 --port 5183 --strictPort`. I ran `scripts/h5_react_browser_uat.py` from a copy that changes only `BASE` to `http://127.0.0.1:5183`. Before the UAT I checked that 5183 served the H5 app through the H5 Gateway, not Legacy. `GET /api/v1/events` through 5183 returned `server: nginx` and an `x-request-id`. `GET /api/v1/route-not-extracted` returned the H5 Gateway body `{"detail":"Route not available in independent services"}`.
2. **Project name.** `verify_h5_frontend_openapi.py`, `verify_h5_three_db_restore.py` and `verify_h5_abort_dry_run.py` hardcode the project name `h5-gateway-ci`. I ran copies with only that string changed to `h5-qa-review` (`script-deviations.diff`).
3. **Python version.** Host scripts in steps 1, 6 and 9 ran with the system Python 3.10. Steps 10 to 18 ran with Python 3.12.13 in a scratch virtualenv with Playwright 1.56.0. The bundled Chromium headless shell 141.0.7390.37 installed without `--with-deps`.

| # | Step | Command | Exit | Key observed output |
|---|------|---------|------|---------------------|
| 1 | Static Gateway route check | `python3 scripts/h5_gateway_contract_check.py` | 0 | `PASS: H5 preview routing declaration and fail-closed defaults` (`step01-static-contract.exit`) |
| 2 | Build | `docker compose -p h5-qa-review -f … build h3-identity h3-events h4-ticketing h5-gateway-smoke` | 0 | 4 images built in 55 s. A first attempt exited 1 because of a word-splitting error in my shell. Docker did not run (`step02-build.log`). |
| 3 | Three disposable PostgreSQL databases | `… up -d --wait h3-identity-db h3-events-db h4-ticketing-db` | 0 | 3 databases healthy (`step03-dbs.log`) |
| 4 | Migrations and seeds | `… run --rm --no-deps <svc> alembic upgrade head` ×3; `python -m identity.h3_contract_seed`; `python -m identity.h5_admin_seed` | 0 | `two disposable H3 Identity test accounts seeded`; `H5-only disposable administrator created` (`step04-migrate-seed.log`) |
| 5 | Services and Gateway, no Legacy | `… up -d --wait h3-identity h3-events h4-ticketing h5-gateway` | 0 | 7 containers in the project, no Legacy service (`step05-services.log`) |
| 6 | React to OpenAPI ownership | `python3 scripts/h5_gateway_contract_check.py && H5_PROJECT=h5-qa-review python3 qa-scripts/verify_h5_frontend_openapi.py` | 0 / 0 | `PASS: 12 React operations match independently owned OpenAPI methods` (`step06-openapi.log`) |
| 7 | NGINX configuration | `… exec -T h5-gateway nginx -t` | 0 | `syntax is ok`, `test is successful` (`step07-nginx-t.log`) |
| 8 | Gateway smoke | `… run --rm --no-deps h5-gateway-smoke` | 0 | 6 PASS lines: RBAC, private endpoints, draft→zone→publish→buy→tickets, replay and 409 conflict, unpublish blocked, logout (`h5-smoke.log`) |
| 9 | Cross-service correlation | `python3 scripts/verify_h5_correlation.py h5-qa-review h5-smoke.log` | 0 | `PASS: H5 publication correlated across four process logs`. A first attempt exited 1 because I ran it from the wrong directory and the compose `-f` paths are relative (`step09-correlation.log`, `correlation-records.log`). |
| 10 | React browser UAT (Chromium) | `H5_DISPOSABLE_BROWSER_UAT=yes python qa-scripts/h5_react_browser_uat.py` (BASE=5183) | 0 | `PASS: Chromium React UI owner, customer and administrator via isolated H5 Gateway`. Screenshots: `h5-browser/owner-published.png`, `customer-ticket.png`, `administrator.png`. A first attempt exited 1 with `ImportError: datetime.UTC` under Python 3.10, an environment problem (`step10-browser-uat.log`). |
| 11 | Restart apps and recreate the Gateway | CI restart block, copied to `qa-restart.sh` | 0 | `PASS: Identity, Events and Ticketing respond through fresh Gateway` (`step11-restart.log`) |
| 12 | Persistence after restart | `H5_DISPOSABLE_RESTART_UAT=yes python scripts/verify_h5_restart.py h5-smoke.log` | 0 | Order and ticket survived the restart. The same key replayed one order and stock did not drop twice (`step12-restart-verify.log`). |
| 13 | Offline restore of all 3 databases | `H5_DISPOSABLE_RESTORE_UAT=yes python qa-scripts/verify_h5_three_db_restore.py h5-smoke.log` | 0 | Backup SHA-256 matched and table counts were equal for identity, events and ticketing, restored with no network (`step13-restore.log`) |
| 14 | Abort guard unit tests | `python -m unittest discover -s scripts -p test_h5_abort_guard.py -v` | 0 | `Ran 6 tests … OK` (`step14-abort-guard-unittest.log`) |
| 15 | Post-write abort dry run | `H5_DISPOSABLE_ABORT_UAT=yes python qa-scripts/verify_h5_abort_dry_run.py h5-smoke.log` | 0 | `real H5 confirmed ticket blocks unreconciled Legacy rollback` (`step15-abort-dry-run.log`) |
| 16 | QA boundary probes (my own) | `python -I qa-tools/boundary.py` | 0 | 52 cases. 49 matched my expectation. 1 deviation is a defect (F-QA-01). 2 deviations were my own wrong expectations (`step16-boundary.log`, `boundary-results.json`). |
| 17 | Partial failure, Events stopped (my own) | `… stop h3-events` + `qa-tools/partial_failure.py`, then restart Events and recreate the Gateway | 0 | A new purchase got **503** `Events unavailable`. The confirmed order replay got **200** with `replayed=true` and the same order. `/me/tickets` got 200 (`step17-partial-failure.log`). |
| 18 | Admin role change in the browser (my own) | `qa-tools/browser_admin_role.py` | 0 | The admin changed a newly registered customer to `event_owner` in the React form. `/auth/me` then reported `event_owner`. No JS errors (`step18-browser-admin-role.log`, `h5-browser/admin-role-changed.png`). |
| 19 | Cleanup | `docker compose -p h5-qa-review -f … down -v` | 0 | No containers, networks or volumes left with the `h5-qa-review` label. Vite stopped and 5183 is free (`step19-cleanup.log`). |

**CI comparison:** CI run [45674318417](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45674318417) on `ca40c925` succeeded in all 12 jobs. Every step of `h5-gateway-stage-i` passed. In `h4-three-service-live`, the steps "Race real HTTP purchase versus unpublish across three services" and "Recover … after injected lost ACK" also passed. My local results match. I did **not** re-run the `h4-three-service-live` job locally.

**Log scan:** across all four services, the only 5xx was the intentional 503 in step 17. No tracebacks (`log-5xx-scan.txt`).

**Result file check:** `orq-lite flow check-result schema:review-result@2 qa.json` printed `valid`. It first needed `orq-lite init` in a separate scratch directory to install the built-in development pack (v6).

## Boundary cases

All requests went through the Gateway at `127.0.0.1:8091` (`step16-boundary.log`, `forged-bearer-matrix.log`, `step17-partial-failure.log`).

| Area | Sent | Got | Verdict |
|------|------|-----|---------|
| Unauthenticated | No bearer: `GET /auth/me`, `GET /me/tickets`, `GET /owner/events`, `POST /events` (valid body), `PATCH /admin/users/{id}/role` | 401 each | OK |
| Invalid bearer | `Bearer forged.jwt.value`: `/auth/me`, `/owner/events`, `POST /events` | 401 | OK |
| Invalid bearer, Ticketing | Same forged bearer on `GET /me/tickets` and `POST /orders` | **403** `Invalid or revoked Identity session` | **F-QA-01** |
| Wrong role | Customer: create event, publish | 403 | OK |
| Wrong role | Customer creates a zone; another owner creates a zone on a foreign draft | 404 | OK (hides foreign drafts) |
| Wrong role | Another owner publishes a foreign event | 403 | OK |
| Wrong role | Customer on `GET/PUT /owner/events/{id}/sale-gate-*` | 404 | OK. I expected 403. The code maps any `GateReadinessDenied` to 404 on purpose (`commands.py:214-216`). Expectation withdrawn. |
| Wrong role | Event owner `POST /orders` | 403 `Customer role required` | OK |
| Role escalation | Event owner sets own role to administrator; admin changes own role | 403; 409 `Cannot change your own role` | OK |
| Admin | Admin promotes a newly registered user from customer to event_owner (API and React UI) | 200; `/auth/me` shows `event_owner` | OK |
| Internal routes | `GET/PUT/POST /api/v1/internal/...` (introspect, availability, provision, commands, close-without-sales), each sent **with the real internal token** in `X-Internal-Service-Token` | 404 each | OK |
| Path tricks | `/api/v1/auth/../internal/…`, `/auth/%2e%2e/internal/…`, `/auth/..%2finternal/…`, `/api/v1//internal/…`, `/events/x/../../internal/…`, `/api/v1/%69nternal/…` | 404 each | OK (NGINX normalizes before the `^~ /api/v1/internal/` match) |
| Service docs | `/openapi.json`, `/docs`, `/api/v1/openapi.json` | 404, 404, 503 | OK, not exposed |
| Request-ID spoofing | `X-Request-ID: qa-spoofed-id` | The Gateway replaced it with its own 32-hex ID | OK |
| Purchase validation | No `Idempotency-Key`; quantity 0, -1, 101; unknown zone | 422; 422 ×3; 404 | OK |
| Draft event | Buy from a draft (never published) event | 403 `Event is not available`; public `GET` returns 404 | OK |
| Unpublished event | Publish, unpublish (no sales), then buy | Unpublish 200; buy 403 `Event is not available` | OK |
| More than stock | Capacity 3, buy 4 | 409 `Insufficient capacity`; stock still 3 | OK |
| Idempotency burst | 10 parallel `POST /orders` with the **same** key | 1×201 + 9×200 (`Idempotent-Replayed: true`), 1 distinct order, stock 3→2 | OK |
| Key scope | A second customer reuses the first customer's key and payload | 201, a new order of their own, no leak of the other order | OK |
| Last-unit race | Stock 1, 12 parallel buyers with distinct keys, 2 customers | 1×201 + 11×409, stock 0, no 5xx | OK |
| Sold out | Buy after the sellout | 409 | OK |
| Partial failure | Events stopped: new purchase / replay of a confirmed order / my tickets | 503 / 200 replay / 200 | OK, fail-closed |
| Partial failure | Events stopped: `GET /api/v1/events` | 504 with an NGINX HTML body | Note: error-body parity is part of deferred row 1 |
| Purchase correlation | `POST /orders` ID `f7fb58dc…` | Present in Gateway, Identity and Ticketing. Events logged the lookup 4 ms earlier under a fresh ID `b770d999…` | **F-QA-02** |

## Scope-disposition register

| Pending criterion | Proposed disposition | QA decision | Reason and evidence |
|---|---|---|---|
| Full error/response schema parity and URL fuzzing | Defer | **CONFIRM** | The evidence exists. PR #100 (merged `b42a4ace`) and #105 (merged `ff3c3a49`) are confirmed. I re-ran the method/path ownership check (12 operations) and the smoke's deny matrix. My extra path-normalization probes all returned 404. The deferral does hide real inconsistencies: Ticketing answers 403 to an invalid bearer where the project contract says 401 (F-QA-01), and an Events outage returns an HTML 504 body. These must be named in the limitation, not left implicit. |
| Full cutover/backfill/rollback dry run | Defer; no operational readiness claim | **CONFIRM** | PR #98 and #99 are merged. I ran the 6 guard unit tests and the dry run (exit 0). The dry run uses a synthetic Legacy ledger only, and the record says so. The assignment does not require a Legacy migration. Production stays NO-GO. |
| Restored cluster correctness and row-level equality | Defer | **CONFIRM** | PR #97 is merged. I ran the restore (exit 0). It checks the archive SHA-256, per-table row counts and source fixture references. It does not compare rows or start services on the restored databases, and the record says so. The assignment has no backup or DR requirement. |
| TCP disconnect / crash at commit boundary | Defer | **CONFIRM** | The PR #96 behavior ran locally (steps 11-12). The PR #103 lost-ACK step passed in CI run 45674318417; I did not re-run it locally. My Events-down test shows fail-closed 503 and a working replay. A crash exactly at the commit point is not proven, and the record does not claim it. That is reasonable for a bounded academic prototype. |
| Production rollout / live commerce | Exclude | **CONFIRM** | The assignment asks for ticket purchase, not payment. The UI states "no procesan pagos". Nothing in H5 enables real payment or a cutover. |

## Assignment requirements

Source: `docs/Trabajo-final-de-Tpicos-II---2026.pdf`. Stage I is "Core: backend, APIs, autenticación, compra de tickets, mockups". The technical challenges include "Garantizar que un ticket no se venda dos veces", "Arquitectura de microservicios" and "Bitácora de solicitudes HTTP con medición de tiempos".

| Requirement | Verdict | Evidence |
|---|---|---|
| Customer journey | **Demonstrated** | Browser: catalog, event and zone selection, simulated purchase, "Mis tickets" (`customer-ticket.png`). API: buy, replay, list own tickets only (`boundary-results.json`: c1_total=4, c2_total=1). |
| Event owner journey | **Demonstrated** | Browser: create draft, add zone, publish (`owner-published.png`). API: unpublish with no sales works. Unpublish with sales is blocked (smoke). A foreign owner cannot add a zone (404) or publish (403). |
| Administrator journey | **Partly demonstrated** | Role management works. The smoke has only a no-op change. My API promotion, my React form promotion (`admin-role-changed.png`) and Identity's own HTTP tests (`test_identity_http.py:253`) show real changes. The admin can see all managed events (smoke). The CI browser UAT only checks that a heading is visible (F-QA-03). The PDF's "gestión completa, mantenimiento y tareas operativas" is reduced to role management in Stage I. Refund approval belongs to Stage III. |
| Purchase concurrency (no overselling, idempotency) | **Demonstrated** | Last-unit race through the Gateway: 1×201 / 11×409, stock 0. Same-key burst: 1 order, 9 replays, stock −1. Over-stock 409 with stock unchanged. Customer-scoped keys (`uq_order_idempotency(customer_id, idempotency_key)`). Replay after restart. The purchase-vs-unpublish race passed in CI. Limit: general-admission zones only; I did not test numbered seats. |
| Audit trail: HTTP access log with timing | **Demonstrated** | The Gateway (`request_time`, `upstream_time`) and all three services (`duration_ms`) log one line per request with ID, method, path and status, including 401/403/404/409/422/503 (`service-logs-final.log`). The middleware starts the timer before authentication (`identity/main.py:25-45`). Limits: lines have no wall-clock timestamp (Docker adds one with `logs -t`). Logs are stdout only, and recreating the Gateway container dropped its earlier log history (10 lines left after recreation). |
| Audit trail: request-ID correlation | **Partly demonstrated** | Publication is correlated across Gateway, Identity, Events and Ticketing (`correlation-records.log`). Purchase is correlated Gateway→Ticketing→Identity, but the Ticketing→Events admission lookup is not (F-QA-02). The team documents this gap in `docs/H5-HTTP-AUDIT-OBSERVABILITY.md`. |

## Findings

### F-QA-01: Ticketing answers 403 to an invalid or revoked bearer; Identity and Events answer 401

- **Severity:** low. **Category:** api-contract. **State:** open.
- **Location:** `services/ticketing/ticketing_service/purchase_admission.py:98-99` maps Identity's 401 to `PurchaseAdmissionDenied`. That becomes 403 in `purchase_http.py:119-120` and `customer_tickets_http.py:114-115`.
- **Trigger:** `Authorization: Bearer forged.jwt.value` on `POST /api/v1/orders` or `GET /api/v1/me/tickets` through the Gateway. A revoked or expired session behaves the same.
- **Expected:** 401. `docs/API-ETAPA-I.md:170` says an absent, invalid or expired bearer gives 401, and the client should "pedir acceso". Identity and Events do return 401 for the same token.
- **Observed:** 403 `{"detail":"Invalid or revoked Identity session"}`.
- **Impact:** A client that follows the Stage I contract shows "access denied" instead of asking for a new login on the two customer purchase endpoints. The status semantics differ between services behind one Gateway. No data or security harm.
- **Why existing guards miss it:** The smoke accepts `{401, 403}` after logout (`h5_gateway_smoke.py:263`). `docs/H5-CUSTOMER-TICKETS.md:10` documents 403 for a revoked session, which contradicts `API-ETAPA-I.md`.
- **Evidence:** `forged-bearer-matrix.log`, `step16-boundary.log`.

### F-QA-02: The purchase request ID is not passed from Ticketing to the Events admission lookup

- **Severity:** low. **Category:** observability. **State:** open (the team documents it).
- **Location:** `services/ticketing/ticketing_service/purchase_http.py:112` calls `admission.public_event(event_id, now)` without the request ID. `purchase_admission.py:110` (`public_event`) sets no `X-Request-ID`. The Identity call at `purchase_admission.py:78-84` does forward it.
- **Trigger:** `POST /api/v1/orders` through the Gateway with ID `f7fb58dca257a6ff1b419255597edac6`.
- **Expected:** All hops of one purchase appear under one ID in the bitácora.
- **Observed:** The ID appears in Gateway, Identity and Ticketing. Events logged `GET /api/v1/events/e87556b0…` at 15:55:21.292 under `b770d99956ab4093ad5f4b73d01c534a`, 4 ms before Ticketing's 409.
- **Impact:** The bitácora cannot link the Events hop of the platform's main transaction to its request. A purchase rejected with "Event is not available" can only be traced by matching timestamps.
- **Evidence:** `purchase-correlation.log`.

### F-QA-03: The CI administrator journey is close to vacuous

- **Severity:** low. **Category:** test-coverage. **State:** open.
- **Location:** `scripts/h5_react_browser_uat.py:126-128` only asserts that the "Asignación de rol" heading is visible. `services/ticketing/h5_gateway_smoke.py:103-110` changes a customer's role to `customer`, a no-op.
- **Trigger:** A regression in the React role form wiring (`frontend/src/CoreWorkspace.tsx:290`), or in the Gateway path for role updates, that leaves the role unchanged.
- **Expected:** The H5 job fails.
- **Observed:** Both checks would still pass. Identity's own HTTP tests cover persistence, so only the UI and Gateway path is uncovered.
- **Impact:** CI does not verify the administrator's one Stage I operation end to end. Today the only UI evidence of a real change is this QA run's step 18.
- **Evidence:** `step10-browser-uat.log`, `step18-browser-admin-role.log`, `admin-role-changed.png`.

## Limitations

- I did not re-run the `h4-three-service-live` job (lost-ACK fault proxy, purchase-vs-unpublish race) locally. For those I rely on CI run 45674318417.
- I did not test crash or TCP-disconnect at the commit boundary, or real Legacy cutover, backfill or rollback. All are deferred by the register.
- No numbered-seat (`seat_ids`) purchases. No multi-item orders. No load beyond 12 parallel requests. Everything ran on one host.
- Error-body parity was spot-checked only. Example: the Gateway returns an HTML 504 on an Events outage.
- Browser checks used the Playwright Chromium headless shell 141 on Linux only. No other browsers, no accessibility review.
- I did not run unit-test suites other than `test_h5_abort_guard.py`. Unit coverage comes from CI.
- Three scripts were run from copies with only the project name changed, and the browser UAT with only the port changed (`script-deviations.diff`).
- The boundary script's first attempt failed because of my own payload error (`display_name` missing); see `step16-boundary-attempt1-harness-error.log`. The second run is the evidence.

## Overall decision

**ACCEPT BOUNDED H5 WITH CONDITIONS.**

Every CI-equivalent step passed locally on `ca40c925` (exit 0) and matches CI run 45674318417. My own boundary, concurrency, idempotency, partial-failure and browser checks found no overselling, no idempotency leak, no reachable internal route and no unexpected 5xx. I confirm all five scope-disposition rows. Three low-severity findings are open. Production cutover stays **NO-GO**.

Conditions:

1. Record F-QA-01 in the H5 acceptance record as a known deviation from `docs/API-ETAPA-I.md` (or fix it so that Ticketing returns 401 for an invalid or revoked bearer), and make `H5-CUSTOMER-TICKETS.md` agree with `API-ETAPA-I.md`.
2. State that request-ID correlation is proven for publication only and that the purchase→Events hop is not correlated (F-QA-02), or forward `X-Request-ID` in `public_event`.
3. Either make the CI browser UAT submit a real role change and check the result (F-QA-03), or cite this QA run's step 18 as the only UI evidence for the administrator journey.
4. Keep the five deferred items as explicit follow-up work in OpenSpec, and keep PRODUCTION CUTOVER = NO-GO.
