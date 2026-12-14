## Why

Operators cannot correlate Legacy requests in the default Compose logs and each health probe allocates a new connection pool.

## What Changes

Configure the audit logger and reuse the application engine for health probes.

## Capabilities

### New Capabilities

- legacy-observability

## Impact

Tracks #111.

## Rollback

Revert the reviewed change on a branch. Existing database contents and HTTP contracts are unaffected.
