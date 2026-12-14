# Spec Delta

## ADDED Requirements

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
