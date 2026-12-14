# ADR-0015 — Caching strategy by type of data

> **Estado actual (14/12/2026): GO para el despliegue del TP con datos sintéticos**, por decisión del responsable. Las menciones anteriores a NO-GO conservan el contexto histórico. Ver [decisión](H5-TECHNICAL-ACCEPTANCE-DECISION.md) y [ensayo](evidencias/2026-12-14-legacy-rehearsal-automated.md).

Status: Accepted (2026-12-13; proposed 2026-12-12). Implemented and merged in [PR #117](https://github.com/CipollaLucas/ticketing-tp/pull/117) (`1dcc948`), with CI green on its head `b9183de`; accepted when the change was archived. Decided in the OpenSpec change `stage-ii-recommendations-cache` (design D7–D9); implemented in that change. The status becomes Accepted in the archive commit, after the pull request is approved and CI is green. Complements [ADR-0005](ADR-0005-microservices-hexagonal.md) and [ADR-0013](ADR-0013-events-ticketing-sale-gate.md). No production cutover (still NO-GO).

## Context

The Stage II assignment asks the team to "define what to cache, where (client, CDN, service, distributed), the invalidation policy and the TTL for each type of data".

Today nothing in the platform is cached on purpose:
- The public Events catalog (`GET /api/v1/events`) and event detail (`GET /api/v1/events/{id}`) are unauthenticated and send no caching headers.
- Every other route sends `no-store`.
- The Gateway (`gateway/three-service-preview.conf`, NGINX) adds `Cache-Control: no-store` only to the fail-closed responses it produces itself (404 on `/api/v1/internal/`, 503 on routes that were never extracted). Those two lines stay as they are.

The new Recommendations service (see [ADR-0016](ADR-0016-hybrid-recommender.md)) reads the catalog, popularity and purchased-event details on every request, so it needs a short-lived cache of its own.

The purchase path is protected by locks, idempotency keys and the sale gate of ADR-0013. A cache must never weaken it.

## Decision

One policy table covers every type of data. Each row answers what, where, for how long and how it is invalidated.

| Data | Browser | Gateway (CDN role) | Redis (Recommendations) | Invalidation |
|---|---|---|---|---|
| Public catalog | `public, max-age=10` + ETag | `s-maxage=30` | Copy, 60 s | TTL; ETag revalidation |
| Published event detail | `public, max-age=15` + ETag | `s-maxage=30` | Purchased events, 10 min | TTL; ETag revalidation |
| Missing or draft detail (404) | `no-store` | Not stored | Not stored | — |
| Popularity | — | — | 5 min | TTL |
| Preference embedding | — | — | 24 h | Content address (`sha256(text)` + model) |
| Event embeddings | — | — | pgvector (durable index) | Content address (`event_id`, model, `content_sha256`) |
| Customer's computed list | `private, no-cache` + ETag, `Vary: Authorization` | Never | 2 min | DEL on preference save; fingerprint mismatch; any item started |
| Preferences | `no-store` | Never | Never (database) | — |
| Inventory, purchases, orders, tickets, auth | `no-store` (unchanged) | Never | Never | — |
| Identity introspection | — | — | Never | — |

### Layers

- **Browser:** the Events service sets `Cache-Control` and a strong `ETag` (first 32 hex characters of the sha256 of a deterministic body) on the catalog and the detail. It answers 304 when `If-None-Match` matches. A 404 sets `no-store`. Response bodies do not change.
- **Gateway, in the CDN role:** an NGINX `proxy_cache` (`public_events`, 10 MB of keys, `max_size=50m`, `inactive=10m`) scoped to two locations, `= /api/v1/events` and `/api/v1/events/`.
  - Requests that carry `Authorization` bypass it and are never stored (`proxy_cache_bypass` and `proxy_no_cache` on `$http_authorization`).
  - There is no `proxy_cache_valid`: NGINX takes the TTL from the upstream `Cache-Control`, where `s-maxage` takes precedence over `max-age`. Responses marked `no-store`, `no-cache` or `private` are never stored.
  - `proxy_cache_lock` (3 s) collapses concurrent misses, and `proxy_cache_revalidate` sends `If-None-Match` upstream on expiry.
  - `proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504` serves the stored copy when Events fails, times out or answers one of those 5xx codes, and while another request is refreshing the entry. `inactive=10m` bounds how long a stale copy can be served.
  - `X-Cache-Status` reports `MISS`, `HIT`, `REVALIDATED`, `EXPIRED`, `STALE`, `UPDATING` or `BYPASS` (every request that carries `Authorization`). There is no `proxy_cache_background_update`, so the status is deterministic.
  - The regex locations for orders, zones and inventory take precedence and carry no cache directives. `POST` and `PATCH` are not cacheable methods.
  - `/api/v1/me/recommendations` and `/api/v1/me/preferences` are exact-match locations to Recommendations (port 8004) with no cache directives.
- **Service and distributed layer:** Recommendations uses Redis cache-aside through a `CachePort` with two adapters, `redis_cache` and `null_cache`.

### Redis keys

| Key | Content | TTL |
|---|---|---|
| `rec:v1:catalog` | Catalog copy and its sha256 | 60 s |
| `rec:v1:popularity:90d` | `{event_id: tickets}` and its sha256 | 300 s |
| `rec:v1:event:{id}` | Public detail of a purchased event | 600 s |
| `rec:v1:qemb:{model}:{sha256}` | Preference query vector | 24 h |
| `rec:v1:list:{customer_id}` | `{fingerprint, body}` | 120 s |

The fingerprint is the sha256 of the customer's purchase signals, their preferences' `updated_at`, the catalog sha, the popularity sha, `limit`, the embedding model id and the algorithm version.
- Every request fetches purchases fresh from Ticketing and reads the other inputs from Redis.
- A cached list is served only when the fingerprint matches and no item has started. A purchase, a new catalog copy or a preference change therefore never serves an old list.
- Degraded responses are not cached, so a recovered model is used on the next request.
- The recommendation `ETag` hashes `items`, `strategy` and `signals`, not `generated_at`, so equal results revalidate to 304.

### Three invalidation styles

The styles are deliberate; each fits who owns the data.

1. **TTL**, where the owner of the data cannot notify Recommendations. Events and Ticketing do not know Redis, so the catalog, popularity and purchased-event details expire by time. The Gateway also relies on short TTLs because open-source NGINX has no purge.
2. **Explicit deletion**, where Recommendations owns the write. Saving preferences does `DEL rec:v1:list:{customer_id}`. If Redis is down the delete is skipped, but `updated_at` is part of the fingerprint, so the old list still misses.
3. **Content addressing**, where the key can be the data itself. Preference query vectors are keyed by `sha256(text)` and model; event embeddings by `(event_id, model, content_sha256)`. A changed text or a new model creates a new key, so a stale vector is never read and nothing needs invalidating.

### Redis

The image is `redis:7-alpine`, started with `--save "" --appendonly no --maxmemory 64mb --maxmemory-policy allkeys-lru`. A cache needs no persistence and no high availability.

Redis is optional at runtime. Any Redis error, or a 200 ms timeout, switches that request to `null_cache`, logs it once and sets `X-Recommendations-Cache: BYPASS`. The response is still correct, only slower.

### What is never cached

- Inventory, stock, purchases, orders, tickets and the sale gate. A purchase still reads stock from the database under locks and idempotency keys. A stale "published" event shown from cache cannot be sold, because purchase admission reads the gate of ADR-0013, not a cache.
- Authentication and Identity introspection, so a revoked session or a changed role takes effect at once ([ADR-0010](ADR-0010-remote-authorization-recheck.md), [ADR-0011](ADR-0011-identity-revocation-ordering.md)).
- Preferences, which are read from the database and sent `no-store`.
- Any response to a request with `Authorization` at the Gateway.
- Missing or draft event detail (404).
- Degraded recommendation lists.

### Worst-case staleness

- Public catalog: 40 s (10 s in the browser plus 30 s at the Gateway).
- Public event detail: 45 s (15 s plus 30 s).
- While Events is down the Gateway may serve a stored copy for up to `inactive=10m`, marked `STALE`.
- A customer's list never outlives a purchase, a preference change, a catalog or popularity refresh, or the start of one of its items.

## Alternatives considered

- **In-process memory in Recommendations:** no infrastructure, but each replica would hold its own copy and an explicit delete would not reach the others.
- **PostgreSQL `UNLOGGED` table:** it loads the database the cache is meant to relieve, and the TTL would have to be written by hand.
- **Memcached:** key/value only, with nothing to reuse in Stage III.
- **Valkey:** a BSD fork with the same protocol. It can replace Redis without a code change, so it is not a separate decision.
- **Varnish at the Gateway:** it has explicit purge, but it would be one more component in front of NGINX for two public routes.
- **Caching Identity introspection:** rejected for now. ADR-0005 allows it only after revocation and security are proven.
- **Purging the Gateway cache on write:** open-source NGINX has no purge. The Gateway relies on short TTLs.

## Consequences

- Public catalog reads drop to a conditional request or a Gateway hit, and Events sees fewer identical requests.
- A published-then-unpublished event can still be listed for up to 45 s. Selling it is impossible: the smoke test checks that a purchase of a cached, unpublished event fails.
- The Gateway now has cache state, so CI runs `nginx -t` and the static route-ownership check learns the new routes. The smoke asserts that no `/api/v1/me/*` response ever shows `HIT`.
- Recommendations makes one Ticketing call per request, cache hits included, so a purchase made moments earlier is excluded.
- Redis adds one container to the H5 stack, with no data to back up.

## Rollback

Each layer has its own switch:
- remove the `proxy_cache` directives from the Gateway configuration;
- stop Redis, or let it fail: Recommendations falls back to `null_cache`;
- the Events headers are additive, and clients that ignore them see the same bodies.

Legacy is untouched.

## Verification

Each row of the policy table maps to a scenario in the `caching-policy` spec (main spec `openspec/specs/caching-policy/spec.md`; delta in the archived change, `openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/specs/caching-policy/spec.md`). Results are recorded in `docs/evidencias/2026-12-12-stage-ii-recommendations-cache/`.
