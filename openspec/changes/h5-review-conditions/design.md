# Design: h5-review-conditions

## Context

See `proposal.md` (Why) and the findings in `docs/evidencias/2026-12-04-h5-agent-review/`.

**Race tests.** The three race tests live in two files:
- `services/ticketing/tests/test_purchase_postgres.py` (purchase vs. close, and purchase vs. no-sales close);
- `services/ticketing/tests/test_zone_publish_race_postgres.py` (gate opening vs. zone creation).

They run in the `ticketing` CI job against a disposable PostgreSQL service (`TEST_POSTGRES_URL`). Each test pauses the lock holder on a `threading.Event`, starts the competitor, and releases the holder immediately. The competitor usually reaches its query after the holder has committed, so the test never observes contention.

**Correlation ID.** `http_audit.py` computes the correlation ID (the sanitized `X-Request-ID`, or a new one) but keeps it local to the middleware. Handlers read the raw header again:
- they forward it to Identity unsanitized;
- they do not forward it to Events (`purchase_admission.public_event`, `inventory_http.PublishedEventVerifier`).

`scripts/verify_h5_correlation.py` checks correlation in CI from the smoke log and the service logs.

**401 vs. 403.** `purchase_admission.customer` raises a single `PurchaseAdmissionDenied` for two cases: Identity answering 401, and an authenticated account with a role other than `customer`. `purchase_http.py` and `customer_tickets_http.py` map that exception to 403.

**Administrator journey.** In `h5_gateway_smoke.py`, the administrator sets the customer's role to `customer`, which changes nothing. `scripts/h5_react_browser_uat.py` only checks that the administrator sees the role form.

## Goals / Non-Goals

**Goals:**
- Race tests that fail when the gate-row lock is removed, without becoming slow or flaky in CI.
- Behavior changes limited to the opt-in Ticketing service.

**Non-Goals:**
- Refactoring zone configuration into the hexagon (F-004).
- Choosing an ADR-0011 option for the microservices' revocation window. Production cutover stays NO-GO.
- Changing Identity, Events, the Gateway or Legacy.

## Decisions

### D1. Detect the lock wait in PostgreSQL, not with timing

Each race test follows the same steps:
1. The competitor opens its own session and records `pg_backend_pid()` in the same transaction it will use for the operation.
2. The test polls `pg_locks` until that PID has a lock request with `granted = false`. It polls every 50 ms, for at most 10 s.
3. Only then does the test release the lock holder.
4. If the competitor finishes, or the deadline passes, without ever waiting, the test fails with a message that names the missing gate-row lock.

```mermaid
sequenceDiagram
    participant T as Test
    participant H as Lock holder (purchase / opener)
    participant C as Competitor (close / zone writer)
    participant PG as PostgreSQL
    T->>H: start
    H->>PG: SELECT sale_gates ... FOR UPDATE
    H-->>T: locked (paused before commit)
    T->>C: start
    C->>PG: SELECT pg_backend_pid()
    C-->>T: pid
    C->>PG: SELECT sale_gates ... FOR UPDATE (blocks)
    loop every 50 ms, at most 10 s
        T->>PG: SELECT ... FROM pg_locks WHERE pid = :pid AND NOT granted
    end
    T->>H: release
    H->>PG: COMMIT
    PG-->>C: lock granted
    C->>PG: re-reads the committed gate and decides
    T->>PG: assert final state
```

If the lock is removed, the competitor never appears in `pg_locks` as waiting. It either finishes early or keeps running without waiting, and the test fails at step 4.

**Alternatives considered:**
- **"The competitor has not finished after N seconds":** slow, and on a loaded runner a slow competitor looks like a blocked one.
- **`NOWAIT` or `lock_timeout` on the competitor:** changes the code under test.
- **Advisory locks:** they do not exercise the real row lock.

### D2. Separate "unauthenticated" from "forbidden" in the admission port

- `purchase_admission.customer` raises a new `PurchaseAdmissionUnauthenticated` when Identity answers 401.
- It keeps `PurchaseAdmissionDenied` for an authenticated account without the `customer` role, and for an ineligible event.
- The new exception does not subclass `Denied`, so an unchanged handler cannot map it to 403 by accident.
- Both HTTP adapters map it to 401 with `WWW-Authenticate: Bearer` and `Cache-Control: no-store`, matching Identity and Events (`events_service/commands.py`).
- The existing 401 for a missing bearer gets the same challenge header.

