# remote-identity Specification

## Purpose

Lets other services verify sessions through a remote Identity port that fails closed when Identity is unavailable or the token is invalid, so revocation takes effect end to end.

## Requirements

### Requirement: Remote Identity port
Ticketing application SHALL express remote Identity verification via an abstract port without importing HTTP or ORM.

#### Scenario: Valid customer
- **WHEN** Identity answers 200 with a valid principal and role
- **THEN** the adapter returns a typed principal with that role.

### Requirement: Fail closed on invalid or unavailable Identity
The adapter SHALL deny authentication for missing, expired and rejected tokens and treat infrastructure failures as unavailable, never as an authenticated session. Ticketing's public endpoints SHALL answer 401 with a `WWW-Authenticate: Bearer` challenge when the bearer is missing or Identity rejects it, and SHALL answer 403 only when Identity authenticates an account that lacks the required role.

#### Scenario: Identity unavailable
- **WHEN** the upstream times out or disconnects
- **THEN** no authenticated principal is returned.

#### Scenario: Internal secret denied
- **WHEN** Identity returns 403 for an invalid service credential
- **THEN** no authenticated principal is returned.

#### Scenario: Rejected bearer on a Ticketing endpoint
- **GIVEN** a bearer token that Identity rejects because it is invalid, expired or revoked
- **WHEN** the client calls a Ticketing purchase endpoint or the customer's ticket list
- **THEN** Ticketing answers 401 with `WWW-Authenticate: Bearer`
- **AND** no order, ticket or inventory change is made.

#### Scenario: Authenticated account without the customer role
- **GIVEN** a valid session whose Identity role is not `customer`
- **WHEN** the client calls a Ticketing purchase endpoint or the customer's ticket list
- **THEN** Ticketing answers 403
- **AND** no order, ticket or inventory change is made.

### Requirement: End-to-end session revocation
The integration smoke SHALL verify login, HTTP introspection and logout against the independent Identity database and API.

#### Scenario: Revoked token
- **WHEN** a logged-in session is revoked
- **THEN** subsequent Ticketing-to-Identity introspection rejects the same token.
