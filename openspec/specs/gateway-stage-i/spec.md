# gateway-stage-i Specification

## Purpose

Exposes the Stage I public API through one gateway entrypoint that routes each request to its owning microservice, keeps purchases safe under failures, audits every request with timing, and keeps cutover disabled until explicitly authorized.

## Requirements

### Requirement: Browser-facing API routes have a single service owner
The system SHALL provide one opt-in public /api/v1 entrypoint routing to Identity, Events, Ticketing and Recommendations without routing any Identity-authenticated request to Legacy.

#### Scenario: Valid public route
- **WHEN** a browser calls a documented Stage I public route via the Gateway
- **THEN** the responsible service handles the request and preserves its published response contract.

#### Scenario: Unsupported or internal route
- **WHEN** a browser requests an unsupported path or an internal service endpoint
- **THEN** the Gateway rejects it without forwarding it to Legacy or exposing internal credentials.

#### Scenario: Recommendation and preference routes
- **GIVEN** the isolated Gateway UAT with Recommendations running
- **WHEN** a browser calls `/api/v1/me/recommendations` or `/api/v1/me/preferences` through the Gateway
- **THEN** Recommendations handles the request, and neither Legacy nor another service receives it.

#### Scenario: Private purchase signals
- **WHEN** a browser requests Ticketing's private purchase-signal routes through the Gateway
- **THEN** the Gateway answers 404 without forwarding the request.

### Requirement: Independent deployment is demonstrable
The system SHALL run independent backend processes with distinct PostgreSQL persistence and migrations.

#### Scenario: Legacy unavailable
- **WHEN** Legacy is offline during an isolated Stage I UAT
- **THEN** the full three-role journey can complete through the Gateway, or the unmet feature is recorded explicitly as a failing acceptance criterion.

### Requirement: Financial and inventory safety survives routing and failures
The Gateway SHALL preserve service-side authorization, bounded timeouts and idempotency controls; it SHALL NOT assert payment was captured merely because a purchase is confirmed.

#### Scenario: Concurrent last ticket
- **WHEN** two buyers compete for a single remaining unit
- **THEN** at most one new confirmed allocation occurs and inventory is nonnegative.

#### Scenario: Ambiguous timeout
- **WHEN** a command commits but its response is lost
- **THEN** a retry with the same identifier does not apply the effect twice, and the result is reconciled or safely rejected.

#### Scenario: Dependency outage
- **WHEN** Identity, Events or Ticketing is unavailable during a protected mutation
- **THEN** the request fails closed without minting an unauthorized order.

### Requirement: HTTP audit includes timing and outcome
Each handled request SHALL be observable with method, route, status, monotonic duration and correlation identifier; authentication failures SHALL be included without leaking sensitive values.

#### Scenario: Authenticated and rejected calls
- **WHEN** a successful request and an invalid-token request are made through the Gateway
- **THEN** both have correlated outcome and duration records at each relevant service hop and neither record includes secrets.

#### Scenario: Purchase correlated across every hop
- **GIVEN** a customer purchase made through the Gateway
- **WHEN** Ticketing verifies the buyer with Identity and the event with Events
- **THEN** the Gateway, Identity, Events and Ticketing logs each record the purchase's correlation identifier with a duration.

#### Scenario: Recommendation correlated across every hop
- **GIVEN** a customer's recommendation request made through the Gateway while the distributed cache is empty
- **WHEN** Recommendations verifies the customer with Identity and reads Events and Ticketing
- **THEN** the Gateway, Recommendations, Identity, Events and Ticketing logs each record the request's correlation identifier with a duration.

### Requirement: Cutover is reversible and explicitly authorized
The system SHALL keep full Gateway/cutover disabled by default.

#### Scenario: No approval
- **WHEN** the new environment is built without an explicit cutover decision
- **THEN** Legacy traffic and active data are unchanged and no commercial feature is activated.

#### Scenario: Three-role administrative authorization
- **WHEN** the isolated Gateway UAT authenticates an administrator, owner and customer
- **THEN** only the administrator may change another account's role, the customer remains unable to access management routes, and the administrator can see owner-managed events without accessing Legacy.

#### Scenario: Administrator changes a role
- **GIVEN** a customer account and an authenticated administrator in the isolated Gateway UAT
- **WHEN** the administrator changes that account's role to event owner
- **THEN** Identity reports the new role for the account's session, and the account can reach owner-only routes it was denied before.

### Requirement: The Gateway streams the chat route without buffering or caching
The single public entrypoint SHALL route `POST /api/v1/me/chat` to Recommendations only, SHALL pass each event of a streamed chat reply to the browser as Recommendations sends it, without buffering or caching it, and SHALL NOT cut a chat reply that ends within the chat timeout. Each chat request SHALL be observable across every hop with its correlation identifier and a duration, without the message or the answer.

#### Scenario: Chat route
- **GIVEN** the isolated Gateway UAT with Recommendations running and the chat enabled
- **WHEN** a browser sends `POST /api/v1/me/chat` accepting `text/event-stream` through the Gateway, and the whole reply takes longer than the Gateway's default 5 s read timeout but less than the chat timeout
- **THEN** Recommendations handles the request, the browser receives each event as Recommendations sends it rather than all at the end, the reply is not cut by a Gateway timeout, and neither Legacy nor another service receives it.

#### Scenario: Chat message correlated without its text
- **GIVEN** a customer's chat message sent through the Gateway
- **WHEN** Recommendations verifies the customer with Identity and reads Ticketing
- **THEN** the Gateway, Recommendations, Identity and Ticketing logs each record the request's correlation identifier with a duration, and none of them contains the message or the answer.
