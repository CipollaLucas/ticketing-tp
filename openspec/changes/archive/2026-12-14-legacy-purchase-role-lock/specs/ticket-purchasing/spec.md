## ADDED Requirements

### Requirement: Legacy role changes and purchases serialize on the customer row
The Legacy purchase transaction SHALL lock the local customer row and verify its role before accepting a new purchase or replay, and SHALL roll back its transaction on denial.

#### Scenario: Role change acquires the lock first
- **WHEN** a customer is demoted while a purchase waits on that row
- **THEN** the purchase returns a forbidden error and stock, orders and tickets are unchanged

#### Scenario: Purchase acquires the lock first
- **WHEN** a concurrent role change attempts to update the locked customer row
- **THEN** the purchase can complete and its order is committed before the role change proceeds

#### Scenario: Replay after a role change
- **WHEN** a former customer replays an existing key
- **THEN** the replay is denied and restoring the role permits replay without duplicate effects

#### Scenario: Denial with a prior write
- **WHEN** the transaction has written inventory before a role check denies admission
- **THEN** the failed purchase rolls back that write before returning control