**Alternative considered:** pass Identity's status code through the exception. Rejected, because it leaks transport details into the application layer.

### D3. Pass the correlation ID explicitly

- The audit middleware stores the ID it logs in `request.state.request_id` before calling the handler.
- Handlers pass that value to the adapters, and each adapter sets `X-Request-ID` on its call to Identity or Events.
- `verify_h5_correlation.py` is extended to require the purchase's ID in the Events log.

**Alternative considered:** a `contextvars` variable read inside the adapters. Rejected: it is implicit, harder to unit test, and depends on context propagation into the threadpool that runs sync endpoints.

### D4. Use a disposable account for the role change

- **Smoke:** the smoke registers a fresh account through the Gateway. The administrator changes its role to `event_owner`. The smoke then checks:
  - `/api/v1/auth/me` shows the new role;
  - an owner-only route (`GET /api/v1/owner/events`) now answers 200 where it answered 403;
  - after the role is set back to `customer`, both checks return to their previous result.
- **Browser UAT:** the UAT registers another fresh account through the Gateway. The administrator enters its UUID in the "Asignación de rol" form and chooses "Organizador". The UAT checks the confirmation message "Rol de <username> actualizado a event_owner." and confirms the role through the API.

The seeded customer that later buys tickets is never touched.

**Alternative considered:** change the seeded customer's role and restore it. Rejected, because a failure between the change and the restore would break the purchase steps that follow.

### D5. Move the runbook clause out of H5 before archiving

- Edit `openspec/changes/h5-gateway-stage-i-cutover/specs/gateway-stage-i/spec.md` so that "Cutover is reversible and explicitly authorized" keeps only "cutover disabled by default".
- Add a scenario for the Ticketing→Events correlation under "HTTP audit includes timing and outcome".
- Make the three-role scenario require a role change that is then observed.
- List the removed clause in the H5 change's "Descoped / deferred" section, with a link to #66.
- Add the requirement to #66 as a comment.

### D6. Re-review, then archive

**Re-review.** Once the PR's CI is green, two fresh agents review the branch head, in the orq-lite `critic` and `qa` roles, without seeing each other's work.
- They check each #112 condition, including running the lock mutants against the new tests.
- They decide on H5 acceptance.
- Their reports and `review-result@2` files go to `docs/evidencias/2026-12-04-h5-agent-rereview/`.

**If both accept:**
- Update `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`.
- Check the H5 and umbrella archive tasks.
- Run `openspec archive` for both and validate.
- This change archives itself only after the PR is approved, as `AGENTS.md` requires.

### D7. Stack on #110

This branch starts from `chore/stage-i-openspec-closure` (#110), because the H5 delta restructure and the strict OpenSpec CI job live there. The PR targets `main`, because CI only runs for PRs to `main`, so its diff includes #110's commits until #110 merges; it is then rebased onto `main`.

## Risks / Trade-offs

- **A slow runner makes the lock-wait poll time out on correct code.** → The 10 s limit is far above the normal wait, which is milliseconds. A timeout names the scenario, and CI already runs this job on a dedicated PostgreSQL service.
- **Existing tests assert 403 for a rejected token.** → They encode the bug. Update them and list each one in the PR.
- **`verify_h5_correlation.py` depends on log formats.** → Change only what it requires for the Events hop, and run it locally against the H5 stack before pushing.
- **The re-review does not accept.** → Nothing is archived. The result is recorded and the remaining findings stay in #112.
- **#110 merges with a squash while this PR is open.** → Rebase with `git rebase --onto origin/main chore/stage-i-openspec-closure` and re-run CI.
- **Time: the Stage I delivery is today.** → F-001 and the spec move are the blocking items and go first. F-002, F-003 and F-QA-03 are small and follow.

## Migration Plan

There is no data or schema migration. To deploy, merge the PR; the H5 services stay opt-in. Rollback is described in `proposal.md`, "Rollback plan".
