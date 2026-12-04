## MODIFIED Requirements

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
