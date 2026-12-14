## ADDED Requirements

### Requirement: Explicit lexical matches take priority without dense scores

When eligible events have no dense scores and the customer supplies text, the service SHALL rank every eligible event matching at least one token of that text before any nonmatching event, subject to the result limit. Tokenization SHALL follow the existing lexical analyzer. Remaining slots MAY contain nonmatching events.

#### Scenario: Sales and purchase history favor an unrelated event
- **GIVEN** a jazz text preference, a jazz listing and a better-selling football listing
- **AND** the football listing shares a venue with a previous purchase but no tokens with the preference
- **WHEN** there are no eligible dense scores
- **THEN** the jazz listing is returned first.

#### Scenario: Dense scores are available
- **GIVEN** an event with a strong semantic match and no shared text tokens
- **WHEN** eligible events have dense scores
- **THEN** hybrid ranking can return the semantic match first.
