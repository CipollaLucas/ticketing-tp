## ADDED Requirements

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
