# H5 — Cutover, abort and rollback runbook

**Decision 2026-12-14: GO for deployment of this TP with synthetic data**, explicitly authorized by the project user after the [disposable rehearsal](evidencias/2026-12-14-legacy-rehearsal-automated.md). The authorization does not claim a deployment took place or that real-data migration and payments were tested. The H5 rehearsal environment remains disposable.

## Required preflight and approvals

- Name incident commander, application owner, database owner and QA approver. Record exact release SHA, CI run IDs, environment, time window, RPO/RTO, backup hashes and an explicit separate GO/NO-GO decision.
- Freeze or coordinate existing writes. Inventory public routes, owner service and HTTP authorization; confirm no Legacy fallback or exposed internal endpoints.
- Verify each service migration in its own PostgreSQL database, service credentials, health, bounded HTTP timeouts and request-ID latency/audit logs.
- Compare Legacy and target identity/role mappings, event lifecycle, zones/seats, confirmed orders and tickets with read-only reports; reject missing, duplicate and mismatched records.
- Capture and verify three independent recoverable backups. Existing isolated `pg_restore` table-count checks do not establish row-level parity or an application run using restored DBs.
- Re-run concurrency, idempotency, publish-vs-zone, auth-denial, restart, restore, real Chromium and three-role HTTP UAT, documenting version and CI evidence. Treat omitted/unknown cases as blockers.

## Data migration and cutover constraints

Production backfill of users, sessions, orders, tickets and events is **out of scope** for the current H5 implementation. Design a separate, approved procedure with deterministic ID mappings, source fingerprints, replay-safe checkpoints, reconciliation reports, session policy and a verified single-writer/write-freeze mechanism.

The synthetic TP deployment has GO by the 2026-12-14 decision. A real-data migration would require its own validated procedure and authorization. A [disposable synthetic rehearsal](evidencias/2026-12-14-legacy-rehearsal-automated.md) has since exercised snapshot restore, service-by-service migration, a purchase and reconciliation into restored Legacy. It does not establish production readiness.

## Future rollout procedure — only after separate authorization

1. Freeze writes or activate a proven single-writer protocol; take consistent source snapshots.
2. Reconcile counts, IDs, authorizations, sold-ticket ownership and stock invariants. Stop on discrepancies.
3. Start approved independent services and Gateway with commercial flags **off**, then validate health, logs, protected routes and shared request IDs.
4. With authorization, switch a bounded fraction of traffic while preserving single-writer semantics. Never silently dual-write or fall back to Legacy.
5. Monitor latency, errors, failed Identity/Events dependencies, oversell, replay conflicts, confirmed orders and ticket visibility. Record explicit promotion/abort gates.

## Rollback decision matrix

| Condition | Before any new-system write | After new-system writes |
| --- | --- | --- |
| Gateway, DNS or app fails | Keep new flags off and retain verified Legacy entrypoint | Freeze new writes, keep all target records and reconcile before changing routes |
| Authentication/ownership mismatch | Block rollout and fix mapping | Freeze, preserve evidence, reconcile identities and ownership |
| Stock/order discrepancy | Abort without switching | Freeze, examine idempotency keys, versions and confirmed tickets; reconcile |
| Lost logging or backups | NO-GO | Stop expansion, preserve existing data/logs; incident commander decides next safe action |

**After the first new-system write, reverting DNS or NGINX to Legacy alone is unsafe.** Legacy may not contain those orders, and switching back can cause double sales. Never restore an older database snapshot over a database containing newer confirmed purchases. Define forward reconciliation/compensation with review, not automatic revert.

## Disposable dry-run

Build a synthetic Legacy fixture and three fresh independent target DBs. Exercise pre-write abort; then a confirmed-ticket write followed by an abort. Verify writes halt and unsafe Legacy reversion is rejected. Reconcile all IDs, counts and tickets, validate repeat-key replay and publish the discrepancy report. No production data or credentials.

The automated rehearsal meets this scenario in the bounded synthetic setup documented in its [evidence](evidencias/2026-12-14-legacy-rehearsal-automated.md). The project user subsequently gave **GO for the synthetic TP deployment**. The evidence records the limits of that decision.

## Completion decision

Record per-service/gateway SHA, exact CI run links, backups/checksums, reconciliation results, residual risks, approved scope and signatories. Missing approval means NO-GO. Even if the H5 architecture change is archived after review, production migration and payment/cutover remain separately gated.

## Issue #66 rehearsal record

The original November inventory is historical. Identity contract parity (#67),
Events and inventory (#69–76, #85, #87), purchase and reads (#79, #80, #86,
#89), Gateway HTTP and browser UAT (#90, #94, #95) are integrated. The
[H5 acceptance decision](H5-TECHNICAL-ACCEPTANCE-DECISION.md) records what
was accepted. Production migration, restore reconciliation and post-write
rollback remain tracked in [#66](https://github.com/CipollaLucas/ticketing-tp/issues/66).

Use one disposable Legacy source and three new disposable target databases.
Record release SHA, schema revisions, snapshot identifier, checkpoint and
writer identity at every transition. Use synthetic records for a customer,
owner and administrator, including a revoked session, a numbered seat and a
general-admission purchase. Keep backup contents, passwords and tokens out of
the evidence bundle.

| Rehearsal step | Evidence required to proceed |
| --- | --- |
| Freeze Legacy and restore a copy | Show that attempted writes fail during the freeze. Record source backup checksum, restore log and a successful application read from the restored copy. |
| Backfill Identity, Events and Ticketing | Compare stable IDs, role and session revocation policy, event owner and publication state, gate state, seat assignment, capacity, order totals and ticket ownership. Report missing, extra and differing records separately. |
| Interrupt and resume the backfill | Save the last durable checkpoint, rerun the interrupted batch twice and compare the same business fields. Any duplicated key, missing relationship or stock delta blocks the rehearsal. |
| Abort before the first target write | Demonstrate that the target rejected writes, restore the original routing in the disposable environment and verify the source still serves the baseline. |
| Abort after a target purchase | Capture the order, tickets, idempotency key and resulting stock. Freeze both writers. Reconcile the delta into the isolated Legacy copy and demonstrate that retrying the purchase returns the original order, the seat remains unavailable and the customer can retrieve the tickets. |
| Decide | Attach anonymized discrepancies, HTTP observations, counts, checksums and named reviewers. Missing evidence or a mismatch leaves the decision at NO-GO. The 2026-12-14 decision authorizes the synthetic TP scope; a real-data rollout requires its own decision. |

The [three-database restore verifier](../scripts/verify_h5_three_db_restore.py)
and [abort guard rehearsal](H5-ABORT-DECISION-REHEARSAL.md) supply partial
evidence. Neither performs the Legacy backfill or replays target writes into
a restored Legacy database. The separate synthetic rehearsal now exercises those
operations within its documented limits. The project user authorized the synthetic TP deployment on 2026-12-14.
