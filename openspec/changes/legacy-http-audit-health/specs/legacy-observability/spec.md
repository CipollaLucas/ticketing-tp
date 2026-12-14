## Purpose

Operators cannot correlate Legacy requests in the default Compose logs and each health probe allocates a new connection pool.

## ADDED Requirements

### Requirement: Legacy Observability

Legacy SHALL emit one timed request record and health probes SHALL borrow connections from the application engine.

#### Scenario: Verify operational behavior

- **GIVEN** the default runtime logging configuration
- **WHEN** a client calls the API
- **THEN** stderr contains the request ID, method, path, status and elapsed milliseconds.

#### Scenario: Reuse the shared pool

- **GIVEN** repeated health probes
- **WHEN** the database is reachable
- **THEN** each probe returns its connection to the same engine.
