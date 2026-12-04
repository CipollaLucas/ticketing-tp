# H5 Gateway and architecture completion checklist

## Design and contracts

- [x] Identify Identity-only gateway limitations in main and document precise closure scope.
- [x] Record safety boundaries: Legacy remains untouched; separate opt-in preview; no payment/production cutover.
- [x] Inventory current public endpoints and compare service OpenAPI contracts with frontend calls (PR #100: twelve React methods/routes, not complete schema/error parity).
- [x] Agree route ownership and collision handling for /events and /events/{id}/orders (PRs #84, #89, #100; NGINX route precedence validated in isolated H5).

## Implementation (subsequent PRs under this change)

- [x] Implement full opt-in Gateway config with no Legacy fallback and no internal API exposure (isolated PR #84).
- [x] Add isolated Compose with Gateway + Identity + Events + Ticketing + independent DBs (PRs #84, #90).
- [x] Add scoped disposable-UAT Gateway route/security tests: upstream ownership, bearer forwarding, fail-closed private routes, 404/503 and no reflected fake internal token (PRs #90, #100, #105; run 45660017482). Not full penetration testing or proof that all response variants contain no secrets.
- [x] Add HTTP bitacora/timing validation across gateway/services (PRs #91, #93; publication trace, not all RPCs).
- [x] Execute three-role Stage I end-to-end API and React journeys while Legacy is stopped (PRs #90, #94, #95).
- [x] Verify isolated-UAT oversell/idempotency, purchase-vs-unpublish races, simulated lost ACK/retries, app restart and DB restore as separate evidence lines (H4/H5 CI; #90, #96, #97, #101, #103; see final evidence register). This is not a crash-during-commit or full cluster recovery guarantee.
- [x] Reconcile umbrella migration OpenSpec tasks with actual PR/test evidence (verified CI run register in docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md; remaining work stays open).

## Completion

- [x] Record exact CI run IDs, tests, limitations and required team decisions (docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md; explicit team acceptance still pending).
- [x] Verify H5 implementation/evidence PRs including #106 merged with green CI; project owner separately approved the bounded academic acceptance on 2026-11-25 (technical/QA independent reviews remain pending; see docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md).
- [x] Archive this change after acceptance, not during planning. Archived 2026-12-04 in [#115](https://github.com/CipollaLucas/ticketing-tp/pull/115) after the AI-agent re-review accepted bounded H5 (technical: with conditions; QA: accept), [re-review](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/evidencias/2026-12-04-h5-agent-rereview/README.md); decision in `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`.

## Evidence note (reconciled 2026-11-25)

See `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md` for real successful GitHub Actions run IDs, commit SHAs and limitations. PR #92 was not merged; PR #101 replaced and resolved its concurrency fix in current `main`. Completed items above denote only implementation verified in disposable H5 CI, not a production cutover.

**Still unchecked:** exhaustive route/error behavior, full post-write Legacy cutover/backfill/rollback dry-run (current #99 simulates only the decision guard), formal QA/technical sign-off, and archive decision. Fault injection #103 tests an artificially lost HTTP ACK, not a TCP disconnect or crash during commit. These must be satisfied or explicitly dispositioned in an acceptance review. Real production cutover remains a distinct NO-GO requiring separate approval.

## Reconciliation update: lost-ACK dependency

PR #82 remained unmerged and was closed as superseded by merged PR #103. Run [45658053960](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45658053960) has twelve successful jobs, including `h4-three-service-live` (simulated lost publish/unpublish acknowledgement after Ticketing commit) and `h5-gateway-stage-i` (without the H4 fault proxy). See `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md` for accurate limitations. No automation or document may mark production cutover approved.

## Acceptance review checkpoint (2026-11-25)

PR #105 is merged at `ff3c3a49fa01897a0921cbc4d1363698fa52712f`; [CI run 45660017482](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45660017482) passed all twelve jobs, including H5 route security probes. See `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md` for the explicit review agenda and scope dispositions. The unchecked rollback dry-run, final approval, archive, and separate production cutover authorization **remain unchecked**; this branch does not approve or archive anything.

## Owner acceptance and archive preparation

On 2026-11-25, the project owner explicitly accepted the **bounded academic H5 architecture** and its stated limitations. This approval does **not** constitute independent QA review, green-light the operational rollback/backfill task, or authorize production cutover. The remaining unchecked tasks retain their actual state; see `docs/H5-OPENSPEC-ARCHIVE-READINESS.md` for the controlled archive procedure and deferred follow-up. Only archive after the required independent review/explicit disposition, without rewriting missing tests as passed.

## Review result (2026-12-04)

Two AI agents (Claude Opus 5.5) reviewed `main` at `ca40c92` in the orq-lite `critic` (technical) and `qa` roles; they are not human team members. Technical: REQUIRE MORE TESTS, because the race tests do not detect removal of the gate-row locks (F-001). QA: ACCEPT BOUNDED H5 WITH CONDITIONS. Both confirm the five scope dispositions. Evidence: [docs/evidencias/2026-12-04-h5-agent-review/](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/evidencias/2026-12-04-h5-agent-review/README.md). The archive task above stays unchecked until F-001 and the archive conditions in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112) are met.

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Produce operational rollback/backfill checklist; validate dry-run on disposable data. — Descoped 2026-12-04: the checklist exists as a runbook ([#98](https://github.com/CipollaLucas/ticketing-tp/pull/98)) and [#99](https://github.com/CipollaLucas/ticketing-tp/pull/99) rehearses the abort guard on synthetic data, but no real backfill/rollback dry-run was done. Deferred in [docs/H5-OPENSPEC-ARCHIVE-READINESS.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-OPENSPEC-ARCHIVE-READINESS.md) (Deliberately deferred scope); owner-accepted deferral in [docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md).
- Obtain explicit separate approval to activate any production cutover. — Descoped 2026-12-04: not requested; production cutover is NO-GO ([docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md)).
- Spec clause "SHALL provide a tested runbook for data migration, backup/restore and safe rollback" (requirement "Cutover is reversible and explicitly authorized"). — Moved out of this delta 2026-12-04 by h5-review-conditions: H5 did not deliver a tested runbook, and the AI technical review asked that the archive not declare an unmet requirement. It belongs to the Legacy migration, tracked in [#66](https://github.com/CipollaLucas/ticketing-tp/issues/66), which the team closes when the migration is ready.
