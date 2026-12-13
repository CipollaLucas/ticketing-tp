# customer-preferences Specification

## Purpose

Lets each customer state, in their own words, what kind of events they like, so that recommendations can use that preference alongside their purchase history.

## Requirements

### Requirement: Customers manage their own preferences
The system SHALL let an authenticated customer read their preferences at `GET /api/v1/me/preferences` and replace them at `PUT /api/v1/me/preferences`. Preferences are free text of at most 500 characters. The customer is identified only by their verified session; no route accepts another customer's identifier.

#### Scenario: No preferences yet
- **GIVEN** an authenticated customer who never saved preferences
- **WHEN** the customer reads their preferences
- **THEN** the system answers 200 with empty text and no update time.

#### Scenario: Save and read back
- **GIVEN** an authenticated customer
- **WHEN** the customer saves "jazz, blues and independent theatre" and then reads their preferences
- **THEN** the system returns that text and the time it was saved.

#### Scenario: Text too long
- **GIVEN** an authenticated customer with saved preferences
- **WHEN** the customer saves a text of 501 characters
- **THEN** the system answers 422
- **AND** the previously saved preferences are unchanged.

#### Scenario: Account without the customer role
- **GIVEN** a valid session whose Identity role is not `customer`
- **WHEN** it reads or saves preferences
- **THEN** the system answers 403 and stores nothing.

#### Scenario: Missing or rejected bearer
- **GIVEN** a request without a bearer token, or with one that Identity rejects
- **WHEN** it reads or saves preferences
- **THEN** the system answers 401 with `WWW-Authenticate: Bearer` and stores nothing.

### Requirement: Saved preferences apply to the next recommendation
After a customer saves preferences, the system SHALL compute that customer's next recommendation response from the new preferences, never from a list cached before the save.

#### Scenario: Preferences change after a cached response
- **GIVEN** a customer whose recommendations were just computed and cached
- **WHEN** the customer saves new preferences and requests recommendations again
- **THEN** the response is computed from the new preferences and is not served from the cached list.

### Requirement: Preference text stays private
The system SHALL NOT write preference text to logs, SHALL NOT let shared caches store it, and SHALL send it outside the platform only to the configured embedding provider, without the customer's identity.

#### Scenario: Responses are not stored by caches
- **WHEN** a customer reads or saves preferences
- **THEN** the response carries `Cache-Control: no-store`.

#### Scenario: Logs omit the text
- **GIVEN** a customer saves preferences through the Gateway
- **WHEN** the Gateway and Recommendations logs for that request are inspected
- **THEN** they contain the method, path, status, duration and correlation identifier, but not the preference text.

#### Scenario: External embedding provider
- **GIVEN** an external embedding provider is configured
- **WHEN** the customer's preferences are embedded
- **THEN** the request to the provider contains the preference text but no customer identifier, username or token.
