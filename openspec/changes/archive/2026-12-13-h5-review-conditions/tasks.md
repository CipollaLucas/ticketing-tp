# Tasks

## 1. Race tests prove the sale-gate row lock (F-001)

- [x] 1.1 Add a test helper that records the competitor's `pg_backend_pid()` in its own transaction and polls `pg_locks` until that PID has an ungranted lock (every 50 ms, at most 10 s). It fails with a message that names the missing gate-row lock. Verify with a unit check that it raises on a PID that never waits.
- [x] 1.2 Rewrite `test_purchase_holds_same_gate_lock_until_commit_before_close` and `test_purchase_commits_first_no_sales_close_refuses_and_keeps_gate_open` to release the purchase only after the close is seen waiting. Verify that both pass against PostgreSQL 16 with `TEST_POSTGRES_URL`.
- [x] 1.3 Rewrite `test_gate_open_wins_over_zone_creation_without_reset` the same way. Verify that it passes.
- [x] 1.4 Apply each mutant in `docs/evidencias/2026-12-04-h5-agent-review/critic-artifacts/lock-mutants.diff` to a scratch copy and run the three tests 15 times per mutant. Verify that each test fails under its mutant, passes 15/15 on the real code, and record the results in `docs/evidencias/2026-12-04-h5-agent-rereview/lock-mutant-runs.txt`.

## 2. 401 for a rejected bearer in Ticketing (F-002 / F-QA-01)

- [x] 2.1 Add `PurchaseAdmissionUnauthenticated` and raise it when Identity answers 401. Keep `PurchaseAdmissionDenied` for a non-customer role and an ineligible event. Verify in `test_purchase_admission.py`.
- [x] 2.2 Map the new exception to 401 with `WWW-Authenticate: Bearer` and `Cache-Control: no-store` in `purchase_http.py` (both purchase routes) and `customer_tickets_http.py`. Add the same challenge to the missing-bearer 401. Verify in `test_purchase_http.py` and `test_customer_tickets_http.py` that a rejected token gives 401 with the header and no writes, and that a non-customer gives 403. Update any test that asserted 403 for a rejected token, and list it in the PR.

## 3. Correlation ID on the Events hop (F-003 / F-QA-02)

- [x] 3.1 Store the logged correlation ID in `request.state.request_id` in `http_audit.py`. Verify in `test_http_audit.py` that a handler sees the sanitized incoming ID, or the generated one.
- [x] 3.2 Pass that ID to Identity and Events, replacing the raw header reads:
  - `purchase_admission.customer` and `public_event`;
  - `inventory_http.PublishedEventVerifier`;
  - the handlers in `purchase_http.py`, `customer_tickets_http.py` and `zone_configuration_http.py`.

  Verify with transport-mocked tests that each outgoing call carries `X-Request-ID`, and that an unsafe incoming value is never forwarded.
- [x] 3.3 Extend `scripts/verify_h5_correlation.py` to require the purchase's correlation ID in the Events log. Verify by running it against the local H5 stack after the smoke. Verified in CI instead of locally ([run 47387776577](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47387776577), job `h5-gateway-stage-i`), because the local Legacy frontend holds port 5173, which the UAT hardcodes.

## 4. Real administrator journey in CI (F-QA-03)

- [x] 4.1 In `services/ticketing/h5_gateway_smoke.py`, replace the customer-to-customer no-op as follows:
  - register a disposable account through the Gateway;
  - change its role to `event_owner` as administrator, and check `/api/v1/auth/me` and that `GET /api/v1/owner/events` answers 200 where it answered 403;
  - set the role back to `customer`, and check that both return to their previous result.

  Verify by running the smoke against the local H5 stack. Verified in CI instead of locally ([run 47387776577](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47387776577), job `h5-gateway-stage-i`), because the local Legacy frontend holds port 5173, which the UAT hardcodes.
- [x] 4.2 In `scripts/h5_react_browser_uat.py`, register a disposable account through the Gateway. As administrator, change its role to "Organizador" in the "Asignación de rol" form. Check the confirmation message, then confirm the role through the API. Verify by running the Chromium UAT against the local H5 stack and saving the screenshot. Verified in CI instead of locally ([run 47387776577](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47387776577), job `h5-gateway-stage-i`), because the local Legacy frontend holds port 5173, which the UAT hardcodes.

## 5. H5 spec and documentation

