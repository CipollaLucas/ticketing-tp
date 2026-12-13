## MODIFIED Requirements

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

#### Scenario: Chat route
- **GIVEN** the isolated Gateway UAT with Recommendations running and the chat enabled
- **WHEN** a browser sends `POST /api/v1/me/chat` accepting `text/event-stream` through the Gateway, and the whole reply takes longer than the Gateway's default 5 s read timeout but less than the chat timeout
- **THEN** Recommendations handles the request, the browser receives each event as Recommendations sends it rather than all at the end, the reply is not cut by a Gateway timeout, and neither Legacy nor another service receives it.

#### Scenario: Private purchase signals
- **WHEN** a browser requests Ticketing's private purchase-signal routes through the Gateway
- **THEN** the Gateway answers 404 without forwarding the request.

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

#### Scenario: Chat message correlated without its text
- **GIVEN** a customer's chat message sent through the Gateway
- **WHEN** Recommendations verifies the customer with Identity and reads Ticketing
- **THEN** the Gateway, Recommendations, Identity and Ticketing logs each record the request's correlation identifier with a duration, and none of them contains the message or the answer.
