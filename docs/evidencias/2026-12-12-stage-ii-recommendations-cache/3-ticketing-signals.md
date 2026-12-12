# Tasks 3.1 and 3.2 - Ticketing purchase signals (port, adapter, private routes)

Date: 2026-12-12. Branch: `feat/stage-ii-recommendations-cache`. Design: D3. Spec: `ticketing-inventory-queries`. Results below are the real outputs of each command (host virtualenv, Python 3.12, `pip install -e ".[dev]"` in `services/ticketing`).

## What was added

- `application.py`: `PurchaseSignalsPort` (Protocol) with `customer_purchases(customer_id, limit)` and `popularity(since, limit)`, plus the frozen dataclasses `CustomerPurchase` and `EventPopularity`. No framework import; `tests/test_architecture.py` guards it.
- `purchase_signals_persistence.py`: `SqlAlchemyPurchaseSignals`. Counts `tickets` with `status = 'valid'` joined through `order_items` to `orders`. Purchases are grouped by `orders.event_id`, newest `max(created_at)` first; popularity is the count per event inside `orders.created_at >= since`, most sold first. Ties are broken by event id. No ticket, seat or order id leaves the adapter.
- `recommendation_signals_http.py`: `GET /api/v1/internal/recommendation-signals/customers/{customer_id}/purchases?limit=50` (1..200) and `GET /api/v1/internal/recommendation-signals/popularity?days=90&limit=500` (days 1..365, limit 1..1000). Header `X-Internal-Service-Token`.
  - Flag off (default `RECOMMENDATION_SIGNALS_ENABLED=false`): 404.
  - Configured `RECOMMENDATIONS_INTERNAL_TOKEN` shorter than 32 characters: 503 (fail closed, same as the Events provisioning route).
  - Missing or wrong token: 401, checked with `hmac.compare_digest`.
  - The credential check is a route dependency declared before the database dependency, so 404, 503 and 401 answer before any session is opened.
  - `Cache-Control: no-store` on every response, including 404, 401, 503 and 422 (a small `APIRoute` subclass keeps the header on request-validation errors).
- `settings.py` / `main.py`: the two settings and the router registration. Existing routes are untouched.

## Setup

Disposable database, removed by name afterwards (the password is a throwaway value and is not recorded here):

```
$ df -h /home | tail -1
/dev/sda5       822G  756G   25G  97% /home
$ docker run -d --name u5-ticketing-pg-<pid> -e POSTGRES_USER=ticketing -e POSTGRES_PASSWORD=<throwaway> \
    -e POSTGRES_DB=ticketing_test -p 127.0.0.1::5432 postgres:16-alpine
$ docker port u5-ticketing-pg-<pid> 5432      # 127.0.0.1:32769 (random free host port)
```

`TEST_POSTGRES_URL` and `DATABASE_URL` pointed to that container (the PostgreSQL tests run `alembic upgrade head` themselves).

Baseline before any change (no PostgreSQL configured): `110 passed, 18 skipped, 1 warning`.

## RED (tests written before the code)

```
$ pytest -q -rs tests/test_purchase_signals_postgres.py tests/test_purchase_signals_valid_only.py tests/test_recommendation_signals_http.py
E   ImportError: cannot import name 'recommendation_signals_http' from 'ticketing_service'
... (the same collection failure for the port/adapter tests: no CustomerPurchase, no purchase_signals_persistence)
!!!!!!!!!!!!!!!!!!! Interrupted: 3 errors during collection !!!!!!!!!!!!!!!!!!!
1 warning, 3 errors in 0.61s
```

## GREEN

```
$ pytest -q -rs tests/test_purchase_signals_postgres.py tests/test_purchase_signals_valid_only.py   # port + adapter
....                                                                     [100%]            (3 PostgreSQL tests + 1 SQLite test; the end-to-end route test was added afterwards, 4 PostgreSQL tests in total)
$ pytest -q tests/test_recommendation_signals_http.py
31 passed, 1 warning in 0.78s
$ ruff check .
All checks passed!
$ mypy ticketing_service
Success: no issues found in 23 source files
$ TEST_POSTGRES_URL=... DATABASE_URL=... pytest -q -rs          # full suite, PostgreSQL available
164 passed, 1 warning in 3.75s
$ pytest -q -rs                                                 # full suite, no PostgreSQL configured
142 passed, 22 skipped, 1 warning in 1.92s
```

The 22 skips in the second run are all `Disposable PostgreSQL not configured` (the existing PostgreSQL test modules plus the 4 new ones in `test_purchase_signals_postgres.py`); with the disposable container nothing is skipped. The warning is the known `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`.

The PostgreSQL module was run twice in a row on the same database and stayed green (it purges its own year-2500 rows before and after).

## Spec scenarios and where they are proved

| Scenario | Test |
|---|---|
| Customer's purchased events | `test_customer_purchases_count_tickets_newest_first` (PostgreSQL, two customers, three events, newest first, counts and last time), `test_customer_purchases_returns_spec_shape_without_ids` (keys are exactly `event_id`, `tickets`, `last_purchased_at`), `test_routes_serve_real_postgres_rows_end_to_end` |
| Tickets sold per event | `test_popularity_counts_only_orders_inside_the_window_most_sold_first` (orders outside the window do not count, most sold first, ties by event id, limit), `test_popularity_returns_spec_shape_with_default_window` |
| Signals disabled | `test_disabled_answers_404_even_with_correct_token_and_reads_nothing` (both routes; the database dependency is never opened) |
| Wrong or missing credential | `test_missing_or_wrong_token_answers_401_and_reads_nothing`, `test_configured_token_shorter_than_32_chars_fails_closed`, `test_token_is_compared_with_compare_digest` |
| Responses are not cached | every HTTP test asserts `cache-control: no-store`, including 404, 401, 503 and 422 |
| Only status `valid` counts | `test_only_valid_tickets_are_counted` (SQLite copy of the schema without the single-status CHECK, so a `refunded` ticket can exist) |

## Mutation checks (the tests detect the defects they claim to cover)

Each mutation was applied, the tests were run, and the file was restored (verified with `cmp`).

| Mutation | Result |
|---|---|
| Adapter: drop the `status == 'valid'` filter | `test_only_valid_tickets_are_counted` fails (3 instead of 2) |
| Adapter: drop the window filter | `test_popularity_counts_only_orders_inside_the_window_most_sold_first` fails |
| Adapter: drop the newest-first ordering | 2 PostgreSQL tests fail |
| Route: remove the no-store route class | 8 failed (every 422 case) |
| Route: compare the token with `!=` instead of `compare_digest` | 1 failed (`test_token_is_compared_with_compare_digest`) |
| Route: resolve the database dependency before the credential check | 15 failed |
| Route: ignore the enabled flag | 2 failed |

## Notes

- Route-level checks run before the database dependency, but FastAPI resolves dependencies before validating query parameters. A 422 on a malformed query therefore can open a lazy `Session` (no connection, no query). A caller without a valid credential still gets 401, never 422, because the credential check runs first.
- `RECOMMENDATION_SIGNALS_ENABLED` and `RECOMMENDATIONS_INTERNAL_TOKEN` are not added to any compose file or `.env.example` in this task; that wiring belongs to the deployment tasks of the change.
- A 405 for an unsupported method is answered by the router, not the handler, so it does not carry `no-store` (same as every other Ticketing route).
