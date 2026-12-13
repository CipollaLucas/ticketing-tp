# ticketing-inventory-queries Specification

## Purpose

Isolates inventory configuration, inventory queries and ticket queries of the ticketing core behind ports, so persistence can change without changing behavior.

## Requirements

### Requirement: Inventory configuration through a port
The inventory HTTP adapter SHALL delegate creation to an application use case that uses an InventoryPort with no framework dependencies.

#### Scenario: Zone is added
- **WHEN** an authorized event owner configures a valid zone on a future draft event
- **THEN** the zone and seats are committed and the HTTP adapter returns a compatible 201 response.

#### Scenario: Zone conflicts
- **WHEN** an event is published or the zone name already exists
- **THEN** the operation is rejected and no partial inventory is persisted.

### Requirement: Inventory query isolation
The HTTP layer SHALL use an InventoryPort to query public and owner inventory while preserving visibility and authorization.

#### Scenario: Draft event
- **WHEN** the public requests inventory for a draft event
- **THEN** the API returns 404 while the authorized owner may inspect inventory.

### Requirement: Ticket query isolation
Order and ticket retrieval SHALL use a query port and preserve customer privacy and pagination.

#### Scenario: Another customer's order
- **WHEN** a non-admin actor requests another customer's order
- **THEN** the API responds 403 without exposing the receipt.

### Requirement: Purchase signals for recommendations through a query port
Ticketing SHALL expose, only to an internal caller that presents the recommendations service credential, two read-only signals obtained through a query port: the events a given customer holds tickets for, and the tickets sold per event. The signals SHALL NOT include ticket, seat or order identifiers. The routes SHALL be disabled by default.

#### Scenario: Customer's purchased events
- **GIVEN** signals are enabled and a customer bought 2 tickets for event A yesterday and 1 ticket for event B last month
- **WHEN** the recommendations service asks for that customer's purchased events with its credential
- **THEN** Ticketing answers 200 with events A and B, newest purchase first, each with its ticket count and last purchase time
- **AND** the response has no ticket, seat or order identifiers.

#### Scenario: Tickets sold per event
- **GIVEN** signals are enabled and confirmed orders exist for several events
- **WHEN** the recommendations service asks for popularity over the last 90 days
- **THEN** Ticketing answers 200 with the number of tickets sold per event in that window, most sold first.

#### Scenario: Signals disabled
- **GIVEN** the signals flag is off, which is the default
- **WHEN** any caller requests a signal route
- **THEN** Ticketing answers 404 and reads no orders.

#### Scenario: Wrong or missing credential
- **GIVEN** signals are enabled
- **WHEN** a caller requests a signal route without the recommendations service credential, or with a wrong one
- **THEN** Ticketing answers 401 and reads no orders.

#### Scenario: Responses are not cached
- **WHEN** the recommendations service reads a signal
- **THEN** the response carries `Cache-Control: no-store`.
