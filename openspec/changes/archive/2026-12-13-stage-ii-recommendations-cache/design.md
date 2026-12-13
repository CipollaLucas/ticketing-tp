# Design: stage-ii-recommendations-cache

## Context

See `proposal.md` (Why) for the motivation, and the delta specs for the required behavior. This section covers only the current state that shapes the approach.

**H5 today.** Identity (8001), Events (8002) and Ticketing (8003) each run with their own PostgreSQL behind `gateway/three-service-preview.conf` (NGINX). They run in a disposable Compose stack (`docker-compose.h3-contract.yml`, `docker-compose.h4-live.yml`, `docker-compose.h5-gateway-preview.yml`) and in the `h5-gateway-stage-i` CI job.
- **Services:** each one installs `http_audit` (method, path, status, duration and a sanitized `X-Request-ID`) and verifies bearers through Identity's `/api/v1/internal/auth/introspect` with `X-Internal-Service-Token`. Private routes check a second shared secret with `compare_digest`, and a feature flag (off by default) turns them into a 404.
- **Gateway:** it already answers 404 to `/api/v1/internal/` and 503 to routes that were never extracted. The two `add_header Cache-Control "no-store" always` lines (28 and 64) apply only to those responses, which NGINX produces itself. They keep a browser from storing a fail-closed error, and `docs/H5-GATEWAY-ROUTE-SECURITY-EVIDENCE.md` asserts them. They stay as they are.

**Data available for recommendations:**

- **Events** (`GET /api/v1/events`, `GET /api/v1/events/{id}`): public, unauthenticated. They return `id`, `owner_id`, `name`, `description`, `venue`, `start_at`, `end_at`, `status` and timestamps. The catalog lists only published events that have not started, with at most 100 per page. Detail also returns published events that have already started, and 404 for drafts. Neither route sends caching headers.
- **Ticketing:** `orders` (`customer_id`, `event_id`, `created_at`), `order_items` and `tickets` (`status = 'valid'`), with an index on `orders.customer_id`. No route exposes purchases per customer or sales per event to another service.
- **Neither service** has event categories or customer preferences.

**Local resources.** An RTX 2070 (8 GB) with the NVIDIA container runtime. The `ollama` Docker volume, which belongs to another project, already holds `embeddinggemma:300m`, `embeddinggemma-2:270m` and `gemma4:e4b`. The `pgvector/pgvector:pg16` and `ollama/ollama:0.40.5` images are cached locally. `/home`, which holds Docker's data, is at 97 % with about 26 GB free.

## Goals / Non-Goals

**Goals:**
- Recommendations that take milliseconds per request once warm, with no generative model in the request path.
- Every ranking decision explainable from the event data, the customer's purchases and their preferences.
- Each dependency failure has a defined behavior:
  - Identity fails closed;
  - the other dependencies degrade, and the response says so;
  - Redis is skipped.
- One cache policy table that answers what, where, TTL and invalidation for each type of data, which is what the assignment asks.
- CI runs fully without a model or network access to providers.

**Non-Goals:**
- Collaborative filtering, learning-to-rank or any trained model of our own.
- Event categories and search by type, which belong to Stage III.
- Caching anything on the purchase path, or caching Identity introspection.
- Backup and restore of the Recommendations database, which lives in tmpfs and holds only preferences and derived vectors.
- Explicit purge of the Gateway cache. Open-source NGINX has none; the Gateway relies on short TTLs.
- High availability of Redis.

## Decisions

### D1. A fourth H5 service, laid out like the other three

`services/recommendations/` follows the Ticketing and Identity layout, listens on port 8004 and owns a `pgvector/pgvector:pg16` database:

```
recommendations_service/
  domain/        pure: profile weights, lexical TF-IDF, RRF, MMR, reasons (no FastAPI/SQLAlchemy/httpx)
  application/   ports + use cases: recommend_for_customer, read/save preferences
  adapters/      identity_http, events_http, ticketing_http, embeddings_openai_compat,
                 embeddings_disabled, pg_store (preferences + vectors), redis_cache, null_cache
  http.py        FastAPI routes;  http_audit.py;  settings.py;  main.py;  reindex.py (warm-up CLI)
```

