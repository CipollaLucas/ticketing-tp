## Why

Issue #114 identifies inventory writes in the HTTP adapter and two missing import boundary checks.

## What Changes

Move zone configuration behind a persistence port. Extend Events and Ticketing architecture tests to the omitted core modules and the new use case.

## Capabilities

### Modified Capabilities

- `ticket-inventory`: zone creation crosses a single transaction port.

## Impact

Ticketing service internals and architecture tests in Events and Ticketing. The public API, database schema and deployment configuration stay compatible.

## Rollback

Revert the implementation commit and redeploy the previous service image. No data migration is required.
