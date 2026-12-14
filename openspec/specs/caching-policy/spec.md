# caching-policy Specification

## Purpose

Defines, for each type of data, whether it may be cached, where (browser, Gateway or the Recommendations distributed cache), for how long and how it is invalidated. It also fixes what must never be cached, so that caching cannot sell a ticket twice or leak personal data.

## Requirements

### Requirement: Public event reads are cacheable and revalidatable
The public Events catalog (`GET /api/v1/events`) SHALL answer with `Cache-Control: public, max-age=10, s-maxage=30` and an `ETag`. Published event detail (`GET /api/v1/events/{id}`) SHALL answer with `Cache-Control: public, max-age=15, s-maxage=30` and an `ETag`. A request whose `If-None-Match` matches the current `ETag` SHALL get 304 without a body.

#### Scenario: First read
- **WHEN** a client reads the public catalog
- **THEN** the response is 200 with `Cache-Control: public, max-age=10, s-maxage=30` and an `ETag`.

#### Scenario: Revalidation without changes
- **GIVEN** a client that holds the `ETag` of a published event's detail
- **WHEN** it reads the detail again with `If-None-Match` set to that `ETag`, and the event has not changed
- **THEN** the response is 304 without a body.

#### Scenario: Revalidation after a change
- **GIVEN** a client that holds the `ETag` of the catalog
- **WHEN** a new event is published and the client revalidates
- **THEN** the response is 200 with the new catalog and a different `ETag`.

#### Scenario: Missing or draft event
- **WHEN** a client reads the detail of an event that does not exist or is a draft
- **THEN** the response is 404 with `Cache-Control: no-store`.

### Requirement: The Gateway shares only anonymous public event reads
The Gateway SHALL store and reuse responses only for `GET` and `HEAD` requests to the public Events catalog and detail that carry no `Authorization` header. It SHALL reuse each response for no longer than the upstream `s-maxage`. It SHALL report the outcome in `X-Cache-Status`.

#### Scenario: Repeated anonymous read
- **GIVEN** a public catalog response that the Gateway stored less than 30 seconds ago
- **WHEN** an anonymous client sends the same request
- **THEN** the Gateway answers from its cache with `X-Cache-Status: HIT`, without contacting Events.

#### Scenario: Authenticated read
- **WHEN** a client reads the public catalog with an `Authorization` header
- **THEN** the Gateway forwards the request to Events
- **AND** it neither stores nor serves a shared copy for that request.

#### Scenario: Routes outside the public event reads
- **WHEN** a client calls inventory, orders, purchases, authentication or any `/api/v1/me/` route through the Gateway
- **THEN** the Gateway never answers from its cache.

### Requirement: The Gateway serves stale public reads while Events is down
When Events cannot be reached or answers with a 5xx status, the Gateway SHALL answer public catalog and detail requests from a previously stored copy, if one is still held, and SHALL mark the response `X-Cache-Status: STALE`.

#### Scenario: Events stops after a read
- **GIVEN** the Gateway stored the public catalog
- **AND** Events then stops
- **WHEN** an anonymous client reads the catalog after the copy's 30 seconds have passed
- **THEN** the Gateway answers 200 with the stored catalog and `X-Cache-Status: STALE`.

### Requirement: Personal and transactional responses are never shared
Recommendations, preferences, orders, tickets, inventory, purchases and authentication responses SHALL NOT be stored by the Gateway. Recommendation responses SHALL carry `Cache-Control: private, no-cache`, an `ETag` and `Vary: Authorization`. Inventory, purchase, ticket, preference and authentication responses SHALL carry `Cache-Control: no-store`.

#### Scenario: Recommendations are private
- **WHEN** a customer reads their recommendations
- **THEN** the response carries `Cache-Control: private, no-cache`, an `ETag` and `Vary: Authorization`.

#### Scenario: Recommendations revalidated without changes
- **GIVEN** a customer who holds the `ETag` of their last recommendation response
- **WHEN** the customer asks again with `If-None-Match` set to it, and the result has not changed
- **THEN** the response is 304 without a body.

#### Scenario: Inventory stays uncached
- **WHEN** a client reads a published event's inventory
- **THEN** the response carries `Cache-Control: no-store`.

### Requirement: Purchases and authorization never use cached data
Purchase admission, stock checks and Identity introspection SHALL read their source of truth on every request. Cached event data SHALL NOT be used to accept a purchase or to authorize a request.

#### Scenario: Unpublished event still shown from cache
- **GIVEN** an event that a browser or the Gateway still shows from a cached catalog
- **AND** the owner has unpublished it
- **WHEN** a customer tries to buy a ticket for it
- **THEN** Ticketing rejects the purchase as it did before caching existed
- **AND** no order or ticket is created.

#### Scenario: Revoked session
- **GIVEN** a customer whose recommendations are cached
- **WHEN** the customer logs out and the revoked token is used again
- **THEN** Recommendations answers 401, with no cached authorization involved.

### Requirement: Recommendations keep a distributed cache with a TTL per type of data
Recommendations SHALL keep its inputs and results in a shared distributed cache with these maximum ages: Events catalog copy 60 s, popularity figures 5 min, details of purchased events 10 min, preference embeddings 24 h keyed by their content, and each customer's computed list 2 min.

#### Scenario: Catalog copy expires
- **GIVEN** Recommendations stored a copy of the Events catalog
- **WHEN** a recommendation is computed more than 60 seconds later
- **THEN** Recommendations reads the catalog from Events again before ranking.

#### Scenario: Same preference text
- **GIVEN** two customers whose preference texts are identical
- **WHEN** both request recommendations within 24 hours
- **THEN** the embedding provider is asked to embed that text once.

### Requirement: Each customer's cached list follows their data
Recommendations SHALL cache only complete (not degraded) lists. It SHALL delete a customer's cached list when they save preferences, and SHALL ignore it when their purchases, the catalog copy or the popularity figures change. Each recommendation response SHALL report `X-Recommendations-Cache: HIT`, `MISS` or `BYPASS`.

#### Scenario: Repeated request
- **GIVEN** a customer whose complete (not degraded) list was computed less than 2 minutes ago
- **AND** whose purchases, preferences, catalog copy and popularity figures have not changed
- **WHEN** the customer requests recommendations again
- **THEN** the response reports `X-Recommendations-Cache: HIT`.

#### Scenario: Degraded list is not cached
- **GIVEN** a customer whose list was computed while a signal was degraded (for example the embedding provider is disabled)
- **WHEN** the customer requests recommendations again with nothing changed
- **THEN** the list is computed again and the response reports `X-Recommendations-Cache: MISS`
- **AND** no degraded list is ever served with `HIT`.

#### Scenario: Request after a purchase
- **GIVEN** a customer whose list is cached
- **WHEN** the customer buys a ticket and requests recommendations again
- **THEN** the response reports `X-Recommendations-Cache: MISS`.

#### Scenario: Request after the cached list expires
- **GIVEN** a customer whose list was computed more than 2 minutes ago
- **WHEN** the customer requests recommendations
- **THEN** the response reports `X-Recommendations-Cache: MISS`.

### Requirement: The distributed cache is optional at runtime
When the distributed cache cannot be reached, Recommendations SHALL compute each response from its sources. It SHALL answer as it would with an empty cache, and report `X-Recommendations-Cache: BYPASS`.

#### Scenario: Cache server down
- **GIVEN** the distributed cache server is stopped
- **WHEN** a customer requests recommendations
- **THEN** the system answers 200 with the same items it computes with an empty cache
- **AND** the response reports `X-Recommendations-Cache: BYPASS`.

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
