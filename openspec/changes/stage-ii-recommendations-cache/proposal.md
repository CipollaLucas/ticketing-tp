# Proposal: stage-ii-recommendations-cache

## Why

Stage II of the course project asks for two things, due on 2026-12-14:

- **Functional:** "generate personalized event recommendations from the customer's history and preferences".
- **Technical:** "define what to cache, where (client, CDN, service, distributed), the invalidation policy and the TTL for each type of data".

`docs/ARCHITECTURE-MIGRATION.md` holds Stage II back until H5 conformity closes. That conformity closes in `h5-review-conditions` (#115), so this change builds on the H5 microservices, not on Legacy. The assignment talks about *integrating* a recommendation system, so recommendations become their own service behind the Gateway, with their own database. Nothing in the platform caches today: the public Events catalog sends no `Cache-Control` header, and every other route sends `no-store`.

## What Changes

**A new Recommendations service** (`services/recommendations`), with its own PostgreSQL database (with the pgvector extension), Alembic migrations, health check, HTTP audit log and Identity introspection that fails closed. It follows the hexagonal layout of the other three services. It is opt-in and runs only in the disposable H5 environment.

**Personalized recommendations for customers** (`GET /api/v1/me/recommendations`). The ranking is content-based and hybrid, and uses no generative model:

- a **dense** ranking: embedding similarity between the customer's profile and each upcoming event;
- a **lexical** ranking: TF-IDF similarity over the event text, which catches exact names (artist, venue, organizer);
- a **popularity** ranking: tickets sold per event.

The three rankings are fused with weighted Reciprocal Rank Fusion and diversified with Maximal Marginal Relevance. The customer's profile combines the events they bought (recent purchases weigh more) with their stated preferences. Each item carries the reasons it was recommended. A customer with no history and no preferences gets the most popular events. If the embedding provider is down, the dense ranking is left out and the response says so.

**Free-text preferences** (`GET/PUT /api/v1/me/preferences`), stored by Recommendations. Saving them takes effect on the next recommendation request.

**Embeddings through a provider port.** A local Ollama model (`embeddinggemma`) is the default, and one OpenAI-compatible adapter serves both Ollama and OpenAI. CI uses no model: it runs the lexical and popularity path, and unit tests use fixed vectors.

**Purchase signals from Ticketing.** A new private endpoint returns the events a customer bought and the tickets sold per event, and nothing else: no ticket, seat or order identifiers. It is disabled by default and requires a service credential. The Gateway already blocks `/api/v1/internal/` for browsers.

**A caching policy for each type of data:**

- **Browser:**
  - the public catalog and event detail get `Cache-Control` with short TTLs and an `ETag`, so a revalidation can answer 304;
  - personal responses are `private` or `no-store`.
- **Gateway (the CDN role):** NGINX caches only public Events reads. It never caches a request that carries `Authorization`, collapses concurrent misses, serves stale content if Events is down, and reports `X-Cache-Status`.
- **Distributed:** Redis, used cache-aside by Recommendations. The cached data are the catalog snapshot, popularity, purchased-event details, preference embeddings and each customer's computed list. Invalidation is by TTL, by explicit deletion when preferences change, and by content-addressed keys.
- **Never cached:** stock, purchases, orders, tickets and Identity introspection. A purchase still reads stock from the database under locks and idempotency keys.

**React:** a recommendation carousel and a preferences panel for the logged-in customer, through the same `/api/v1`. They hide themselves when the route is not available (Legacy).

**Decision records:** ADR-0015 (caching strategy), ADR-0016 (hybrid recommender and model providers) and ADR-0017 (grounded chat). ADR-0014 is reserved by #113.

**A grounded event chat** (`POST /api/v1/me/chat`, capability `event-chat`) is part of this change. A logged-in customer asks for events in their own words in a side panel. Recommendations retrieves one page of upcoming events with the same hybrid ranking, and a chat model writes a short Spanish answer that may cite only those events. The model is `gemma4:e4b` on the local Ollama by default; an OpenAI-compatible provider can be configured instead. The answer can stream; reasoning never reaches the client; a deterministic answer replaces the model's whenever it is off, slow, busy or invalid. The route is off by default, and its use is limited per customer. Design D14 and ADR-0017 record the decisions.

**Out of scope:**
- event categories (Stage III search by type);
- collaborative filtering (not enough data);
- Legacy changes;
- production cutover, which stays NO-GO.

## Capabilities

### New Capabilities

- `event-recommendations`: personalized, explainable event recommendations for customers, served by an independent Recommendations service, with a cold-start fallback and degraded modes.
- `customer-preferences`: a customer's own free-text event preferences, which recommendations use.
- `caching-policy`: what each type of data may be cached as, where (browser, Gateway, Recommendations' distributed cache), for how long and how it is invalidated, including what must never be cached.
- `recommendations-web`: the React carousel, preferences panel and chat side panel for customers.
- `event-chat`: a customer's free-text questions about upcoming events, answered by a chat model grounded on one page of retrieved events, with validated citations, streaming, a deterministic fallback, usage limits and a choice of chat provider (local Ollama by default, or OpenAI-compatible).

### Modified Capabilities

- `gateway-stage-i`: the single public entrypoint also routes the customer's recommendation, preference and chat routes to Recommendations.
- `hexagonal-modules`: Recommendations joins Identity, Events and Ticketing as an independently deployable service with its own database and migrations.
- `ticketing-inventory-queries`: Ticketing exposes purchase signals to an authenticated internal caller through its query port, without ticket, seat or order identifiers.

## Impact

- **New code:**
  - `services/recommendations/`: service, migrations, Dockerfile, tests and a smoke script;
  - `frontend/src/`: the carousel, the preferences panel, the chat panel and their API clients.
- **Changed code:**
  - `services/ticketing/` (private signals endpoint and query port);
  - `services/events/` (cache headers and ETag on the public catalog and detail);
  - `gateway/three-service-preview.conf` (new routes and the shared cache);
  - `scripts/h5_gateway_contract_check.py` and `scripts/verify_h5_frontend_openapi.py` (fourth service).
- **Infrastructure:**
  - the H5 Compose overlay gains the Recommendations service, its pgvector database and Redis;
  - a separate optional overlay adds Ollama for local runs;
  - CI gains a `recommendations` job and runs Recommendations in the `h5-gateway-stage-i` job.
- **Dependencies:** for the new service, `redis`, `pgvector` and `numpy`, plus the same FastAPI, SQLAlchemy, Alembic and httpx stack as the other services (including the `opentelemetry-api<1.46` pin). New images: `pgvector/pgvector:pg16` (already cached locally), `redis:7-alpine` and, for local runs only, `ollama/ollama`.
- **APIs:**
  - new: `GET /api/v1/me/recommendations`, `GET/PUT /api/v1/me/preferences`, `POST /api/v1/me/chat`, and the private Ticketing signals routes under `/api/v1/internal/`;
  - changed: the public Events catalog and detail now return caching headers and may answer 304. No response body changes.
- **Docs:**
  - `docs/ADR-0015-*.md`, `docs/ADR-0016-*.md` and `docs/ADR-0017-*.md`;
  - `docs/ENTREGA-ETAPA-II.md` and `docs/ETAPA-II-DEMO-GUIA.md`;
  - `README.md`, `docs/BITACORA.md`;
  - evidence under `docs/evidencias/2026-12-1X-stage-ii-recommendations-cache/`.
- **Legacy:** untouched. Its React build hides the new panels.

## Rollback plan

- **Recommendations service:** opt-in and only in disposable H5 environments. Reverting the PR removes the service, its Compose entries and its Gateway routes. Its database lives in tmpfs, so there is no data to migrate back.
- **Ticketing signals:** behind `RECOMMENDATION_SIGNALS_ENABLED`, off by default, which answers 404. Turning the flag off cuts Recommendations off from history and popularity; Recommendations then serves preference-only or date-ordered results and marks them degraded. There is no Ticketing schema change.
- **Events caching headers:** headers only, with no schema change. Reverting the commit restores the previous responses. Clients that ignore the headers are unaffected.
- **Gateway cache:** removing the `proxy_cache` directives from the configuration and recreating the Gateway container turns it off. The cache lives in the container, so recreating it also empties the cache.
- **Redis:** optional at runtime. If Redis is unreachable, Recommendations bypasses the cache and computes every request.
- **Embedding provider:** setting the provider to `disabled` (`EMBEDDING_PROVIDER=disabled`) turns off the dense ranking. Recommendations keeps answering with the lexical and popularity rankings.
- **Chat:** `CHAT_ENABLED` is off by default, which answers 404 on the chat route. `CHAT_PROVIDER=disabled` keeps the route and answers with the deterministic fallback; switching a remote `openai_compat` provider back to `ollama` keeps the text on the platform. Nothing of a chat turn is stored, so there is nothing to migrate back.
- **OpenSpec:** if the change is not approved, nothing is archived. If the archive is reverted, `openspec validate --all --strict` must still pass.
