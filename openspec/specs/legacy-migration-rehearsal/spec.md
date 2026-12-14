# legacy-migration-rehearsal Specification

## Purpose

H5 acceptance covers a disposable deployment. Issue #66 still tracks the unperformed Legacy migration and post-write rollback.

## Requirements

### Requirement: Legacy Migration Rehearsal

The migration rehearsal SHALL verify restored data, repeatable backfill and post-write rollback on disposable databases before a separate traffic-switch decision.

#### Scenario: Verify operational behavior

- **GIVEN** an isolated Legacy snapshot
- **WHEN** the backfill runs twice
- **THEN** identifiers, ownership, stock and replay outcomes reconcile.

#### Scenario: Restore after a new purchase

- **GIVEN** a confirmed target purchase after the snapshot
- **WHEN** a rollback is rehearsed
- **THEN** the purchase and replay outcome survive reconciliation before Legacy writes resume.
