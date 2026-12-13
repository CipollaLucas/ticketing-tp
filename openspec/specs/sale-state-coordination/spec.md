# sale-state-coordination Specification

## Purpose

Coordinates publication state between Events and Ticketing so that only Ticketing authorizes new sales, using versioned idempotent commands instead of a false cross-service transaction.

## Requirements

### Requirement: Ticketing alone authorizes new sales

The system SHALL keep a durable per-event sale gate in Ticketing's database. An unknown event MUST be closed. A purchase MUST acquire the gate lock and check it within the same transaction that atomically modifies stock and records the order/tickets.

#### Scenario: close racing with purchase
- GIVEN a published event with sales open
- WHEN a purchase and a close command run concurrently
- THEN exactly one lock order determines the outcome
- AND an order either commits completely before close or is rejected without any stock/order mutation after close
- AND no order commits after the close transaction has committed.

#### Scenario: idempotent replay after close
- GIVEN a previously confirmed order and its idempotency key
- WHEN sales close and the exact purchase request is replayed
- THEN the previous order is returned with no new stock or order changes.

### Requirement: Safe Events transitions

The system SHALL prevent a remotely requested unpublish until a close of Ticketing's sale gate is durably acknowledged. A timeout, 5xx, unknown gate, stale version or network partition MUST NOT authorize unpublish. A failed Events update after close MUST NOT automatically reopen sales.

#### Scenario: uncertain remote close
- GIVEN a published event and an unavailable Ticketing service
- WHEN Events requests unpublish
- THEN Events keeps published state and refuses to claim completion.

#### Scenario: close success but metadata failure
- GIVEN Ticketing has durably closed sales
- WHEN Events fails before committing metadata transition
- THEN sales remain closed and reconciliation is required before any reopen.

### Requirement: Versioned idempotent service commands

Ticketing SHALL expose authenticated internal gate commands with `event_id`, `expected_version`, `event_revision` and `command_id`. A command ID reused with the same payload MUST return the previously committed result; conflicting payload MUST return conflict. Version mismatch MUST be rejected without side effects. A recorded command/revision MUST NOT permit stale reopening.

#### Scenario: duplicate and reordered open
- GIVEN a gate closed at version 3 and a newer event revision
- WHEN an old open command or a reused command ID with different payload arrives
- THEN Ticketing rejects it without changing the gate.

### Requirement: No false cross-service atomicity

Identity, Events and Ticketing SHALL not share a SQLAlchemy session, schema ownership, foreign key, or distributed database transaction. The coordination SHALL be explicit, recoverable and fail closed.

#### Scenario: Ticketing restart
- GIVEN a close command committed before the HTTP response was lost
- WHEN the service restarts and Events retries or reconciles the command
- THEN the persisted gate state/version decides the result, not the missing HTTP acknowledgement.

### Requirement: Test gates before cutover

The system MUST have integration tests with independent PostgreSQL stores, real HTTP service authentication, lock races (both orders), timeouts, retries, stale versions, crashes and replay behavior before enabling publication/unpublication or routing purchases to H4. Each lock-race test MUST show that the competing transaction waits on the sale-gate row lock while the first transaction holds it, and MUST fail if that lock is removed.

#### Scenario: cutover blocked until integration evidence passes
- GIVEN independently deployed Events and Ticketing services with separate PostgreSQL stores
- WHEN the team evaluates enabling remote publication, unpublication or H4 purchase routing
- THEN the test suite MUST demonstrate both orders of the purchase/close lock race, authenticated internal HTTP, timeout and retry handling, stale-version rejection, crash recovery and idempotent replay
- AND the rollout MUST remain disabled if any required integration test fails or is not executed.

#### Scenario: purchase holds the gate lock against a close
- GIVEN a purchase transaction that has locked an open event's sale-gate row and allocated stock, but has not committed
- WHEN a close command, or a close that requires no confirmed sales, runs for the same event
- THEN PostgreSQL reports the close waiting on a lock until the purchase commits
- AND the close then sees the committed purchase: a close leaves the gate closed with exactly that order, and a no-sales close refuses and leaves the gate open.

#### Scenario: gate opening holds the lock against zone creation
- GIVEN a transaction that has locked a closed sale-gate row to open it, but has not committed
- WHEN zone creation runs for the same event
- THEN PostgreSQL reports zone creation waiting on a lock until the opening commits
- AND zone creation is then rejected with 409 and creates no zone.

#### Scenario: lock removed
- GIVEN the sale-gate row lock is removed from the purchase or from zone creation
- WHEN the corresponding race test runs
- THEN the test fails because the competing transaction never waits on a lock.
