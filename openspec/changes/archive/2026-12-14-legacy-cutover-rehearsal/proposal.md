## Why

H5 acceptance covers a disposable deployment. Issue #66 still tracks the unperformed Legacy migration and post-write rollback.

## What Changes

Specify and implement a disposable migration rehearsal, including a restartable backfill and reconciliation of purchases into an isolated Legacy copy. Reconcile the issue baseline against the accepted H5 scope.

## Capabilities

### New Capabilities

- legacy-migration-rehearsal

## Impact

Tracks #66.

## Rollback

Revert the reviewed change on a branch. The rehearsal changes only its own disposable databases and does not change live routing.