An architecture test, like the existing ones, fails if `domain/` imports a framework, an ORM or an HTTP library. `pyproject.toml` pins `opentelemetry-api<1.46`, as the other services do.

*Alternatives:*
- **A module in Legacy:** it widens the #66 parity gap, and `ARCHITECTURE-MIGRATION.md` builds Stage II on H5.
- **A module inside Events:** Events would need purchase data and a vector store, which blurs its boundary.

### D2. Read other services through their APIs at request time; replicate nothing

Recommendations calls Events (public catalog and detail), Ticketing (private signals) and Identity (introspection) directly over the Compose network. It forwards its sanitized `X-Request-ID` on every hop, and each call has a 2 s timeout. It stores only what it owns: preferences, and the embeddings derived from public event text.

*Alternatives:*
- **Replicating events and orders through messages:** that needs the queue infrastructure of Stage III.
- **Reading the other databases:** it violates `hexagonal-modules`.

### D3. Ticketing purchase signals behind a query port

Two read-only routes, under the prefix the Gateway already blocks:
- `GET /api/v1/internal/recommendation-signals/customers/{customer_id}/purchases?limit=50` returns `[{event_id, tickets, last_purchased_at}]`, newest first.
- `GET /api/v1/internal/recommendation-signals/popularity?days=90&limit=500` returns `[{event_id, tickets}]`, most sold first.

Both count tickets with `status = 'valid'`, joined through `order_items` to `orders`, so Stage III refunds will lower the counts without an API change. A `PurchaseSignalsPort` in `application.py` keeps SQL out of the route handlers, as the `ticketing-inventory-queries` spec asks. The routes are protected as follows:
- `RECOMMENDATION_SIGNALS_ENABLED` is off by default and answers 404;
- `RECOMMENDATIONS_INTERNAL_TOKEN` must be at least 32 characters, and `compare_digest` checks it;
- every response sends `Cache-Control: no-store`.

There is no migration; the existing indexes cover these queries at this scale.

### D4. Hybrid content-based ranking: three rankings, weighted RRF, then MMR

See [ADR-0016](../../../../docs/ADR-0016-hybrid-recommender.md) for the recorded decision (D4–D6).

```mermaid
flowchart LR
  H[Purchased events<br/>Ticketing] --> P[Profile]
  Q[Preference text] --> P
  C[Catalog copy<br/>Events] --> K[Candidates:<br/>published, not started,<br/>not bought]
  P --> D[Dense ranking<br/>embeddings + pgvector]
  P --> L[Lexical ranking<br/>TF-IDF]
  S[Tickets sold, 90 days<br/>Ticketing] --> R[Popularity ranking]
  K --> D & L & R
  D & L & R --> F[Weighted RRF] --> M[MMR] --> O[Top N + reasons]
```

