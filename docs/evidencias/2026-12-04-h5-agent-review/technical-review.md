# H5 technical review (orq-lite critic role)

- **Reviewer:** AI agent (Claude Opus 5.5) acting in the orq-lite `critic` role, requested by the team on 2026-12-04; not a human team member.
- **Date:** 2026-12-04
- **Reviewed revision:** `main` at `ca40c925c7ff23d4410396810d5db32f0dd764a2` (PR #109), git tree `79c41518ced40df2a734236efb937f1e5a2073a1`. The review snapshot (made with `git archive`) matched all 432 tracked blobs of that commit (0 mismatches). It matched again after the test runs.
- **Scope:** technical correctness of the bounded academic H5. Production cutover stays NO-GO and is not assessed.
- **Independence:** I formed this view from code, tests, CI and documents. The owner acceptance of 2026-11-25 was not used as evidence.

## Merge and CI facts verified

All checks used read-only `gh` and `git` commands.

| Claim in the record | What I checked | Result |
| --- | --- | --- |
| Last merged `main` is `ca40c92`, PR #109 | `git log origin/main`, `gh pr view 109` | Confirmed. MERGED 2026-11-25T18:21:29Z, merge commit `ca40c925c7ff…`. |
| CI on that commit | `gh run list --branch main`, `gh run view 45674318417` | [Run 45674318417](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45674318417) (push) `success`, 12/12 jobs `success`. PR-head [run 45673921977](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45673921977) `success`. |
| PR #105 merged at `ff3c3a4…`, run 45660017482 green | `gh pr view 105`, `gh run view 45660017482` | Confirmed. Head `f0d2bf1a5ab2`. [Run 45660017482](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45660017482) is the PR-head run (`pull_request`), 12/12 `success`. The main push run [45660637368](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45660637368) is also 12/12 `success`. |
| No code change after #105 | `git diff --stat ff3c3a4 ca40c92` | Confirmed. Only 5 files changed: README, 3 H5 docs and the H5 `tasks.md`. |
| Ledger in `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md` | All 15 rows: PR state, head SHA, run head SHA, run conclusion and job count | 15/15 match. Every PR is MERGED, and every run head equals the ledger head with conclusion `success`. #84 and #89 runs have 11/11 jobs, all others 12/12. The ledger claims 12 jobs only for #97, #99, #100, #101 and #103, so this is consistent. |
| Security #105, concurrency #101, lost ACK #103, audit #91, correlation #93, RBAC #94 | Spot-checked above, plus the PR #101 body and files | Confirmed merged with green runs. |
| #82 and #92 not merged | `gh pr view 82/92` | Confirmed. Both are CLOSED with `mergedAt=null`. |
| Service suites green in CI | Job logs of run 45674318417 (`gh api …/jobs/<id>/logs`) | ticketing `117 passed`, events `158 passed`, identity `30 passed`, with no skips. The PostgreSQL tests ran because `TEST_POSTGRES_URL` is set in CI. |

## Scope-disposition register

| # | Pending criterion | Proposed disposition | Decision | Reason and evidence |
| --- | --- | --- | --- | --- |
| 1 | Full error/response schema parity and URL fuzzing | Defer | **CONFIRM, with one known deviation to record** | The evidence exists. `scripts/verify_h5_frontend_openapi.py` runs in the `h5-gateway-stage-i` job (#100). The #105 probes in `services/ticketing/h5_gateway_smoke.py:40-56` really assert 404/503/401 and non-reflection of a fake token. I ran my own probe of 18 path-normalisation variants against the real `gateway/three-service-preview.conf` (nginx 1.27-alpine): `//`, `%69nternal`, `%2f`, `..`, `%2e%2e` and uppercase. Every `/api/v1/internal/*` variant got the gateway's own 404 JSON or 503, and none was proxied. Exhaustive parity is not needed for a prototype. However, I found one concrete contract deviation, F-002 (401 becomes 403 in Ticketing). The record should list it as known, not describe the gap only as "not exhaustively checked". |
| 2 | Full cutover/backfill/rollback dry-run | Defer to a separate migration change | **CONFIRM, with an OpenSpec condition** | The assignment does not ask to migrate Legacy data. `docs/H5-CUTOVER-ABORT-ROLLBACK-RUNBOOK.md` exists (#98). `scripts/test_h5_abort_guard.py` and `verify_h5_abort_dry_run.py` run in CI (#99). But the H5 spec says "SHALL provide a tested runbook for data migration, backup/restore and safe rollback", and `tasks.md:18` is unchecked. Before archive, move that SHALL into a follow-up change. Otherwise the archive would claim an unmet requirement (see F-005). |
| 3 | Restored-cluster end-to-end correctness and row-level equality | Defer | **CONFIRM** | `scripts/verify_h5_three_db_restore.py` runs in CI (#97), with dump, checksum, restore and table counts. Disaster-recovery correctness is not an assignment requirement. The limitation is stated honestly. |
| 4 | TCP disconnect and process crash at commit boundary | Defer | **CONFIRM** | From the code, the failure model is already safe by construction. A purchase is one local ACID transaction (`purchase_application.py:66-89`), and retries replay through the unique `(customer_id, idempotency_key)` key (`0003_orders_tickets.py:25`). Gate commands are deduplicated by `sale_gate_commands.command_id` (`ticketing_service/application.py:21-48`). Events persists its intent before any remote call (`publication.py:43-95`, `unpublish.py:58-92`). The lost-ACK proxy (#103, `h4-fault-recovery-smoke` CI step) and restart replay (#96, `verify_h5_restart.py`) exist. Further fault injection is not needed for the bounded prototype. |
| 5 | Production rollout or live commerce | Exclude | **CONFIRM** | It is outside the assignment and the H5 proposal. There is no payment code, and the default `docker-compose.yml` still runs only Legacy (`db`, `backend`, `frontend`). |

## Assignment requirements

The assignment PDF, pages 1-3, asks for three things. First, "Garantizar que un ticket no se venda dos veces" with locks, idempotency keys and deduplication. Second, "Arquitectura de microservicios" with service boundaries, sync/async calls, partial failures, eventual consistency and independent deployment. Third, "Bitácora de solicitudes HTTP con medición de tiempos": start a timer, authenticate, log result and time, return.

### 1. Microservice independence: Demonstrated. Hexagonal layering is partly demonstrated.

- **Own process and image:** each service has its own `Dockerfile` and FastAPI app (`services/{identity,events,ticketing}`). CI builds and starts them separately. The H5 job restarts them one by one (`ci.yml`, step "Restart H5 apps…").
- **Own database:** the disposable stacks have three PostgreSQL containers with distinct users and databases: `h3-identity-db`, `h3-events-db` (`docker-compose.h3-contract.yml:5-25`) and `h4-ticketing-db` (`docker-compose.h4-live.yml:5-11`).
- **Own migrations:** each service has its own Alembic tree. I ran `alembic upgrade head` locally for all three, and each exited 0.
- **No cross-service SQL, ORM or FKs:** an import scan found no import of another service's package. Every `ForeignKey` in the three Alembic trees points to a table of the same service. Ticketing stores `event_id` and `customer_id` as plain UUIDs (`persistence.py:60-135`).
- **Hexagonal layering under ADR-0005:** partly. The purchase, gate, publication and unpublish cores have no framework imports, and Identity uses `domain/`, `application/` and `adapters/`. However, Events and Ticketing use flat modules instead of the ADR's folder layout. Zone configuration does its gate upsert, lock, state check and inventory insert directly inside the HTTP adapter (`zone_configuration_http.py:132-214`). The boundary tests cover only part of the core (F-004).
- **Bounded:** this independence is shown only in disposable CI and UAT stacks. The default `docker compose up` still runs Legacy. That is consistent with the NO-GO decision.

### 2. Purchase concurrency: Partly demonstrated. The code is correct, but the race-test evidence does not discriminate.

- **No overselling: demonstrated.**
  - General zones use a conditional `UPDATE … WHERE available >= quantity` (`purchase_persistence.py:78-88`) and the CHECK `available BETWEEN 0 AND capacity`.
  - Numbered seats are protected by the zone row `FOR UPDATE` (`:63-71`) and `tickets.seat_id UNIQUE` (`0003_orders_tickets.py:55`).
  - These guarantees come from the database, independent of timing.
- **Idempotency: demonstrated.**
  - A transaction-scoped advisory lock per customer (`purchase_persistence.py:33-38`) works with the UNIQUE `(customer_id, idempotency_key)` and a canonical request hash that returns 409 on reuse with another payload.
  - `test_parallel_same_customer_and_key_allocates_once` passes.
  - The restart replay is in CI (#96).
- **Publish/unpublish vs purchase race: correct, but weakly tested.**
  - The purchase takes the same `sale_gates` row `FOR UPDATE` that the no-sales close takes (`purchase_persistence.py:51-59`; `no_sales_close.py:46-57`).
  - My deterministic reproduction on the real code showed the close **blocked ≥3 s** behind an open purchase transaction. It then refused with `ConfirmedSalesExist`, and the gate stayed open with 1 order.
  - The Events↔Ticketing protocol is sound: durable intents, CAS on `expected_version`, `command_id` replay, and Events metadata committed before the open or after the close ACK (`publish_coordinator.py`, `unpublish.py`).
  - **However:** the repository's PostgreSQL race tests still pass when either `FOR UPDATE` lock is deleted (F-001). That is why this line is not fully demonstrated.

### 3. Audit trail / bitácora: Demonstrated. Request-ID correlation is partly demonstrated.

- **Per-request logging:** each service has middleware (`ticketing_service/http_audit.py:16-38`, the same pattern in Events, `identity/main.py:25-45`). It starts a `perf_counter` and logs `request_id`, method, path, status and `duration_ms` in a `finally` block, so 401, 403 and 500 are logged too. It never logs bodies, queries or tokens.
- **Gateway log:** it records `request_time` and `upstream_time` (`gateway/three-service-preview.conf:3-4`).
- **Correlation:** verified in CI across 4 processes for the publish flow only (`scripts/verify_h5_correlation.py`).
- **Gap:** Ticketing does not forward `X-Request-ID` on its calls to Events, in purchase admission and in inventory. The Events hop of a purchase is therefore not correlated (F-003). The H5 spec asks for correlated records "at each relevant service hop", and ADR-0005 says "Propagar X-Request-ID entre servicios".
- **Durability:** logs go to container stderr, with no durable store. The team already states this limitation.

### Other technical checks that passed

- **Identity introspection:**
  - It requires `X-Internal-Service-Token`, compared with `compare_digest` (`adapters/http.py:158-172`).
  - Identity refuses to start without a token of 32 or more characters. I reproduced this: `Settings()` raises `string_too_short`. That rules out an empty-token bypass.
  - Revocation works because logout deletes the session row, and the next introspection returns 401.
  - Roles are read fresh on every call, with no cache, so a role change applies immediately.
- **Callers fail closed:**
  - Events and Ticketing use `timeout=2.0`, `follow_redirects=False` and `trust_env=False`.
  - Any `httpx.RequestError`, which includes timeouts, becomes 503. A non-200 answer or bad JSON becomes 503 (`events_service/identity.py:56-83`, `purchase_admission.py:78-138`, `sales_http.py:46-85`).
- **Internal routes:**
  - The gateway blocks `^~ /api/v1/internal/` (`three-service-preview.conf:26-30`). The normalisation probes above found no bypass.
  - Ticketing's internal gate endpoints also require the Events token and return 503 if it is shorter than 32 characters (`sale_http.py:45-57`).

## Findings

### F-001 (`H5-TKT-RACE-TESTS-NONDISCRIMINATING`) — medium — Race tests do not detect removal of either gate-row lock (open)

- **Category:** test adequacy, concurrency.
- **Location:**
  - Product: `services/ticketing/ticketing_service/purchase_persistence.py:51-59` (gate `FOR UPDATE` in `allocate`) and `services/ticketing/ticketing_service/zone_configuration_http.py:173-181` (gate `FOR UPDATE` before inserting a zone).
  - Tests: `services/ticketing/tests/test_purchase_postgres.py:136-174` and `:216-248`, and `services/ticketing/tests/test_zone_publish_race_postgres.py:63-70`.
- **Trigger:** delete `.with_for_update()` from either product location.
- **Expected:** at least one test fails. That is what `test_purchase_holds_same_gate_lock_until_commit_before_close` and the #101 "PostgreSQL race test" claim to show.
- **Observed:**
  - With the purchase-lock mutant, the PostgreSQL race tests passed in 15 of 15 runs, and the full suite reported `117 passed`.
  - With the zone-lock mutant, the zone race tests passed in 15 of 15 runs, and the full suite reported `117 passed`.
  - The cause is that each test calls `release.set()` right after starting the competitor. It never checks that the competitor is actually waiting on the lock, so either order of execution passes.
- **Impact:** the product code is correct today, but nothing protects these locks against regression. My deterministic reproduction shows what a regression would do:
  - Purchase-lock mutant: the no-sales close **finished** while the purchase transaction was still open, then the purchase committed. The final state was gate `closed` with 1 confirmed order, which is a sale on an unpublished event.
  - Zone-lock mutant: the gate open committed while the zone writer's transaction was still open, and the zone was committed afterwards (201). That breaks the invariant documented in `docs/H5-ZONE-GATE-RECONCILIATION.md`.
  - The CI suite and the cited evidence would stay green in both cases. Stage II and III will rework purchase (queues, refunds), so this regression risk is near-term.
- **Evidence:** mutant runs (`work/mut-gate`, `work/mut-zone`); `work/repro/repro_locks.py`.
  - Real code: "close BLOCKED >=3s … invariant holds" and "opener BLOCKED behind zone writer".
  - `mut-gate`: "close FINISHED while purchase txn still open … INVARIANT VIOLATED".
  - `mut-zone`: "opener COMMITTED while zone writer txn still open".
- **Fix direction:** keep the lock holder paused until the competitor is provably waiting, for example by polling `pg_stat_activity` for `wait_event_type='Lock'` or asserting the competitor has not finished after N seconds. Then assert the outcome.

### F-002 (`H5-TKT-AUTH-401-MAPPED-403`) — low — Ticketing turns an Identity 401 into 403 for purchase and `/me/tickets` (open)

- **Location:** `services/ticketing/ticketing_service/purchase_admission.py:98-99`, `purchase_http.py:119-120` and `customer_tickets_http.py:114-115`.
- **Trigger:** a bearer that is expired, revoked or logged out on `POST /api/v1/orders`, `POST /api/v1/events/{id}/orders` or `GET /api/v1/me/tickets`.
- **Expected:** 401 with `WWW-Authenticate: Bearer`. The contract is `docs/API-ETAPA-I.md:170`, and the H5 spec scenario "preserves its published response contract" requires it. Events does this correctly (`commands.py:100-104`).
- **Observed:** 403 `{"detail":"Invalid or revoked Identity session"}` with no `WWW-Authenticate` header. I reproduced this with `work/repro/repro_ticketing_http.py`.
- **Impact:** a client that follows the contract treats an expired session as a missing permission. In the React app the impact is small, because it shows the server's `detail` text.
- **Test status:** `tests/test_customer_tickets_http.py:138-144` asserts the 403, and the gateway smoke accepts either 401 or 403 (`h5_gateway_smoke.py:263`).

### F-003 (`H5-TKT-REQUEST-ID-EVENTS-HOP`) — low — `X-Request-ID` is not forwarded on Ticketing→Events calls (open)

- **Location:** `services/ticketing/ticketing_service/purchase_admission.py:110-121` (`public_event` has no `request_id` parameter; it is called from `purchase_http.py:112`) and `inventory_http.py:52-60`.
- **Trigger:** any purchase or inventory request through the gateway.
- **Expected:** the gateway's ID appears in the Events log, as ADR-0005 and the H5 spec audit scenario require.
- **Observed:** the Events hop received `X-Request-ID: None` in my reproduction, so Events logs a new random ID. The Identity hop does receive the ID.
- **Impact:** for the core purchase flow, the bitácora cannot link the Events admission check to its request.
- **Why CI misses it:** `verify_h5_correlation.py` checks only the publish trace.

### F-004 (`H5-ARCH-HEXAGONAL-PARTIAL`) — low — ADR-0005 hexagonal rule only partly followed, boundary tests incomplete (open)

- **Location:** `services/ticketing/ticketing_service/zone_configuration_http.py:132-214`, `services/events/tests/test_architecture.py:8` and `services/ticketing/tests/test_architecture.py:10-16`.
- **Trigger:**
  - Zone configuration is a write use case implemented inside the inbound HTTP adapter, with direct ORM writes and its own commit. There is no use case or port.
  - The Events boundary test checks only `domain.py`, `application.py` and `drafts.py`. It skips `publication.py`, `unpublish.py`, `publish_coordinator.py`, `provisioning.py`, `gate_readiness.py` and `edit_draft.py`.
- **Observed:** a mutant with `import sqlalchemy` added to `events_service/publication.py` passes `test_architecture.py` (`1 passed`). So does one added to `ticketing_service/no_sales_close.py`.
- **Impact:** ADR-0005's "prohibiciones verificables" are not fully checked. The zone invariant can be tested only through SQL and HTTP. This is a conformance gap, with no runtime defect today.

### F-005 (`H5-OPENSPEC-CHANGE-INVALID`) — low — The H5 OpenSpec change fails strict validation, and CI does not validate it (open)

- **Location:** `openspec/changes/h5-gateway-stage-i-cutover/specs/gateway-stage-i/spec.md`; `.github/workflows/ci.yml:15-28` (it validates 14 changes, not this one).
- **Trigger:** `npx --yes @fission-ai/openspec@2.1.1 validate h5-gateway-stage-i-cutover --strict`.
- **Observed:** exit 1. The errors are "No delta sections found" and "Change must have at least one delta". There are 5 warnings that the requirements "are not carried into the main spec by archive".
- **Impact:** the next step in the decision record ("decide whether and how to archive") cannot produce an archived change whose specs carry the H5 requirements. The assignment's deliverable is "Changes archivados con specs, design y tasks".
- **Note:** I did not review any other branch that may change this. Open PR #110 is out of scope.

### Observations (not defects)

- **Purchases for one event are fully serialized.** Each purchase holds the event's gate row `FOR UPDATE` until commit. That is correct, but it limits throughput, which matters for the Stage III "eventos masivos" work. `FOR SHARE` on the purchase side would still exclude the close and allow concurrent purchases. This is a design note only.
- **ADR status lines on `main` are stale:**
  - ADR-0013 says "propuesto, no implementado".
  - ADR-0005 still says "el backend continúa siendo monolito".
  - ADR-0011 says "Proposed, decision pending".
  - Update them before presenting the delivery.

## Limitations

- I did not start the full H5 stack (QA owns project `h5-qa-review`). I did not re-run the H4 and H5 compose smokes, the Chromium UAT, the restart, restore or abort scripts, or `verify_h5_frontend_openapi.py`. For those I relied on the green CI runs above.
- I did not run the real-HTTP purchase-vs-unpublish race (`h4_concurrent_http_smoke.py`) against the lock mutants. It may catch the mutant sometimes, but its 8 rounds depend on timing.
- The gateway probes used a standalone nginx with upstreams pointing at 127.0.0.1. That shows routing and blocking decisions only, not upstream behaviour.
- I did not review the frontend code beyond its error mapping (`frontend/src/coreApi.ts:42-49`), the Legacy backend, or the Identity backfill, canary and backup scripts.
- I did not load-test or measure the timeout budget. The gateway `proxy_read_timeout 5s` and the 2 s plus 2 s purchase admission calls were reviewed by reading only.
- I did not review OpenSpec changes other than `h5-gateway-stage-i-cutover`, and I did not use open PR #110 as evidence.

## Overall decision

**REQUIRE MORE TESTS (narrow).** The bounded H5 architecture is sound, and I found no product correctness defect in the service boundaries, purchase transaction, idempotency, sale-gate protocol, Identity introspection or gateway internal-route blocking. One central evidence claim is overstated, though: the tests do not prove the locks that serialize purchase against unpublish and zone creation against publish (F-001).

Required before acceptance:

1. Make the two race tests discriminating, so that each fails when its `FOR UPDATE` is removed. Record the green CI run on `main`.

When condition 1 is met, my decision becomes **ACCEPT BOUNDED H5 WITH CONDITIONS**. The conditions before the OpenSpec archive are:

2. Fix the H5 spec into delta format so that `openspec validate h5-gateway-stage-i-cutover --strict` passes, and add the change to the CI `openspec` job (F-005). Move the unmet "tested runbook / safe rollback" SHALL into a follow-up change (row 2).
3. Either fix F-002 (return 401 with `WWW-Authenticate`) and F-003 (forward `X-Request-ID` to Events), or list both as known limitations in `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md`.
4. Record F-004 and the stale ADR status lines as follow-up work.

Production cutover remains **NO-GO**, as the team decided.

## Commands run (outcomes)

- `git -C <repo> log/rev-parse origin/main` → `ca40c925…`, tree `79c41518…`.
- Blob-hash comparison of the snapshot against `git ls-tree -r ca40c92` → 432/432 match, 0 mismatches (before and after the runs).
- `gh pr view` for 109, 105, 101, 103, 91, 93, 94, 82, 92 → as reported above. `gh run view` for 45660017482, 45655559719, 45658053960, 45638495479, 45643247635 → `success`, 12/12.
- `gh run list --branch main` and `gh run view 45674318417` → push run `success`, 12/12.
- Ledger loop over 15 PRs and runs → 15/15 MATCH.
- `gh api …/actions/jobs/<id>/logs` → CI ticketing 117 passed, events 158 passed, identity 30 passed.
- `git diff --stat ff3c3a4 ca40c92` → 5 files, docs and tasks only.
- Identity: `ruff check .` exit 0; `mypy identity` exit 0; `alembic upgrade head` exit 0; `pytest -q` → 30 passed, exit 0. Run against a disposable PostgreSQL 16 container, since removed.
- Events: `ruff` exit 0; `mypy events_service` success; `pytest -q -rs` → 158 passed, exit 0; `alembic upgrade head` exit 0.
- Ticketing: `ruff` exit 0; `mypy ticketing_service` success; `pytest -q -rs` → 117 passed, exit 0; `alembic upgrade head` exit 0.
- Standalone nginx 1.27-alpine with `gateway/three-service-preview.conf`, `nginx -t` ok. 18 probes with `curl --path-as-is`: every internal variant got 404 JSON or 503, and only public routes were proxied. Container removed.
- `python work/repro/repro_ticketing_http.py` → Identity 401 becomes Ticketing 403, no `WWW-Authenticate`; Events hop `X-Request-ID=None`; exit 0.
- Identity `Settings()` with no token → `ValidationError string_too_short`.
- Purchase-lock mutant: race tests 15/15 pass; full suite 117 passed.
- Zone-lock mutant: race tests 15/15 pass; full suite 117 passed.
- `python work/repro/repro_locks.py` → real code: OK. `mut-gate`: VIOLATION. `mut-zone`: opener committed while the zone writer's transaction was open.
- Architecture mutants with `import sqlalchemy` in `events_service/publication.py` and `ticketing_service/no_sales_close.py` → `test_architecture.py` 1 passed each.
- `npx @fission-ai/openspec@2.1.1 validate h5-gateway-stage-i-cutover --strict` → exit 1, no deltas.

Artifacts (scratch, not committed): `work/repro/repro_ticketing_http.py`, `work/repro/repro_locks.py`, `work/mut-gate/`, `work/mut-zone/`, `work/mut-arch*/`, `work/ci/job-*.log`. These paths are relative to `/tmp/claude-1000/s/932520922685/scratchpad/h5-review/`.
