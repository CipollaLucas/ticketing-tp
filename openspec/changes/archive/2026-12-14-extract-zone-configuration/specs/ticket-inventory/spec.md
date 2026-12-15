## ADDED Requirements

### Requirement: Atomic zone configuration port

Ticketing SHALL validate zone creation in a framework-independent use case and persist the zone and its seats through a single atomic operation that locks the event sale gate.

#### Scenario: A draft owner creates a zone

- **GIVEN** Events verifies draft ownership and the sale gate is absent or closed
- **WHEN** the owner submits a valid zone
- **THEN** Ticketing commits the zone and seats together and returns the existing creation response.

#### Scenario: Publication opens the gate first

- **GIVEN** a concurrent publication holds the gate row lock
- **WHEN** it commits the open state before the zone writer obtains the lock
- **THEN** Ticketing returns the existing conflict response and writes no inventory.
