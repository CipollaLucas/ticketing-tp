# Spec Delta

## ADDED Requirements

### Requirement: Customers can ask for events in a side panel
For a logged-in customer, when the chat route is available, the React application SHALL offer a side panel, opened and closed with a button, with a labelled text field of at most 500 characters and a conversation log announced to assistive technology. The panel SHALL be operable with the keyboard, and its conversation SHALL live only in memory and be discarded on logout.

#### Scenario: Keyboard only
- **GIVEN** a logged-in customer using only the keyboard
- **WHEN** they open the panel with its button, type a message, press Enter, and then press Escape
- **THEN** the message is sent, focus stays in the text field while the answer arrives, and Escape closes the panel and returns focus to the button.

#### Scenario: Chat not available
- **GIVEN** the chat route answers 404 or 503 (chat disabled, or the application runs against Legacy)
- **WHEN** a customer opens the catalog view
- **THEN** no chat button or panel is shown and the catalog and the carousel keep working.

#### Scenario: Session expired during a chat
- **GIVEN** the API answers 401 to a chat message
- **WHEN** the panel shows the result
- **THEN** the application shows its existing expired-session message.

#### Scenario: Too many messages
- **GIVEN** the API answers 429 with `Retry-After: 300`
- **WHEN** the panel shows the result
- **THEN** it says in Spanish that the customer can write again in 5 minutes, and keeps the conversation.

#### Scenario: Not a customer in the chat
- **GIVEN** a logged-in event owner or administrator, or an anonymous visitor
- **WHEN** they open the catalog view
- **THEN** no chat button or panel is shown and the chat API is not called.

### Requirement: Chat answers stream in and show their events safely
The panel SHALL ask for a stream and show `token` text as plain, provisional text while it arrives. It SHALL replace everything shown with the text of a `replace` event, and SHALL show the cited events only after `done`, as cards that open the existing event detail. A degraded answer SHALL carry a short notice that the automatic answer is not available.

#### Scenario: Answer streams in
- **GIVEN** a logged-in customer and an API stream with three `token` events and a `done` event that cites two events
- **WHEN** the customer sends a message in the panel
- **THEN** the panel shows the text growing with each `token` event, and the two cards appear only after `done`.

#### Scenario: Answer replaced
- **GIVEN** an API stream with `token` events followed by a `replace` event and a degraded `done` event
- **WHEN** the panel shows it
- **THEN** only the `replace` text remains, with the cards of `done` and the brief notice that the automatic answer is not available.

#### Scenario: Answer text with markup
- **GIVEN** an API answer whose text contains `<a href="x">` or `**bold**`
- **WHEN** the panel shows it
- **THEN** the text is shown literally and no link or formatting is rendered.

#### Scenario: Stream cut by the network
- **GIVEN** an API stream that ends without a `done` event
- **WHEN** the panel shows it
- **THEN** it replaces the partial text with an error message and offers to retry.

### Requirement: Customers can ask for more events in the panel
The panel SHALL send in `shown_event_ids` the events of every card it has shown in the conversation, at most the latest 50. After an answer whose `has_more` is true, it SHALL offer a "Ver más" button that sends the message behind that answer again; after one whose `has_more` is false, it SHALL offer none. With each message it SHALL send the customer's three latest earlier messages in `history`, never an answer.

#### Scenario: Ver más
- **GIVEN** an answer for "Busco jazz" with two cards and `has_more` true
- **WHEN** the customer activates "Ver más"
- **THEN** the panel sends "Busco jazz" again with both cards' events in `shown_event_ids`.

#### Scenario: No more events
- **GIVEN** an answer with `has_more` false
- **WHEN** the panel shows it
- **THEN** no "Ver más" button is shown.

#### Scenario: Earlier messages sent as data
- **GIVEN** a conversation in which the customer wrote four messages
- **WHEN** the customer sends a fifth
- **THEN** the request carries the three latest earlier customer messages in `history`, and no assistant answer.
