## Why

Issue #113 requests reproducible PostgreSQL evidence for the Legacy purchase authority and an accurate record of the independent Ticketing authorization path.

## What Changes

Recover the two purchase tests from #48, cover the other lock ordering and rollback of a prior write, and record both service boundaries in ADR-0014.

## Impact

Legacy tests, the ticket-purchasing specification and architectural decisions. The existing disposable-schema fixture and CI PostgreSQL service suffice.
