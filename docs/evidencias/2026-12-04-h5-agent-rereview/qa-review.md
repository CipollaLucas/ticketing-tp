# H5 QA re-review (orq-lite `qa` role)

**Date:** 2026-12-04
**Reviewed revision:** `7bc4e17a32a7d4396995f694697ad8c4aaf7958f` (`fix/h5-review-conditions`, draft PR #115), tree `215c1049…`. Snapshot made with `git archive`; 519/519 files blob-identical (`git hash-object`); sha256 of the archive `39ff6b6a…75bb`.
**Previous QA review:** `ca40c925`, ACCEPT BOUNDED H5 WITH CONDITIONS (F-QA-01, F-QA-02, F-QA-03; issue #112).

## Decision

**H5: ACCEPT BOUNDED H5** as an academic proof of concept. QA attaches no conditions.
**Production cutover: NO-GO** (unchanged).
review-result@2: `status=complete`, `decision=approve`, `approved=true`. All three earlier findings are **resolved**, and no new defects were found.

The technical review's F-001 (lock-race tests) is outside QA scope. I did not run those PostgreSQL tests locally. The only evidence I have for them is the green `ticketing` job in CI run 47388276636.

## Environment

- Docker Compose project `h5-qa-rereview` with the three H5 overlays. Disposable credentials came from `openssl rand`. The Gateway was published on 127.0.0.1:8091, which was free beforehand.
- Host Python 3.12.13.
- Playwright 1.56.0 Chromium, reusing the venv and browsers from the previous QA run.
- Vite 6.4.6 on 127.0.0.1:5183 (`--strictPort`), with `VITE_API_PROXY_TARGET=http://127.0.0.1:8091`. A probe request showed up in the Gateway log, which confirms the proxy pointed at H5.
- Legacy was not started. The user's containers were not touched.

## Steps and exit codes

CI job `h5-gateway-stage-i`, all exit 0: (1) static contract; (2) build 4 images; (3) 3 DBs healthy; (4) alembic x3 + H3 seed + H5 admin seed; (5) services + Gateway, no Legacy; (6) contract + React/OpenAPI (copy), 12 operations; (7) `nginx -t`; (8) smoke, 8 PASS lines incl. real role change and revoked-token 401; (9) `verify_h5_correlation.py`, publish and purchase traces in 4 logs; (10) Chromium UAT (copy, BASE 5183); (11) restart + Gateway recreate; (12) `verify_h5_restart.py`; (13) 3-DB offline restore (copy); (14) abort-guard unittest, 6 OK; (15) abort dry run (copy). CI run 47388276636 on `7bc4e17`: 12/12 jobs success.

Extra: (16) Gateway probes `qa-tools/probes.py` exit 0, 42/42; (16b) direct in-network Ticketing correlation probe; (17) Events outage `qa-tools/events_down.py` exit 0, 10/10; (18) Ticketing changed-area tests 59 passed, 2 mutants each fail 2 tests; (19) clean-up: `down -v` exit 0, images removed, ports free.

## Per-finding verdicts

### F-QA-01: RESOLVED

Calls went through the Gateway with an invalid token (`forged.jwt.value`), a revoked token (a fresh customer after logout), and no token. I called each of:

- `POST /api/v1/orders`
- `POST /api/v1/events/{id}/orders`
- `GET /api/v1/me/tickets`

All 9 calls returned **401** with `WWW-Authenticate: Bearer`, `Cache-Control: no-store` and the detail "Invalid or expired credentials". For comparison, Identity `/auth/me` returns 401 + Bearer for the same revoked token.

event_owner and administrator tokens on the same 3 endpoints returned **403** "Customer role required" in all 6 calls, with no challenge header.

Nothing changed in the data:
- Stock was 5 before and 5 after.
- `orders`/`tickets`/`order_items` row counts were 2/2/2 before and after all 15 calls.
- A valid customer then got 201 on both purchase routes.

Tests catch a regression at two levels:
- The CI smoke asserts 401 + Bearer for a revoked token.
- A unit mutant that maps the Identity 401 back to `PurchaseAdmissionDenied` makes 2 tests fail.

### F-QA-02: RESOLVED

The CI smoke purchase `20cb1d08…` appears in all four service logs:

| Log | Record | Duration |
|-----|--------|----------|
| Gateway | | `request_time=0.046` |
| Identity | introspect | 2.75 ms |
| Events | `GET /events/{id}` | 2.26 ms |
| Ticketing | `POST /orders` | 44.84 ms |

I made three more purchases through the Gateway:
- one with my own `X-Request-ID: qa-own-…`
- one with no ID
- one with an unsafe ID, `qa unsafe id with spaces`

Each returned ID was found in all four logs with a duration. NGINX always replaces the client's ID with `$request_id`, so none of the values I sent appear in any log.

To exercise Ticketing's sanitizer, I called Ticketing directly inside the disposable network:
- A safe ID, `qadirect…`, was forwarded to Identity and Events on the purchase, and to Events on the inventory read.
- An unsafe ID was replaced by a generated `2d274b08…`, and Identity and Events logged that generated ID. The raw value appears nowhere.

Tests catch a regression: a mutant that drops the ID from the purchase's Events hop fails 2 HTTP tests.

### F-QA-03: RESOLVED

- **Smoke:** promotes a probe account to event_owner, checks the new role through `/auth/me`, checks that `/owner/events` returns 200, restores the role, and checks that `/owner/events` returns 403 again.
- **UAT:** changes the role in the UI, then checks the confirmation banner and the probe's `/auth/me` (event_owner).
- **My own check through the Gateway** on a fresh account:
  - before: role customer, `/owner/events` 403
  - a customer trying the PATCH gets 403
  - administrator PATCH returns 200 event_owner
  - in the same session, `/auth/me` reports event_owner and `/owner/events` returns 200
  - a purchase by the promoted account now gets 403

## Regression boundaries

- **Last-unit race:** 12 parallel buyers for 1 unit gave 1×201 and 11×409. Stock ended at 0, and the database shows 3 units sold against a capacity of 3.
- **Same-key idempotency:** 10 parallel requests produced one 201, nine 200 replays and a single order. Stock went from 3 to 2.
- **Internal routes:** 7 probes through the Gateway all returned 404, including a real internal token and `..`, `%2e%2e`, `//` and `%69` path tricks.
- **Events down:**
  - A new purchase got 503 "Events unavailable", and nothing was written to the database.
  - A replay of an earlier key returned 200 with the same order and `Idempotent-Replayed: true`.
  - `/me/tickets` returned 200.
  - After Events came back, retrying the failed key gave 201, a second replay gave 200, there was exactly one new order, and stock went from 5 to 3.
- **Log scan:** every 5xx was intentional, and there were 0 tracebacks.

## Screenshots

- **`administrator.png`:** "H5 Administrator · administrator" with the Roles tab active. The green banner reads "Rol de h5uirole173822800025 actualizado a event_owner." The form shows UUID `f4707500-359f-…` and "Nuevo rol: Organizador". Identity logged `PATCH /admin/users/f4707500-…/role` with status 200.
- **`customer-ticket.png`:** "H3 Customer · customer" on Mis tickets, with two valid tickets in Zona general. One of them is the smoke's `b25be500-…`.
- **`owner-published.png`:** "H3 Owner · event_owner" with the banner "Evento publicado y disponible en el catálogo." and the event selector showing "(published)".

## Scope dispositions (`H5-TECHNICAL-ACCEPTANCE-DECISION.md`)

I confirm all five rows:

1. **Schema parity and fuzzing (defer):** CONFIRM. The 403-for-invalid-bearer deviation is now fixed. The HTML 504 from the Gateway during an Events outage (observed again) remains a known deviation.
2. **Cutover, backfill and rollback (defer):** CONFIRM. The "tested runbook / safe rollback" requirement has been removed from the H5 delta, and the follow-up is tracked in #66, which is open. "Cutover disabled by default" is still there.
3. **Restored-cluster correctness (defer):** CONFIRM. The restore with table counts passed again.
4. **Commit-boundary crash and TCP disconnect (defer):** CONFIRM. Not tested.
5. **Production rollout (exclude):** CONFIRM.

## Deviations

- Compose project `h5-qa-rereview`.
- Four scripts were run from copies; the diff is in `qa-artifacts/script-deviations.diff`:
  - three with the project name changed;
  - `h5_react_browser_uat.py` with `BASE` set to 5183.
- Vite ran on 5183 with `--strictPort`.
- I ran the restart step from `qa-tools/restart.sh`, which is the CI step body with the project name and `RUNNER_TEMP` changed.
- Python 3.12 on the host.
- Playwright was not installed with `--with-deps`; I reused the existing installation.

## Limitations

- I did not test expired tokens, only invalid and revoked ones.
- I could not test Ticketing's sanitizer through the Gateway, because NGINX overwrites the ID. I tested it with direct calls instead.
- I did not re-run F-001 race tests or `h4-three-service-live` locally; for those I rely on CI run 47388276636.
- I only spot-checked error-body parity.
- Scope of the checks:
  - no seat-numbered or multi-item orders;
  - no more than 12 parallel requests;
  - one host only.
- Browser coverage is Chromium only, with no accessibility review.
