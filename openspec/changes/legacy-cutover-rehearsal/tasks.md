## 1. Delivery

- [x] 1.1 Reconcile the historical issue baseline and specify the rehearsal
- [x] 1.2 Cross-check references and exercise the existing abort guard
- [ ] 1.3 Execute disposable four-database rehearsal and publish row-level and post-write rollback evidence
- [ ] 1.4 Obtain separate rollout decision before production cutover

## Evidence

The [runbook](../../../docs/H5-CUTOVER-ABORT-ROLLBACK-RUNBOOK.md) records the rehearsal matrix. Local verification: all six existing abort guard unit tests passed. The four-database migration and post-write recovery remain pending.
