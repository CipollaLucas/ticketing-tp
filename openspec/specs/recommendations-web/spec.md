# recommendations-web Specification

## Purpose

Shows a logged-in customer their personalized event recommendations as a carousel, and lets them edit the preferences those recommendations use, through the same `/api/v1` the rest of the React application uses.

## Requirements

### Requirement: Customers see a recommendation carousel
For a logged-in customer, the React application SHALL show a carousel of the recommendations returned by the API, in the order received. Each card SHALL show the event's name, venue, start date and its first reason. A card SHALL open the event's detail, and the carousel SHALL be operable with the keyboard.

#### Scenario: Customer with recommendations
- **GIVEN** a logged-in customer for whom the API returns five recommendations
- **WHEN** the customer opens the catalog view
- **THEN** a carousel shows five cards in the API's order, each with name, venue, start date and a reason.

#### Scenario: Keyboard navigation
- **GIVEN** the carousel has focus
- **WHEN** the customer presses the arrow keys and then Enter on a card
- **THEN** focus moves between cards, and Enter opens that event's detail.

#### Scenario: Not a customer
- **GIVEN** a logged-in event owner or administrator, or an anonymous visitor
- **WHEN** they open the catalog view
- **THEN** no carousel is shown and the recommendations API is not called.

### Requirement: The carousel reports its state truthfully
The carousel SHALL distinguish loading, empty, degraded and error states. When the recommendations route is not available (404 or 503 from the Gateway or from Legacy), it SHALL hide itself without breaking the rest of the page.

#### Scenario: Degraded response
- **GIVEN** the API marks the response as degraded
- **WHEN** the carousel renders
- **THEN** it shows the items with a brief notice that some signals are unavailable.

#### Scenario: Route not available
- **GIVEN** the application runs against Legacy, which has no recommendations route
- **WHEN** a customer logs in
- **THEN** the carousel is not shown and the catalog keeps working.

#### Scenario: Session expired
- **GIVEN** the API answers 401
- **WHEN** the carousel loads
- **THEN** the application shows its existing expired-session message instead of recommendations.

### Requirement: Customers edit their preferences
For a logged-in customer, the React application SHALL show the stored preference text in an editable field of at most 500 characters. Saving SHALL call the preferences API, report success or the validation error, and reload the carousel after a successful save.

#### Scenario: Save preferences
- **GIVEN** a logged-in customer
- **WHEN** the customer writes "stand-up comedy and theatre" and saves
- **THEN** the application confirms the save and reloads the carousel.

#### Scenario: Validation error
- **GIVEN** the API answers 422 to a save
- **WHEN** the application shows the result
- **THEN** it shows the error, keeps the customer's text in the field and does not claim the save succeeded.