| Element | Value |
|---|---|
| Candidates | From the catalog copy (up to 500 events): published, `start_at > now`, and not in the customer's purchases. **Limit (`PURCHASES_LIMIT = 50`, qualified in the `event-recommendations` spec):** the exclusion covers the customer's 50 most recent purchased events, the only ones fetched from Ticketing, so a customer holding tickets for more than 50 distinct events can be recommended one of their oldest. Fetching up to 200, Ticketing's maximum, while the profile keeps 50 is a one-line follow-up that was not taken. |
| History | The latest 50 purchased events. Weight = `(1 + ln tickets) * 0.5 ^ (age_days / 90)`, a 90-day half-life. |
| Dense score | Mean, over the parts present, of `cos(weighted centroid of purchased-event vectors, e)` and `cos(preference query vector, e)`. |
| Lexical score | TF-IDF with sublinear tf and smoothed idf over candidates and history. Tokens come from name, venue and description, with accents folded and Spanish and English stopwords removed, plus `venue:<slug>` and `organizer:<owner_id>` tokens. The profile is the weighted sum of the purchase vectors plus the preference vector. |
| Popularity | Valid tickets sold in the last 90 days. Only events with at least one ticket enter this ranking. |
| Fusion | `score(e) = sum over rankings s of w_s / (60 + rank_s(e))`, with `w_dense = 1.0`, `w_lexical = 0.7` and `w_popularity = 0.3`. Only the rankings that exist take part. `rank_s(e)` is the standard competition rank: events whose scores in ranking `s` are equal to 9 decimals share the best rank (1, 1, 3). Without this, equal sales would break dense ties by id and cancel the dense signal. |
| Diversity | MMR over the top 30 fused items, with `λ = 0.7`: `λ * relevance(e) - (1 - λ) * max similarity to the items already picked`. Redundancy similarity is the dense cosine when available, otherwise the lexical one. **Relevance keeps the magnitude of the signals** instead of the RRF rank, which is nearly flat inside a pool of 30: `relevance(e) = sum of w_s * v_s(e) / sum of w_s` over the signals present, with `v_dense` and `v_lexical` the cosines clipped to `[0, 1]` and `v_popularity = tickets / best tickets in the pool`, then divided by the best relevance in the pool. The RRF score only decides who enters the pool and is the `score` in the response, which is therefore not monotonic with the final order. |
| Ties | Earlier start, then event id. Scores are rounded to 9 decimals before any comparison, so floating-point noise never decides. |
| Cold start | No history and no preferences: popularity only, with the `popularity` strategy. With no sales either: earliest start. |

**Why each ranking:**
- **Dense** places "saxophone and trumpet concert" near "jazz night", with no words in common.
- **Lexical** catches exact names (artist, "Teatro Colón", the organizer) that embeddings blur. It also keeps working when the model is down.
- **Popularity** is the only signal for a new customer, and it breaks near-ties.

RRF fuses ranks, not raw scores, because cosines from different spaces cannot be compared and would need calibration. The weights are starting values; changing them changes no spec.

