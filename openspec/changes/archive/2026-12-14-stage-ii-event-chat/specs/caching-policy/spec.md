# Spec Delta

## ADDED Requirements

### Requirement: Chat responses are never cached
Chat answers SHALL NOT be stored by the Gateway, and every chat response SHALL carry `Cache-Control: no-store`.

#### Scenario: Chat answers are never stored
- **WHEN** a customer sends the same chat message twice through the Gateway
- **THEN** both responses carry `Cache-Control: no-store`, neither carries `X-Cache-Status: HIT`, and Recommendations handles both.

### Requirement: The chat message counter lives only until its window ends
Recommendations SHALL keep each customer's chat message counter in its distributed cache no longer than until the counter's window ends.

#### Scenario: Chat message counter expires with its window
- **GIVEN** a customer who sent a chat message in the current window
- **WHEN** the counter is inspected in the distributed cache
- **THEN** it expires no later than the end of that window, and its key names the customer and the window but no message text.
