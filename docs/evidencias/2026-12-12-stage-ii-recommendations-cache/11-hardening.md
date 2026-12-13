# 11. Hardening: warm-up, `/ready`, request deadline, route table

Three review points on the Recommendations service and the Gateway route table. Dated 2026-12-13, branch `feat/stage-ii-recommendations-cache`. All real results below; where something was not run it says so.

## Point 4: embedding warm-up at start

**Problem.** The spike (`spike-embeddings.md`) measured 26 s for the first embedding on a cold GPU Ollama (CPU cold: 1.7 s). The adapter's per-request timeout is 3 s, so the first user request after a start would degrade to `semantic: unavailable`.

**Change.** `recommendations_service/warmup.py`, started from the app lifespan (`main.py`):

- One query embedding (`"ping"`) sent from a **daemon thread**, with its own long timeout, `EMBEDDING_WARMUP_TIMEOUT_SECONDS` (default 60). A daemon thread cannot hold the process at shutdown and cannot block startup or `/health`.
- It uses its own provider instance built from the same settings with the warm-up timeout, so the per-request timeout (`EMBEDDING_TIMEOUT_SECONDS`, 3 s) and the degraded behaviour are untouched.
- A failure is logged as the reason (`timeout`, `http_status`, ...) or the exception type; never the text, key, URL or an error message. It never raises.
- Skipped when `EMBEDDING_PROVIDER=disabled` or when the warm-up timeout is zero or less.
- Limit: Ollama unloads an idle model after its keep-alive (5 minutes by default), so this helps the first request after a start, not one after a long idle. `OLLAMA_KEEP_ALIVE` was not changed (out of scope; the overlay is QA's stack right now).

**Tests** (`tests/test_warmup.py`, 13): success sends exactly one query with the short text; a failed result is logged with its reason and returns False; a provider that raises never raises out and its message (a key, an internal URL) is not in the log; a disabled provider is not called; the thread is a daemon; skipped for `disabled` and for a zero timeout; the warm-up provider has 60 s (90 s when configured) while the request timeout stays 3 s; a **slow warm-up does not block startup** (the lifespan is entered and `/health` answers while the provider call is still blocked); one warm-up per start; a failing warm-up leaves the app healthy.

**Manual check against a stub, not a real Ollama.** A stub OpenAI-compatible server that sleeps 4 s (longer than the 3 s request timeout) and `uvicorn` with `EMBEDDING_PROVIDER=openai-compatible`: `/health` answered 1.2 ms after startup while the stub was still holding the warm-up request; the stub received exactly one `POST /v1/embeddings` with one input; the service logged `embedding warm-up done: the model is ready`. **Not run: the warm-up against a real cold Ollama (GPU or CPU).** The QA reviewer owns the `h5-gateway-uat` stack and the GPU container at this time, so nothing was brought up.

## Point 5a: `/health` and the new `/ready`

**Decision: `/health` is unchanged (liveness, `{"status": "ok"}`, no dependency); a separate `/ready` is the readiness check.**

Why not put the database probe in `/health`:

- Compose (`docker-compose.h5-gateway-preview.yml`, healthcheck of `h5-recommendations`) and the CI job `recommendations` ("Verify standalone Recommendations health") call `/health`, and the Gateway depends on `h5-recommendations: service_healthy`. A `/health` that fails on a database blip would flip that dependency and could stop the Gateway from starting; `restart` is `"no"`, so nothing would recover it.
- `tests/test_health.py` (existing) asserts `/health` is `200 {"status": "ok"}` with the default settings, whose database host does not exist outside Compose.
- design D11 and the `composition.py` docstring say `/health` stays dependency free.

`/ready` (new):

- `200 {"status": "ok", "database": "ok", "cache": "ok|disabled|unavailable"}` when PostgreSQL answers `SELECT 1`; `503 {"status": "unavailable", "database": "unavailable", "cache": ...}` when it does not. `Cache-Control: no-store`. No URL, host or driver message in the body.
- PostgreSQL probe: `SELECT 1` with `statement_timeout` 1 s (`set_config(..., true)`, PostgreSQL only); connecting is bounded by a new engine `connect_timeout` (`DATABASE_CONNECT_TIMEOUT_SECONDS`, default 2).
- Redis is informational: `RedisCache.ping()` (200 ms socket timeout, never raises). Redis down gives `"cache": "unavailable"` and `/ready` stays 200 (design D9: the cache is optional). The null cache gives `"disabled"`.
- The Compose healthcheck was **not** changed to `/ready`; that is a deliberate follow-up if the team wants readiness gating.

Tests (`tests/test_ready.py`, 11, of which 2 need PostgreSQL): 200 with an answering database; 503 for a closed port, without leaking the host; 503 with no engine; Redis ok / down never fails readiness and no secret in the body; `/health` unchanged and 200 even with the database down; correlation id on `/ready`; `database_reachable` false for a closed port and false within 3 s for a server that accepts the TCP connection and never answers; the engine gets `connect_timeout`; two PostgreSQL tests (the probe, and `/ready` through the real composition).

Manual check with `uvicorn` against throwaway PostgreSQL and Redis containers: `/health` 200; `/ready` 200 `{"status":"ok","database":"ok","cache":"ok"}` with `Cache-Control: no-store`; after stopping PostgreSQL `/ready` 503 (`database` unavailable, 3 ms, connection refused) while `/health` stayed 200; after stopping Redis too, `/ready` reported `"cache":"unavailable"`.

## Point 5b: overall request deadline

**Problem.** The Gateway's `proxy_read_timeout` is 5 s (read from `gateway/three-service-preview.conf`; `proxy_connect_timeout` 2 s). One `GET /api/v1/me/recommendations` calls Identity, Ticketing (purchases, popularity), Events (catalog pages, details) and the embedding provider, each with its own timeout (2 s, 3 s for embeddings), so the sum could pass 5 s and the Gateway would answer 504.

**Change.** `recommendations_service/deadline.py`, a `ContextVar` deadline:

- The route `GET /api/v1/me/recommendations` wraps the use case in `request_deadline(REQUEST_DEADLINE_SECONDS)` (default **4.0** s; zero or less turns it off).
- Every outbound call asks `deadline.cap(timeout)`: the configured timeout, or what is left of the deadline if less; when nothing is left the call is **not sent** and counts as a timeout. Implemented in the one shared GET helper (`adapters/_remote.py`: Identity, Events, Ticketing) and in the embedding adapter (per batch). Outside a request (warm-up, reindex CLI) no deadline is set and nothing changes.
- **No change to the use case**: a timed-out call is an unavailable result, which already degrades the answer exactly as the spec says. Spec scenarios are not touched: Ticketing signals unavailable gives 200 with history (and popularity, if not cached) unavailable and `degraded: true`; the catalog unavailable with no cached copy gives 503; Identity unavailable gives 503; embedding unavailable gives a degraded 200.

**Tests** (`tests/test_request_deadline.py`, 15 when written; 22 after the review fixes below). The clamp seen through the timeout httpx is given (`request.extensions["timeout"]`): no deadline keeps 2.0 s; a 0.5 s deadline gives at most 0.5 s; after the deadline the call is not sent (Identity, embedding); the deadline ends with its block; zero means none. Then the **real adapters against a local stub HTTP server whose endpoints can hang** (deadline 0.6 s, adapter timeouts 2 s): fast path unchanged (200, not degraded, under 2 s); Ticketing hanging with the catalog and popularity cached gives 200 degraded (`history: unavailable`) at about the deadline, not at 2 s; Ticketing and Events slow in sequence (their timeouts add up) end near the deadline, 200 or 503; Events hanging with no cached copy gives the spec's 503 `no-store` within the deadline; the setting defaults to 4.0 s, below 5 s.

Mutation check: replacing the route's deadline with `request_deadline(0)` makes 3 of the 15 fail (the three that wait for a hung dependency): `3 failed, 12 passed`; restored afterwards.

**Known limits (not closed here).**

- Calls are capped, not cancelled: a PostgreSQL statement that never returns (preferences read, embedding store) is bounded only by the engine's connect timeout, not by the deadline; httpx's read timeout is per read, so a peer sending one byte per second can outlast it.
- Calls are sequential and the first slow optional one (Ticketing purchases) could use the whole remaining budget, leaving nothing for the catalog (the 503 instead of the spec's degraded 200, found by the U28 review, I1). **Closed in the review fixes (see "Review fixes" below):** the purchases call now keeps a 1 s reserve for the catalog. What stays: the PostgreSQL preferences read, which also runs before the catalog, is not capped by the deadline.
- `/api/v1/me/preferences` is not wrapped (Identity plus one PostgreSQL call, no sum of dependency timeouts that could pass 5 s).
- Not verified live: the deadline was not exercised through the Gateway, because the QA reviewer owns that stack.

## Review fixes (2026-12-13, after the AI-agent reviews and the U28 task review)

Changes to the deadline, found by the U28 task review (`I1`, `I2`, `M1`, `M2`); the other review fixes are in [13-review-fixes.md](13-review-fixes.md).

- **I1, a deadline reserve.** `deadline.cap(timeout, reserve=0.0)` and the shared `_remote.get(..., reserve=0.0)` take a `reserve`: the call may use at most what is left minus the reserve, and is not made when that is not positive. Only `HttpPurchaseSignals.customer_purchases` passes it (`CATALOG_RESERVE_SECONDS = 1.0`, also a constructor argument for tests), because the purchases are optional but run BEFORE the required catalog. Popularity, the event details and the embedding call come after the catalog and have no reserve. `recommend.py` is not changed. Effect with the production numbers (deadline 4 s, timeouts 2 s): with Identity at 1.9 s and a hung Ticketing, Ticketing is capped at 1.1 s and the catalog keeps 1.0 s, so the answer is the spec's 200 degraded; without the reserve it was a 503 (0.1 s left for the catalog). A configured deadline below the reserve (under 1 s) makes the service skip the purchases call altogether; the default (4 s) is far above it.
- **I2, production-shaped tests.** New tests run the real adapters, the real use case and `deadline` on a simulated clock (a `MockTransport` that advances the clock by each call's latency or by its timeout when it hangs) with the production numbers: a lone hung Ticketing is cut by its OWN 2 s timeout (the deadline does not end a single call at 4 s / 2 s; it matters when calls add up), and slow Identity plus hung Ticketing with no cache gives 200 degraded with Ticketing capped at 1.1 s. They run in milliseconds and cannot depend on the machine. The stub-server tests' docstrings no longer suggest that a single hung call is what the deadline fixes.
- **M1, no wall-clock flake.** The stub-server tests keep each adapter timeout at 10 s, far above the deadline, make the hung endpoint wait on an event instead of sleeping, and assert only generous upper bounds (5 s, where a missing cap would take 10 s or more); the lower bounds (`0.5 < elapsed`) are gone. A new stub-server test reproduces I1 with scaled numbers (deadline 2 s, Identity 1 s, reserve 0.8 s).
- **M2, tidy.** `json` is imported at the top of the test module and the wrapped `.get(` calls are on one line.
- **Mutation:** passing `reserve=0.0` from `customer_purchases` makes the two I1 tests fail (`2 failed, 20 passed` in the deadline file); restored afterwards.
- Counts: the deadline file went from 15 to 22 tests (4 for `cap(..., reserve)`, 1 stub-server I1, 2 on the simulated clock); whole service with throwaway PostgreSQL and Redis: see [13-review-fixes.md](13-review-fixes.md).

## Point 13: route table

`docs/H5-THREE-SERVICE-GATEWAY-PREVIEW.md` now lists, from `gateway/three-service-preview.conf`: `/api/v1/me/recommendations` (GET) and `/api/v1/me/preferences` (GET/PUT) to Recommendations (exact locations, never cached, `Authorization` forwarded, customer role); also the routes that were proxied but missing from the table (`/api/v1/orders`, `/api/v1/events/{id}/zones`, `/api/v1/me/tickets`), and a corrected "Other `/api/*`" row (my tickets is no longer a 503). The conf has no `/api/v1/recommendations/...` route, so none was added; a note says so, and that `/health` and `/ready` of the service are on its port 8004, not published through the Gateway.

## Commands and results

Python 3.12 virtualenv, from `services/recommendations/`. Throwaway containers `u28-pg` (`pgvector/pgvector:pg16`, 127.0.0.1:55432) and `u28-redis` (`redis:7-alpine`, 127.0.0.1:56379), removed by name at the end.

```text
RED (the three new test files, before the code):
  ModuleNotFoundError: No module named 'recommendations_service.warmup'
  ImportError: cannot import name 'deadline' from 'recommendations_service'
  ImportError: cannot import name 'database_reachable' from '...adapters.pg_store'
  -> Interrupted: 3 errors during collection
GREEN, new files only (PG and Redis set): pytest -q tests/test_ready.py tests/test_warmup.py tests/test_request_deadline.py  -> 39 passed
ruff check .                                              -> All checks passed!
mypy recommendations_service tests demo h5_recommendations_smoke.py evaluate.py  -> Success: no issues found in 68 source files
pytest -q -rs, TEST_POSTGRES_URL and TEST_REDIS_URL set   -> 767 passed, 1 warning   (nothing skipped)
pytest -q -rs, without them                               -> 733 passed, 34 skipped, 1 warning
baseline before this unit, same machine, without them     -> 696 passed, 32 skipped
```

The 39 new tests are 37 that need no external service plus 2 that need PostgreSQL (hence 733 + 2 more skips = 34). The "Verify standalone Recommendations health" CI step was reproduced locally (`uvicorn` with `DATABASE_URL` set, `GET /health` gives `{"status":"ok"}`).

## Settings added (all optional, defaults shown)

| Env var | Default | Meaning |
| --- | --- | --- |
| `REQUEST_DEADLINE_SECONDS` | `4.0` | Overall deadline of `GET /api/v1/me/recommendations`; stays below the Gateway's 5 s; `0` turns it off |
| `EMBEDDING_WARMUP_TIMEOUT_SECONDS` | `60.0` | Timeout of the one background embedding request at start; `0` turns the warm-up off |
| `DATABASE_CONNECT_TIMEOUT_SECONDS` | `2` | libpq connect timeout (whole seconds) of the service engine; bounds `/ready` |
| `EMBEDDING_REINDEX_TIMEOUT_SECONDS` | `60.0` | Timeout of each embedding request of `python -m recommendations_service.reindex` only (review fix F-QA-04); the per-request `EMBEDDING_TIMEOUT_SECONDS` (3 s) is unchanged |

## Not verified

- Warm-up against a real cold Ollama (stub only; see above).
- The deadline and `/ready` through the Gateway and the Compose stack.
- No Compose, CI or Gateway file was changed, so none of those was re-run.
