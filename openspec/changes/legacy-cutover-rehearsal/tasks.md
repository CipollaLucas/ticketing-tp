## 1. Delivery

- [x] 1.1 Reconcile the historical issue baseline and specify the rehearsal
- [x] 1.2 Cross-check references and exercise the existing abort guard
- [x] 1.3 Execute disposable four-database rehearsal and publish row-level and post-write rollback evidence
- [x] 1.4 Record the project user's GO decision for the synthetic TP deployment (2026-12-14)

## Evidence

The [runbook](../../../docs/H5-CUTOVER-ABORT-ROLLBACK-RUNBOOK.md) records the rehearsal matrix. Local verification: all six existing abort guard unit tests passed. The four-database migration and post-write recovery remain pending.

On 2026-12-14 a new preflight was run against this change after incorporating main: six abort-guard tests and seven Identity backfill tests passed. The latter use SQLite fixtures, not the four PostgreSQL databases. See [the preflight record](../../../docs/evidencias/2026-12-14-legacy-rehearsal-preflight.md). Neither result completes task 1.3 or authorizes 1.4.

A [four-database prototype](../../../docs/evidencias/2026-12-14-legacy-four-db-prototype.md) copied and reconciled synthetic records and exercised one HTTP purchase and replay, but did not by itself demonstrate the complete rehearsal or production readiness.

The subsequent [automated rehearsal](../../../docs/evidencias/2026-12-14-legacy-rehearsal-automated.md) completed task 1.3 in disposable databases, including reconciliation into a restored copy. Its interruption is between service transactions, not during commit. The project user subsequently authorized GO for the TP deployment with synthetic data on 2026-12-14. Review of this PR and CI for its current head remain outstanding. The earlier CI run [49357864457](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49357864457) passed 13/13 on `621fecf5c6eee2fcb1781571f0f4aa9297b4e661`. No actual deployment or real-data readiness is asserted.