**Reasons.** Each picked item gets reasons in this order, keeping at least one: `same_venue` or `same_organizer` (a special token matched a purchase), `similar_to_purchase` (the nearest purchased event by the item's strongest signal, with its name), `matches_preferences` (with up to three shared terms), `popular` (the item is in the popularity ranking), and `starting_soon` (only when none of the others applies).

**Response contract:**

```json
{
  "items": [
    {
      "event": {"id": "…", "name": "…", "venue": "…", "start_at": "…", "end_at": "…", "owner_id": "…"},
      "score": 0.0312,
      "reasons": [{"kind": "similar_to_purchase", "event_id": "…", "event_name": "…"}]
    }
  ],
  "strategy": "hybrid",
  "degraded": false,
  "signals": {"semantic": "ok", "lexical": "ok", "history": "ok", "popularity": "ok", "preferences": "ok"},
  "generated_at": "2026-12-13T12:00:00Z"
}
```

`strategy` is `hybrid` or `popularity`. Each signal is a string: `ok` or `unavailable`, and for the semantic signal also `disabled`. `degraded` is true when any signal, `preferences` included, is not `ok`.

- **304:** the `ETag` excludes `generated_at`, so a 304 keeps the `generated_at` the client received earlier.
- **Candidates without a vector:** `v_dense = 0` for a candidate that has no vector, and `w_dense` stays in the denominator of its relevance.

*Alternatives:*
- **A weighted sum of normalized scores:** fragile across score distributions.
- **LLM reranking:** seconds per request and a provider cost, and owner-written descriptions would reach a prompt.
- **Collaborative filtering:** too few customers and orders.
- **Categories:** they would need an Events schema change. They move to Stage III.

### D5. Embeddings through a provider port; `embeddinggemma` on Ollama by default

`EmbeddingPort.embed(texts, kind) -> list[vector]`, where `kind` is `document` or `query`. There are two adapters:

- **`openai-compatible`:** `POST {base_url}/embeddings` over httpx, with no vendor SDK. It is meant for Ollama (`http://h5-ollama:11434/v1`) and for OpenAI (`https://api.openai.com/v1`, with an API key); the OpenAI case is untested. Other providers can be added as another adapter or through their own compatible endpoint, without changing the use case.
- **`disabled`:** always unavailable. CI uses it, and so does any environment without a model. The semantic signal reports `disabled`.

Each request has a 3 s timeout and at most 64 texts. A failure or timeout makes the semantic signal `unavailable` for that request; nothing is retried in the request path.

**Default model: `embeddinggemma:300m`.** It is a dedicated multilingual embedding model of 768 dimensions, small enough for CPU. `gemma4:e4b` is a generative model and is not trained to produce similarity vectors. Requests use EmbeddingGemma's task prompts:
- documents: `title: {name} | text: {venue}. {description}`;
- preference queries: `task: search result | query: {text}`.

The adapter shipped before task 2.1. Task 2.1 ran on 2026-12-13 (evidence: `spike-embeddings.md`): `embeddinggemma:300m` returns 768 dimensions and ranks the related events above every unrelated one for three Spanish queries on synthetic data, on CPU and GPU, so the default stays. The alternative `embeddinggemma-2:270m` could not be run there (MLX runtime missing) and has 512 dimensions, which the `vector(768)` store would not accept without a migration. The originally pinned image `ollama/ollama:0.40.5` did not find `embeddinggemma:300m` in the shared `ollama` volume and `ollama/ollama:0.32.5` did, so the overlay's image is now `${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}`. The `openai-compatible` adapter has been run against Ollama and stub endpoints, never against OpenAI. The chosen model id is configuration, so the check changes no spec.

**Dimensions.** The store is `vector(768)` and the adapter sends no `dimensions` parameter. An OpenAI-compatible provider must return 768-dimensional vectors; otherwise the semantic signal is always `unavailable`.

**Privacy.** Only the event text and the preference text are sent, never ids, usernames or tokens. With Ollama nothing leaves the machine. ADR-0016 records the OpenAI case.

*Alternatives:*
- **LiteLLM or LangChain:** heavy dependencies, which AGENTS.md asks to justify, for two HTTP calls.
- **`bge-m3`:** it would need a new 1.2 GB download.
- **OpenAI as the default:** it needs a key and sends data off the machine.

### D6. Vectors live in pgvector, keyed by content

The table is `event_embeddings(event_id, model, content_sha256, dims, embedding vector, created_at)`, with the primary key `(event_id, model, content_sha256)`. The migration runs `CREATE EXTENSION IF NOT EXISTS vector`.

- **On each request,** the vectors of candidates and purchased events that are missing for the current model and text are embedded in one batch and inserted with `ON CONFLICT DO NOTHING`.
- **A changed description or a new model** produces a new key, so stale vectors are never read.
- **The dense ranking** is computed in SQL (`1 - (embedding <=> :q)`) over the candidate keys. The vectors of every candidate (up to 500) are loaded for the request, because the MMR pool is the top 30 by fused score and is known only after fusion.
- **The index:** with hundreds of events an exact scan is enough. An HNSW index is Stage III scaling work.
- **Warm-up:** `python -m recommendations_service.reindex` embeds the whole catalog, so the first demo request does not pay the embedding cost.

*Alternatives:*
- **Float arrays and NumPy:** no extension, but the ranking would not be SQL.
- **Redis vector search:** it mixes an evictable cache with a durable index.
- **A vector database (Qdrant, Chroma):** another service for no benefit at this size.

### D7. Caching policy by type of data (ADR-0015)

See [ADR-0015](../../../../docs/ADR-0015-caching-strategy.md) for the recorded decision (D7–D9).

| Data | Browser | Gateway (CDN role) | Redis (Recommendations) | Invalidation |
|---|---|---|---|---|
| Public catalog | `public, max-age=10` + ETag | `s-maxage=30` | Copy, 60 s | TTL; ETag revalidation |
| Published event detail | `public, max-age=15` + ETag | `s-maxage=30` | Purchased events, 10 min | TTL; ETag revalidation |
| Missing or draft detail (404) | `no-store` | Not stored | Not stored | — |
| Popularity | — | — | 5 min | TTL |
| Preference embedding | — | — | 24 h | Content address (`sha256(text)` + model) |
| Event embeddings | — | — | pgvector (durable index) | Content address (D6) |
| Customer's computed list | `private, no-cache` + ETag, `Vary: Authorization` | Never | 2 min | DEL on preference save; fingerprint mismatch; any item started |
| Preferences | `no-store` | Never | Never (database) | — |
| Inventory, purchases, orders, tickets, auth | `no-store` (unchanged) | Never | Never | — |
| Identity introspection | — | — | Never | — |

The three invalidation styles are deliberate:
- **TTL** where the owner of the data cannot notify Recommendations: Events and Ticketing do not know Redis.
- **Explicit deletion** where Recommendations owns the write: preferences.
- **Content addressing** where the key can be the data itself: embeddings.

The worst-case staleness of a public read is 40 s for the catalog (10 s in the browser plus 30 s at the Gateway) and 45 s for detail. The purchase path never reads cached data, so a stale "published" event still cannot be sold (the `caching-policy` spec).

### D8. Gateway: an NGINX `proxy_cache` scoped to two locations

```nginx
proxy_cache_path /var/cache/nginx/public_events levels=1:2 keys_zone=public_events:10m
                 max_size=50m inactive=10m use_temp_path=off;
# inside `location = /api/v1/events` and `location /api/v1/events/` only:
proxy_cache public_events;
proxy_cache_bypass $http_authorization;   # never serve a shared copy to a bearer
proxy_no_cache     $http_authorization;   # never store a response to a bearer
proxy_cache_lock on;  proxy_cache_lock_timeout 3s;          # collapse concurrent misses
proxy_cache_revalidate on;                                  # If-None-Match upstream on expiry
proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;
add_header X-Cache-Status $upstream_cache_status always;
```

There is no `proxy_cache_background_update`. An expired entry is revalidated in the request that finds it, so the status is deterministic: `REVALIDATED` or `EXPIRED` when Events answers, and `STALE` when it does not. Concurrent requests during that revalidation get the stored copy with `UPDATING`.

- **TTL:** there is no `proxy_cache_valid`. NGINX takes it from the upstream `Cache-Control`, where `s-maxage` takes precedence over `max-age`. Responses marked `no-store`, `no-cache` or `private` are never stored.
- **Excluded routes:** the regex locations for orders, zones and inventory take precedence over `/api/v1/events/` and have no cache directives. Writes (`POST` and `PATCH`) are not cacheable methods.
- **Stale entries:** `inactive=10m` bounds how long a stale copy can be served while Events is down.
- **Recommendations routes:** `/api/v1/me/recommendations` and `/api/v1/me/preferences` are added as exact-match locations to `h5-recommendations:8004`, with no cache directives.
- **CI:** the static route-ownership check (`scripts/h5_gateway_contract_check.py`) learns the new routes, and `nginx -t` runs.

### D9. Redis cache-aside in Recommendations; skipped when down

The image is `redis:7-alpine`, run with `--save "" --appendonly no --maxmemory 64mb --maxmemory-policy allkeys-lru`; a cache needs no persistence. A `CachePort` has two adapters, `redis_cache` and `null_cache`. Any Redis error, or a 200 ms timeout, switches that request to `null_cache`, logs it once, and sets `X-Recommendations-Cache: BYPASS`.

| Key | Content | TTL |
|---|---|---|
| `rec:v1:catalog` | Catalog copy and its sha256 | 60 s |
| `rec:v1:popularity:90d` | `{event_id: tickets}` and its sha256 | 300 s |
| `rec:v1:event:{id}` | Public detail of a purchased event | 600 s |
| `rec:v1:qemb:{model}:{sha256}` | Preference query vector | 24 h |
| `rec:v1:list:{customer_id}` | `{fingerprint, body}` | 120 s |

**Fingerprint.** It is the sha256 of the customer's purchase signals, their preferences' `updated_at`, the catalog sha, the popularity sha, `limit`, the embedding model id and the algorithm version.
- **Every request** fetches purchases fresh from Ticketing (one indexed query) and reads the other inputs from Redis.
- **A hit** needs a matching fingerprint and no item that has started. So a purchase, a new catalog copy or a preference change can never serve an old list.
- **Degraded responses are not cached,** so a recovered model is used on the next request.

**ETag.** The recommendation `ETag` hashes `items`, `strategy` and `signals`, not `generated_at`. Equal results revalidate to 304.

*Alternatives (ADR-0015):*
- **In-process memory:** no infrastructure, but each replica has its own copy, and an explicit delete does not reach the others.
- **A PostgreSQL `UNLOGGED` table:** it loads the database the cache should relieve, and the TTL has to be written by hand.
- **Memcached:** key/value only, with nothing to reuse in Stage III.
- **Valkey:** a BSD fork with the same protocol, which can replace Redis without a code change.
- **Varnish:** it has explicit purge, but it would be one more component in front of NGINX.

### D10. Events: `Cache-Control`, `ETag` and 304 on public reads

The catalog and detail handlers serialize the response deterministically (sorted keys, ISO timestamps) and set `ETag: "<first 32 hex chars of sha256(body)>"`. They compare `If-None-Match`, which may hold several values or `W/` prefixes, and answer 304 with the same `ETag` and `Cache-Control` when one matches. A 404 sets `no-store`. Response bodies do not change. The catalog only lists events that have not started, so its ETag changes on its own when an event starts.

### D11. Composition, Ollama and CI

- **`docker-compose.h5-gateway-preview.yml`** gains:
  - `h5-recommendations-db` (pgvector, tmpfs);
  - `h5-redis`;
  - `h5-recommendations` (healthcheck on `/health`);
  - `h5-recommendations-smoke`;
  - the signal settings for `h4-ticketing`.

  The Gateway now `depends_on` Recommendations. NGINX resolves its upstream hostnames when it starts, so the service must be part of the base H5 stack, not of an extra overlay. The existing `F=(…)` file list in the guide and in CI stays the same.
- **The new secret** `H5_SIGNALS_TOKEN` is generated like `H4_SALES_TOKEN`. The guide appends it to an existing `~/.h5-demo.env` if it is missing.
- **`docker-compose.h5-ollama.yml`** is optional and local only. It adds `h5-ollama` (`${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}`, the version verified against the shared volume; `OLLAMA_NOPRUNE=1`) and points Recommendations at it.
  - The model volume is declared `external: true` with `name: ${H5_OLLAMA_VOLUME:-h5-ollama-models}`, so Compose never creates or removes it, `down -v` included.
  - The mount mode is `${H5_OLLAMA_MOUNT_MODE:-rw}`. On this machine it is `H5_OLLAMA_VOLUME=ollama` and `H5_OLLAMA_MOUNT_MODE=ro`, which reuses the downloaded models without writing to the other project's volume.
  - Teammates create `h5-ollama-models` and pull `embeddinggemma` into it (about 600 MB).
  - `docker-compose.h5-ollama-gpu.yml` adds the NVIDIA device reservation, so machines without a GPU can still run the CPU overlay.
- **CI:**
  - a new `recommendations` job with `pgvector/pgvector:pg16` and `redis:7-alpine` service containers runs ruff, mypy, pytest (the PostgreSQL and Redis tests included), `alembic upgrade head`, a health probe and `docker build`;
  - `h5-gateway-stage-i` builds, migrates and starts Recommendations with the `disabled` embedding provider, runs `h5_recommendations_smoke.py` after the Stage I smoke, and checks the correlation of one recommendation request across every hop (`scripts/verify_h5_correlation.py`);
  - CI never contacts a model provider.

### D12. React: carousel and preferences panel

`frontend/src/recommendationsApi.ts` validates the response shape, as `eventApi.ts` does. `RecommendationsCarousel.tsx` and `PreferencesPanel.tsx` render for `role === 'customer'` on the catalog view after login, as the `recommendations-web` spec says, and reuse the in-memory bearer.
- **Responses:** a 404 or 503 hides the section; a 401 reuses the existing expired-session message; `degraded` shows a short notice.
- **Carousel:** a horizontal list of focusable cards, moved with the arrow keys; Enter opens the existing event detail.
- **Tests:** Vitest covers the states and the keyboard behavior. `scripts/verify_h5_frontend_openapi.py` adds the Recommendations OpenAPI, so the client methods are checked against the live service.

### D13. Demo data and an optional offline evaluation

`services/recommendations/demo/` holds a clearly synthetic dataset and a seed script:
- about 24 Spanish-language events across music, theatre, comedy, sport, family and tech, at several venues, from three organizers;
- four customers registered through the Gateway: a jazz fan, a theatre and comedy fan, and a football fan, each with a few purchases, plus a cold-start customer with none.

The seed goes through the Gateway only, as a user would, so the demo and the smoke exercise the real path.

The optional evaluation (`evaluate.py`) holds out the latest purchase and reports hit-rate@5 for popularity only, lexical plus popularity, and hybrid, with the service's own ranking code. Besides the named personas it builds a simulated population (200 customers by default, seeded) because the personas alone are anecdotal: three trials, since the cold-start persona has no purchase to hold out. For that population it adds percentile-bootstrap intervals (also for the paired differences between strategies), a weight-sensitivity table (the RRF weights changed only inside the report) and a descriptive summary of the nearest-purchase dense similarity. With synthetic data it validates the pipeline, not real-world quality, and the evidence says so.

### D14. Stretch: a conversational panel, outside this spec set

> **Moved (2026-12-13):** the panel is specified, designed and built in its own change, `stage-ii-event-chat` (branch `feat/stage-ii-event-chat`, separate PR). The text below is the original stretch note and is kept as history; the new change supersedes it.

If every required and should-have task is done, a side panel could answer free-text requests. It would use the hybrid ranking with the query as an extra profile part, plus a `ChatPort` (`gemma4:e4b` on Ollama, or OpenAI through the same compatible adapter). The chat model would be allowed to cite only the retrieved event ids, and its output would be validated. If it failed, the panel would fall back to the plain list.

Its requirements would be added to the specs through `openspec-update-change` before any code. Because event descriptions are written by owners, they would reach the prompt as delimited data, not instructions.

## Sequence diagrams

**Recommendation request, with an empty cache and with a cache hit.**

```mermaid
sequenceDiagram
    participant B as Browser
    participant G as Gateway
    participant R as Recommendations
    participant I as Identity
    participant T as Ticketing
    participant X as Redis
    participant E as Events
    participant M as Embedding provider
    participant V as pgvector
    B->>G: GET /api/v1/me/recommendations (Bearer)
    G->>R: forward (no shared cache, X-Request-ID)
    R->>I: introspect (never cached)
    I-->>R: customer
    R->>T: purchases(customer) [fresh, 2 s]
    T-->>R: [{event_id, tickets, last}]
    R->>X: GET catalog, popularity, list:{customer}
    alt list cached, fingerprint matches, no item started
        X-->>R: body
        R-->>B: 200 (X-Recommendations-Cache: HIT, ETag, private, no-cache)
    else miss
        opt catalog or popularity missing
            R->>E: GET /api/v1/events?limit=100&offset=… [2 s]
            R->>T: popularity(90 days) [2 s]
            R->>X: SET catalog 60 s, popularity 300 s
        end
        R->>X: GET event:{id} for purchased events (else GET Events detail, SET 600 s)
        R->>V: vectors for candidates and history (model, content hash)
        opt vectors missing or preference query not cached
            R->>M: embed batch [3 s]
            alt provider answers
                R->>V: INSERT … ON CONFLICT DO NOTHING
            else timeout or disabled
                Note over R: semantic = unavailable / disabled, degraded = true
            end
        end
        R->>R: dense + lexical + popularity, weighted RRF, MMR, reasons
        opt not degraded
            R->>X: SET list:{customer} {fingerprint, body} 120 s
        end
        R-->>B: 200 (X-Recommendations-Cache: MISS, ETag, private, no-cache)
    end
```

**Saving preferences invalidates the computed list.**

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as Recommendations
    participant I as Identity
    participant P as Recommendations DB
    participant X as Redis
    B->>R: PUT /api/v1/me/preferences {text}
    R->>I: introspect
    I-->>R: customer
    R->>P: UPSERT preferences (text, updated_at = now)
    R->>X: DEL list:{customer}
    Note over R,X: Redis down: the DEL is skipped, but updated_at<br/>is part of the fingerprint, so the old list still misses
    R-->>B: 200 (no-store)
```

**Public catalog through the Gateway: miss, hit, revalidation and stale.**

```mermaid
sequenceDiagram
    participant B as Browser
    participant G as Gateway cache
    participant E as Events
    B->>G: GET /api/v1/events (no Authorization)
    G->>E: forward
    E-->>G: 200, ETag e1, public, max-age=10, s-maxage=30
    G-->>B: 200 (X-Cache-Status: MISS)
    B->>G: same request within 30 s
    G-->>B: 200 from cache (X-Cache-Status: HIT)
    Note over B: after 10 s the browser revalidates
    B->>G: If-None-Match: e1
    G-->>B: 304 from cache (entry still fresh)
    Note over G: after 30 s the entry is stale
    B->>G: GET /api/v1/events
    G->>E: If-None-Match: e1 (proxy_cache_revalidate)
    alt Events up, unchanged
        E-->>G: 304
        G-->>B: 200 (X-Cache-Status: REVALIDATED)
    else Events down
        G-->>B: 200 stored copy (X-Cache-Status: STALE)
    end
```

## Risks / Trade-offs

- **[Deadline 2026-12-14]** → Tasks are ordered by tier: required, then should, then could. UI and stretch work start only after the API, cache and evidence are green. Anything unfinished moves to `## Descoped / deferred` with a reason.
- **[Ollama may need to write to a read-only volume]** → Task 2.1 tries it first with `OLLAMA_NOPRUNE=1`. If it fails, the fallback is a project-owned volume and an `embeddinggemma` download of about 600 MB, which needs the user's approval. The `ollama` volume is never mounted read-write.
- **[Embedding quality in Spanish, or a wrong prompt format]** → The task 2.1 spike checks the ordering on the demo data before the adapter is built. Lexical and popularity still rank if the dense signal disappoints.
- **[The Gateway cache leaks a personal response]** → The cache is scoped to two public locations, bypassed whenever `Authorization` is present, and NGINX does not store `private`, `no-cache` or `no-store` responses. The smoke asserts that no `/api/v1/me/*` response ever shows `HIT`.
- **[Stale public data after an unpublish]** → Bounded at 45 s. Purchase admission still reads the sale gate, and the smoke checks that a purchase of a cached, unpublished event fails.
- **[First-request latency from embedding]** → The `reindex` warm-up runs before the demo. The 3 s timeout degrades the request instead of blocking it.
- **[A Ticketing call on every recommendation, cache hits included]** → It is one indexed query. Without it, a purchase made moments earlier could not be excluded, as the spec requires.
- **[Disk at 97 %]** → Run `df -h` before building. The new images are small (Redis) or already cached (pgvector, Ollama). No pruning without the user's permission.
- **[Synthetic demo data inflates evaluation numbers]** → The evidence states the dataset's origin and reads the numbers as pipeline checks.
- **[Longer CI]** → The new smoke reuses the running stack and data from the Stage I smoke. The `recommendations` job runs in parallel with the others.

## Migration Plan

1. **Ticketing:** deploy the signals routes with the flag off. Nothing changes for existing callers.
2. **Events:** deploy the caching headers. Clients that ignore them see the same bodies.
3. **Gateway and stack:** start Redis and the Recommendations database, run `alembic upgrade head` (which creates the `vector` extension), start Recommendations, then turn on the Ticketing signals flag in the H5 overlay and recreate the Gateway with the new configuration.
4. **Demo only:** seed the data, start Ollama, and run the `reindex` warm-up.

**Rollback:** see `proposal.md` (Rollback plan). Each layer has its own switch: the signals flag, the provider set to `disabled`, Redis as optional, and the Gateway cache removed from the configuration. Legacy is untouched.

## Open Questions

- The fusion weights, `λ` and the half-life are starting values. The optional evaluation may tune them; that changes no spec.
- Whether `embeddinggemma-2:270m` beats `embeddinggemma:300m` on the demo data: not answerable here (it did not run, and it has 512 dimensions); see D5.
