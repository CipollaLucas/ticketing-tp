# event-recommendations Specification

## Purpose

Recommends upcoming events to each customer from their purchase history and stated preferences. An independent Recommendations service serves the recommendations, explains each one, and keeps answering with fewer signals when one of its dependencies fails.

## Requirements

### Requirement: Customers get personalized recommendations
The system SHALL return, to an authenticated customer at `GET /api/v1/me/recommendations`, an ordered list of recommended events. The list SHALL hold at most `limit` items: 10 by default, and never more than 20. Every recommended event SHALL be published, and its start SHALL be in the future when the response is produced.

#### Scenario: Customer receives recommendations
- **GIVEN** an authenticated customer and at least one published event that has not started
- **WHEN** the customer requests their recommendations
- **THEN** the system answers 200 with at most 10 items
- **AND** every item is a published event whose start is in the future.

#### Scenario: Limit above the maximum
- **GIVEN** an authenticated customer
- **WHEN** the customer requests recommendations with `limit=50`
- **THEN** the system answers 422 and computes nothing.

#### Scenario: Account without the customer role
- **GIVEN** a valid session whose Identity role is `event_owner` or `administrator`
- **WHEN** it requests recommendations
- **THEN** the system answers 403 and computes nothing.

#### Scenario: Missing or rejected bearer
- **GIVEN** a request without a bearer token, or with one that Identity rejects
- **WHEN** it requests recommendations
- **THEN** the system answers 401 with `WWW-Authenticate: Bearer`.

#### Scenario: Identity unavailable
- **GIVEN** Identity does not answer within its timeout
- **WHEN** a customer requests recommendations
- **THEN** the system answers 503 and does not treat the caller as authenticated.

### Requirement: Bought and unavailable events are not recommended
While Ticketing's purchase signals are available, the system SHALL NOT recommend an event that is among the customer's 50 most recent purchased events (`PURCHASES_LIMIT`), including one bought moments earlier. The system SHALL NOT recommend an event whose start has passed. It SHALL stop recommending an event within 60 seconds of the public Events catalog no longer listing it.

#### Scenario: Event bought moments earlier
- **GIVEN** a customer whose recommendations include event A
- **WHEN** the customer buys a ticket for event A and requests recommendations again
- **THEN** event A is not among the items, because it is now the customer's most recent purchase.

#### Scenario: More than 50 purchased events
- **GIVEN** a customer who holds tickets for 51 distinct upcoming events
- **WHEN** the customer requests recommendations
- **THEN** none of the 50 most recently purchased events is among the items
- **AND** the event of the oldest purchase is outside the guarantee and may be among them (a documented limit: Ticketing is asked for the latest 50 purchases only).

#### Scenario: Event already started
- **GIVEN** an event that was recommended to a customer and whose start has now passed
- **WHEN** the customer requests recommendations
- **THEN** that event is not among the items, even if the previous list is still cached.

#### Scenario: Event unpublished
- **GIVEN** an event that the owner unpublishes
- **WHEN** a customer requests recommendations 60 seconds or more after the unpublication
- **THEN** that event is not among the items.

### Requirement: Ranking combines content similarity and popularity
The ranking SHALL fuse three signals:
- semantic similarity between the customer's profile and each event;
- lexical similarity over the event's name, venue, description and organizer;
- popularity, measured as tickets sold.

The customer's profile SHALL be built from the events they bought, with recent purchases weighing more, and from their stated preferences.

#### Scenario: History drives semantic similarity
- **GIVEN** a customer who bought tickets for a jazz concert
- **AND** two upcoming events with equal sales: a blues and jazz festival and a football match
- **WHEN** the customer requests recommendations
- **THEN** the festival ranks above the football match.

#### Scenario: Exact names drive lexical similarity
- **GIVEN** a customer who bought tickets for an event at a venue named "Teatro Colón"
- **AND** the semantic signal is unavailable
- **WHEN** the customer requests recommendations
- **THEN** an upcoming event at "Teatro Colón" ranks above an otherwise equal event at another venue.

#### Scenario: Preferences drive similarity without history
- **GIVEN** a customer with no purchases whose preferences say "stand-up comedy"
- **AND** an upcoming comedy show and an upcoming opera with equal sales
- **WHEN** the customer requests recommendations
- **THEN** the comedy show ranks above the opera.

### Requirement: Cold start falls back to popularity
For a customer with no purchases and no preferences, the system SHALL order recommendations by tickets sold, most sold first, breaking ties by the earliest start. When no sales data exists, it SHALL order them by the earliest start.

#### Scenario: New customer
- **GIVEN** a customer with no purchases and no preferences
- **AND** upcoming events with different numbers of tickets sold
- **WHEN** the customer requests recommendations
- **THEN** the items are ordered by tickets sold, most first
- **AND** the response reports the `popularity` strategy.

### Requirement: Recommendations are diverse
The system SHALL trade relevance against similarity to the items already selected, so that near-duplicate events do not crowd out other relevant events.

#### Scenario: Near-duplicate events
- **GIVEN** a customer whose profile matches three upcoming events with near-identical descriptions
- **AND** a fourth upcoming event that matches the profile about as well as the three and is not a near-duplicate of them
- **WHEN** the customer requests 3 recommendations
- **THEN** the fourth event is among the items.

#### Scenario: Weakly relevant event does not displace a strong one
- **GIVEN** a customer whose profile matches three upcoming events with near-identical descriptions
- **AND** a fourth upcoming event that matches the profile only weakly
- **WHEN** the customer requests 3 recommendations
- **THEN** the fourth event is not among the items.

### Requirement: Each recommendation explains itself
Each item SHALL carry at least one reason, taken from this set:
- similar to a purchased event, naming that event;
- matches the stated preferences;
- same organizer or venue as a purchase;
- popular;
- starting soon, used only when no other reason applies.

#### Scenario: Reason names the purchased event
- **GIVEN** a customer whose purchase of event A makes event B relevant
- **WHEN** event B is recommended
- **THEN** one of its reasons is similarity to a purchase, naming event A.

#### Scenario: Reason for a cold start
- **GIVEN** a customer with no purchases and no preferences
- **AND** every upcoming event has at least one ticket sold
- **WHEN** the customer requests recommendations
- **THEN** every item has the `popular` reason.

#### Scenario: Reason when nothing has sold
- **GIVEN** a customer with no purchases and no preferences
- **AND** no upcoming event has any ticket sold
- **WHEN** the customer requests recommendations
- **THEN** every item has the `starting_soon` reason, and none claims to be popular.

### Requirement: Degraded operation is explicit
When the embedding provider or Ticketing's purchase signals are unavailable, the system SHALL still answer 200 with the remaining signals. It SHALL mark the response as degraded and name each unavailable signal. When the Events catalog is unavailable and no cached copy exists, the system SHALL answer 503.

#### Scenario: Embedding provider unavailable
- **GIVEN** the embedding provider times out or is disabled
- **WHEN** a customer with purchases requests recommendations
- **THEN** the system answers 200 with items ranked by lexical similarity and popularity
- **AND** the response is marked degraded, with the semantic signal reported unavailable.

#### Scenario: Ticketing signals unavailable
- **GIVEN** Ticketing's purchase signals do not answer within their timeout, and no popularity figures are cached
- **WHEN** a customer requests recommendations
- **THEN** the system answers 200 using the stated preferences and the start dates
- **AND** the response is marked degraded, with history and popularity reported unavailable.

#### Scenario: Events catalog unavailable without a cached copy
- **GIVEN** Events does not answer and no cached catalog copy exists
- **WHEN** a customer requests recommendations
- **THEN** the system answers 503 without inventing events.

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
