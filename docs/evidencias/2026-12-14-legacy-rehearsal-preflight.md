# Legacy cutover rehearsal: preflight, 2026-12-14

Scope: verify what can already be exercised before a disposable four-database migration rehearsal. This is not a successful migration rehearsal or production authorization. The inspected baseline incorporates main `cbaef63` and PR #123 head `7ca8cca`.

## Executed

- `cd scripts && python3 -m unittest test_h5_abort_guard -v`: **6 passed**. These tests evaluate the offline decision function; they do not freeze writers or reconcile databases.
- `docker run --rm --network none -v "$PWD/services/identity:/work" -w /work -e PYTHONPATH=/work ticketing-tp-backend:latest python -m pytest tests/test_backfill.py -q`: **7 passed**. The tests use temporary SQLite fixtures and cover Identity user backfill, fingerprint rejection, conflicts and replay. They do not migrate real PostgreSQL records, sessions, events, inventory, orders or tickets.
- Running `python3 -m pytest services/identity/tests/test_backfill.py -q` on the host failed because host Python does not have pytest installed. The isolated container execution above succeeded.

## Remaining blockers

The repository has an offline Identity user backfill, but the reviewed runbook says the Legacy-to-Events/Ticketing backfill and post-purchase reconciliation procedure are not implemented. No four-database migration, source write freeze, interrupted backfill, row-level reconciliation, application read after restore, or reverse reconciliation of a new purchase was performed in this preflight. Existing restore and abort-guard checks do not establish those properties.

Consequently task 1.3 remains open and production cutover remains NO-GO. A separate rollout decision requires evidence for the full runbook, not just these unit tests. No real data, traffic, volumes or credentials were modified.

## Additional PostgreSQL Identity probe

A separate disposable `postgres:16-alpine` container with no published ports hosted two databases, `source` and `target`. A one-user synthetic source table and the Identity target schema were created. Using the existing `backfill` function from a backend container on a private Docker network, the probe verified a read-only preview (one pending), apply (one inserted), repeat (one unchanged, zero pending), and rejection after changing the source role with the old fingerprint. The target still contained exactly one customer. Result: `PASS: PostgreSQL Identity dry run, apply, repeat and changed-source rejection` (exit 0). Both temporary containers and the dedicated network were removed; no real data or persistent volumes were used. This direct probe did not use the Legacy application schema migration, Events or Ticketing, and is not a four-database or rollback rehearsal.