- [x] 5.1 Edit `openspec/changes/h5-gateway-stage-i-cutover/specs/gateway-stage-i/spec.md`:
  - keep only "cutover disabled by default" in "Cutover is reversible and explicitly authorized";
  - add the Ticketing→Events correlation scenario;
  - make the three-role scenario require a role change that is then observed.

  Add the removed clause to the H5 "Descoped / deferred" section, with a link to #66. Verify with `openspec validate h5-gateway-stage-i-cutover --strict`.
- [x] 5.2 Comment on #66 with the moved runbook requirement, and open an issue for F-004 (in Spanish, unassigned). Verify that both links resolve.
- [x] 5.3 Update `docs/API-ETAPA-I.md` or the H5 docs wherever they describe the Ticketing 403 for a rejected token or the correlation scope. Verify with `grep` that no H5 doc still states the old behavior.

## 6. Verification, re-review and acceptance

- [x] 6.1 Run Ruff, mypy and `pytest -q -rs` in `services/ticketing` with `TEST_POSTGRES_URL`, then the local H5 stack (smoke, correlation check, Chromium UAT). Verify that all pass and record the commands and results in the PR. Local: `ruff check .` and `mypy ticketing_service` pass; `pytest -q -rs` with PostgreSQL 16 gives 126 passed. H5 stack: [run 47387776577](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47387776577) passed 12/12, including the smoke, the publish and purchase correlation and the Chromium UAT.
- [x] 6.2 Open the PR (base `chore/stage-i-openspec-closure` until #110 merges) with "Closes #112, #33, #34", and verify that its CI run is green. PR [#115](https://github.com/CipollaLucas/ticketing-tp/pull/115), opened against `main` instead, because CI only runs for PRs to `main`; its diff includes #110's commits until #110 merges. CI on `7bc4e17`: [run 47388276636](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47388276636), 12/12 green.
- [x] 6.3 Dispatch the orq-lite `critic` and `qa` re-reviews on the PR head. The two agents run independently, with the #112 conditions and the mutants. Verify that both `review-result@2` files pass `orq-lite flow check-result`, and save the reports under `docs/evidencias/2026-12-04-h5-agent-rereview/`. Done at `7bc4e17`: technical ACCEPT BOUNDED H5 WITH CONDITIONS (`warn`), QA ACCEPT BOUNDED H5 (`approve`); both files `valid`.
- [x] 6.4 If both reviews accept, update the following and verify that the decision record shows the new decisions and that no doc still says H5 is waiting on #112:
  - `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`: formal decision rows, checklist and archive line;
  - `README.md`;
  - `docs/BITACORA.md`.

  If either review does not accept, record the result, leave H5 active and stop before 7. Both accepted. The technical review's conditions are recorded in the decision record; the zone-creation challenge it asked for was added in `3a4d480`.

## 7. Archive H5 and the umbrella change

- [x] 7.1 Check the archive task in `h5-gateway-stage-i-cutover` and in `microservices-hexagonal-migration`, with a link to the acceptance. Run `openspec archive` for both. Verify that `openspec/specs/gateway-stage-i/spec.md` exists with a written Purpose, and that `openspec validate --all --strict` and `openspec validate --archived` pass. Archived as `openspec/changes/archive/2026-12-04-h5-gateway-stage-i-cutover/` and `.../2026-12-04-microservices-hexagonal-migration/`; the new main specs are `gateway-stage-i` and `hexagonal-modules`, both with their Purpose. `validate --all --strict`: 25 passed; `validate --archived`: 24 passed.
- [x] 7.2 Update links that point to the two changes' old paths. Verify with `grep -rn "changes/h5-gateway-stage-i-cutover\|changes/microservices-hexagonal-migration"` outside the archive, and push. Verify that CI is green. Links in `docs/H5-ZONE-CONFIGURATION-PREVIEW.md`, `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md` and `docs/H5-OPENSPEC-ARCHIVE-READINESS.md` now point to the archive. The grep still matches only historical references: the review evidence (reports, `critic*.json`, tree snapshots), this change's design and task 5.1, and `stage-i-openspec-closure` task 7.1. CI on `28f8bb1`: [run 47392004361](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47392004361), 12/12 green.

## Workflow follow-up

- Deviation (2026-12-13): #115 was approved on GitHub by CipollaLucas and squash-merged (`f887a3d`) before the archive commit was added, so this change is archived in the follow-up PR `chore/openspec-archive-stage-ii`, with `validate --all --strict` and `--archived` (2.1.1).
- If #110 merges before this PR, rebase onto `main` (`git rebase --onto origin/main chore/stage-i-openspec-closure`) and re-run CI.
- After the merge, confirm that #112, #33 and #34 closed.
