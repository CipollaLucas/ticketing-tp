# Proposal: h5-review-conditions

## Why

On 2026-12-04 two AI agents reviewed H5 in the orq-lite `critic` (technical) and `qa` roles, and the team decided that these reviews count as the independent review the H5 decision record asks for. QA accepted bounded H5 with conditions. The technical review asked for more tests first, so `h5-gateway-stage-i-cutover` and the umbrella `microservices-hexagonal-migration` are still active in OpenSpec ([#112](https://github.com/CipollaLucas/ticketing-tp/issues/112), evidence in `docs/evidencias/2026-12-04-h5-agent-review/`).

The team wants H5 accepted and archived for the Stage I delivery on 2026-12-04. This change meets the conditions in #112 so that a re-review can accept H5.

## What Changes

**F-001 (blocking): the race tests must prove the gate-row lock.** Today the PostgreSQL race tests release the lock holder without checking that the competitor waits on that lock, and the final state they assert is the same with or without the lock. Removing either `FOR UPDATE` on the sale-gate row leaves them green. The three race tests will hold the lock until PostgreSQL reports the competitor waiting on a lock, and fail if it never waits:
- purchase vs. close;
- purchase vs. no-sales close;
- gate opening vs. zone creation.

Each test must fail with the reviewer's lock mutants and pass on the real code.

**F-002 / F-QA-01: 401 for a rejected bearer.** When Identity rejects the token, Ticketing answers 401 with `WWW-Authenticate: Bearer`, as Identity, Events and the Stage I contract (`docs/API-ETAPA-I.md`) do. Today it answers 403. A valid session without the customer role keeps getting 403. This covers `POST /api/v1/orders`, `POST /api/v1/events/{id}/orders` and `GET /api/v1/me/tickets`.

**F-003 / F-QA-02: correlation on the Events hop.** Ticketing forwards the request's correlation ID to Events when it checks a purchase or an inventory read. It forwards the ID that its audit log recorded, which is either the sanitized incoming `X-Request-ID` or the one it generated. Today Ticketing does not forward the header to Events, and it forwards the raw incoming header to Identity.

**F-QA-03: a real administrator journey in CI.**
- The Gateway smoke changes a user's role to `event_owner`, checks the new role through Identity and the new permissions, and restores the role.
- The Chromium UAT changes a role through the administrator's form and checks the confirmation.

**H5 spec, runbook requirement.** The H5 delta requires "a tested runbook for data migration, backup/restore and safe rollback", and H5 did not deliver it (production cutover is NO-GO). That clause moves out of the H5 delta into the Legacy migration follow-up tracked in [#66](https://github.com/CipollaLucas/ticketing-tp/issues/66), which the team will close when the migration is ready. The requirement to keep cutover disabled by default stays.

The H5 delta also gets explicit scenarios for the Ticketing→Events correlation and the administrator's role change.

**Re-review and archive:**
- After CI is green, the AI technical and QA reviews run again on this branch.
- If they accept, `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md` records the decision.
- `h5-gateway-stage-i-cutover` and `microservices-hexagonal-migration` are archived in this change's PR.
- Issues #112, #33 and #34 are closed when the PR merges.

**Out of scope.** F-004, the hexagonal gaps in zone configuration and the architecture tests, becomes its own issue. Production cutover stays NO-GO.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `sale-state-coordination`: the "Test gates before cutover" requirement adds that the lock-race tests must show the competitor waiting on the sale-gate row lock, and must fail if that lock is removed.
- `remote-identity`: the "Fail closed on invalid or unavailable Identity" requirement adds how Ticketing answers: 401 with a Bearer challenge for a token Identity rejects, and 403 only for an authenticated account without the required role.

The H5 delta (`gateway-stage-i`, still in the unarchived H5 change) is edited in place before it is archived. It is not a delta of this change.

## Impact

- **Code:** `services/ticketing/ticketing_service/`:
  - `purchase_admission.py`, `purchase_http.py` and `customer_tickets_http.py` (401 mapping and correlation);
  - `http_audit.py` (exposes the request's correlation ID to handlers);
  - `inventory_http.py` and `zone_configuration_http.py` (forward the ID).
- **Tests:**
  - `services/ticketing/tests/`: the three race tests, plus unit and HTTP tests for 401 and the forwarded header;
  - `services/ticketing/h5_gateway_smoke.py` and `scripts/h5_react_browser_uat.py`.
- **API:** the Ticketing purchase and ticket-list endpoints answer 401 instead of 403 for a rejected token. This applies only to the opt-in H5 services. Legacy is not touched. React already shows its expired-session message for 401 (`frontend/src/coreApi.ts:43`).
- **OpenSpec:**
  - this change;
  - the H5 delta, edited in place;
  - the archive of `h5-gateway-stage-i-cutover` and `microservices-hexagonal-migration`, which creates `openspec/specs/gateway-stage-i/`.
- **Docs:**
  - `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md` and a new re-review evidence folder under `docs/evidencias/`;
  - `README.md` and `docs/BITACORA.md`.
- **Dependencies:** none.

## Rollback plan

- **Runtime:** the changes live only in the opt-in Ticketing service, which is disabled by default and not used by Legacy. Reverting the PR restores the previous status codes and headers. No schema, migration or data changes.
- **Tests and CI scripts:** reverting restores the previous tests. The new waits are bounded, so a hang shows up as a test failure, not a stuck CI job.
- **OpenSpec archive:** a `git revert` of the archive commit moves the two changes back to `openspec/changes/` and removes the `gateway-stage-i` main spec. `openspec validate --all --strict` must pass after a revert as well.
- **Acceptance record:** if the re-review does not accept, nothing is archived. The decision record keeps the new result, and H5 stays active.
