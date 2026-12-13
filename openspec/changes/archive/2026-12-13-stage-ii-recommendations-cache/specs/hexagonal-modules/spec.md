## MODIFIED Requirements

### Requirement: Independent deployable services
Identity, Events, Ticketing and Recommendations SHALL each have an independently launchable API, dedicated storage schema/database, own migrations and a health endpoint, and SHALL NOT directly query another service's tables.

#### Scenario: Services started separately
- **WHEN** the Compose profile is launched
- **THEN** four independently addressable services start and health checks pass.

#### Scenario: Recommendations reads other services only through their APIs
- **GIVEN** the Recommendations service running with its own database
- **WHEN** it needs events, purchases or the caller's identity
- **THEN** it obtains them through the Events, Ticketing and Identity HTTP APIs, and holds no credentials for their databases.
