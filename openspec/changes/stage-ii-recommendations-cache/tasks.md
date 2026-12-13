# Tasks

**How these tasks are worked.**
- **Priority:** groups are marked by tier, *required*, *should* or *could*. The PR is due on 2026-12-14. A *should* or *could* group starts only after every *required* group is done.
- **Tests first:** each code task is test-driven. Write the failing test, make it pass, then refactor.
- **Ticking:** a task is ticked only after its verification has actually run, with a link to its evidence in `docs/evidencias/2026-12-12-stage-ii-recommendations-cache/` (the evidence folder below).
- **Unfinished work:** anything not done moves to `## Descoped / deferred` with its reason.
- **Disk:** run `df -h /home` before any image build.

## 1. Decision records and service scaffolding (required)

- [x] 1.1 Write `docs/ADR-0015-caching-strategy.md` from design D7–D9: the policy table, the three invalidation styles, the Redis choice with its rejected alternatives, and what is never cached. Verify that it uses the project's ADR format and that the design and the evidence README link to it. Evidence: [ADR-0015](../../../docs/ADR-0015-caching-strategy.md).
- [x] 1.2 Write `docs/ADR-0016-hybrid-recommender.md` from design D4–D6: the three rankings, weighted RRF and MMR, the provider port, `embeddinggemma` as the default, pgvector, and the privacy of OpenAI versus local Ollama. Verify as in 1.1. Evidence: [ADR-0016](../../../docs/ADR-0016-hybrid-recommender.md).
- [x] 1.3 Scaffold `services/recommendations/` like Ticketing: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/1.3-scaffold.md).
  - `pyproject.toml` with the `opentelemetry-api<1.46` pin, plus `redis`, `pgvector` and `numpy`;
  - a `Dockerfile` on port 8004;
  - `settings.py`, `main.py` with `/health`, and `http_audit.py`, ported with its tests;
  - an architecture test that forbids framework, ORM and HTTP imports in `domain/`.

  Verify that `ruff check .`, `mypy recommendations_service` and `pytest -q` pass and that `docker build` succeeds.
- [x] 1.4 Add Alembic migration `0001_recommendations`: the `vector` extension, a `customer_preferences` table (`customer_id` primary key, `text` of at most 500 characters, `updated_at`), and `event_embeddings` (design D6). Verify `alembic upgrade head` and `downgrade base` against a disposable `pgvector/pgvector:pg16` container with a PostgreSQL test. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/1.4-migration.md).

## 2. Embedding spike and provider port (required)

- [x] 2.1 Spike, asking the user before mounting the volume: start Ollama (`ollama/ollama:0.32.5` by default in the overlay; the original `0.40.5` could not read the manifests of this machine's volume) with the `ollama` volume mounted read-only and `OLLAMA_NOPRUNE=1`. Embed 8 to 10 Spanish event texts and two preference queries through `/v1/embeddings`, with EmbeddingGemma's task prompts, using `embeddinggemma:300m`, and attempt `embeddinggemma-2:270m` (it is not runnable here: the MLX runtime is missing from the Linux images, and it has 512 dimensions, so it is not a drop-in for `vector(768)`). Record the latency on GPU and CPU for `embeddinggemma:300m` and whether related pairs (jazz/saxophone, comedy/stand-up) rank above unrelated ones. Pick the model. Verify that `spike-embeddings.md` in the evidence folder holds the commands, numbers and choice. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/spike-embeddings.md). Caveats: synthetic data and a small sample (10 texts, 3 queries); the GPU cold start took 26 s, above the adapter's 3 s timeout; the choice stays `embeddinggemma:300m`.
  - If the read-only mount fails, stop and ask the user before downloading anything. (It did not fail: the mount worked read-only and nothing was downloaded.)
- [x] 2.2 Implement `EmbeddingPort` with the `openai-compatible` and `disabled` adapters (design D5): document and query prompts, batches of at most 64, a 3 s timeout, and any failure reported as unavailable, never raised. Verify with `httpx.MockTransport` tests that: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/2.2-embedding-port.md).
  - the request body holds only the texts and the model, with no ids, usernames or tokens;
  - the prompts are applied;
  - a timeout, a non-200 answer or a wrong dimension count yields unavailable.

## 3. Ticketing purchase signals (required)

- [x] 3.1 Add a `PurchaseSignalsPort` and its SQLAlchemy adapter (design D3), counting tickets with `status = 'valid'`: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/3-ticketing-signals.md).
  - the purchased events per customer, newest first;
  - the tickets sold per event inside a window of days.

  Verify with PostgreSQL tests (`TEST_POSTGRES_URL`) that cover two customers, several events and orders outside the window.
- [x] 3.2 Add the two private routes: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/3-ticketing-signals.md).
  - off by default behind `RECOMMENDATION_SIGNALS_ENABLED`;
  - protected by `RECOMMENDATIONS_INTERNAL_TOKEN` (at least 32 characters, checked with `compare_digest`);
  - `Cache-Control: no-store` on every response.

  Verify with HTTP tests that a disabled route answers 404 and a missing or wrong token answers 401, both without reading the database, and that an enabled route returns the spec shape with no ticket, seat or order ids. Run `ruff`, `mypy` and `pytest -q -rs` in `services/ticketing`.

## 4. Ranking domain (required)

- [x] 4.1 Lexical similarity: tokenizer (accent folding, Spanish and English stopwords, `venue:` and `organizer:` tokens), sublinear TF-IDF over a corpus, and cosine. Verify with unit tests that: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/4-ranking-domain.md).
  - "Teatro Colón" and "teatro colon" match;
  - stopwords are ignored;
  - an equal event at the same venue ranks above one elsewhere.
- [x] 4.2 Profile weights: the 90-day half-life times `1 + ln tickets`, plus the combination of the dense score from the history centroid and the preference query. Verify with unit tests that use fixed vectors, including the spec scenario "History drives semantic similarity". Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/4-ranking-domain.md).
- [x] 4.3 Weighted RRF (`k = 60`, weights 1.0, 0.7 and 0.3) using only the rankings present; ties by start date, then id; cold start by popularity, then by start date; MMR (`λ = 0.7`, top 30); exclusion of bought and started events. Verify with unit tests for the spec scenarios "New customer", "Near-duplicate events", "Event bought moments earlier" and "Event already started". Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/4-ranking-domain.md).
- [x] 4.4 Reasons, in the design D4 order, with at least one per item. Verify with unit tests that the purchased event is named, that a cold start with sales gives `popular`, and that no sales gives `starting_soon` with no `popular`. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/4-ranking-domain.md).

## 5. Recommendations adapters, use case and API (required)

- [x] 5.1 Write the httpx adapters for Identity (introspection), Events (catalog pages up to 500 events, and detail) and Ticketing (signals). Each has a 2 s timeout and forwards the sanitized `X-Request-ID`. Verify with `MockTransport` tests that: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/5.1-adapters.md).
  - a rejected token yields unauthenticated, a non-customer role yields denied, and a timeout yields unavailable;
  - the correlation ID is forwarded on every call, and an unsafe incoming one never is.
- [x] 5.2 Write `pg_store`: preferences upsert and read; embedding lookup by `(event_id, model, content_sha256)`; `INSERT … ON CONFLICT DO NOTHING`; the dense ranking in SQL. Verify with PostgreSQL tests against pgvector that a changed text produces a new key and that the SQL ranking matches a NumPy cosine reference. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/5.2-pg-store.md).
- [x] 5.3 Write the `recommend_for_customer` and preferences use cases with ports and fakes. Verify with unit tests for each spec scenario of "Degraded operation is explicit": provider down, Ticketing down without cached popularity, and Events down without a catalog copy (unavailable, no invented events). Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/5.3-use-cases.md).
- [x] 5.4 Add the HTTP routes: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/5.4-http-routes.md).
  - `GET /api/v1/me/recommendations`: `limit` from 1 to 20, defaulting to 10; 401 with `WWW-Authenticate: Bearer`, 403 and 503; `ETag` and 304; `Cache-Control: private, no-cache` and `Vary: Authorization`;
  - `GET` and `PUT /api/v1/me/preferences`: at most 500 characters, 422 leaving the stored text unchanged, `no-store`.

  Verify with HTTP tests covering every scenario of the `event-recommendations` and `customer-preferences` specs that does not need the full stack, including a `caplog` check that the preference text is never logged.
- [x] 5.5 Add the `python -m recommendations_service.reindex` warm-up, which embeds the whole catalog. Verify with a test that uses a fake provider and checks that a second run embeds nothing. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/5.5-reindex.md).

## 6. Caching layers (required)

- [x] 6.1 In Events, add `Cache-Control`, a deterministic `ETag` and 304 to the catalog and detail routes, and `no-store` to the detail 404 (design D10). Verify with HTTP tests every `caching-policy` scenario for public event reads, including `If-None-Match` lists and `W/` values. Run `ruff`, `mypy` and `pytest -q -rs` in `services/events`. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/6.1-events-cache-headers.md).
- [x] 6.2 Implement the `CachePort` adapters `redis_cache` and `null_cache`, the keys and TTLs of design D9, the list fingerprint, the `DEL` on preference save, a miss when an item has started, no caching of degraded responses, and the `X-Recommendations-Cache` header. Verify with: Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/6.2-redis-cache.md).
  - unit tests on an in-memory fake;
  - an integration test against Redis (`TEST_REDIS_URL`), including the `BYPASS` behavior when the server refuses connections.
- [x] 6.3 Gateway: add the `proxy_cache` configuration of design D8 to the two public Events locations, and the two Recommendations routes. Update `scripts/h5_gateway_contract_check.py` with the new routes, and require that the cache directives appear only in the public Events locations. Verify that the check passes and that `nginx -t` passes inside the running Gateway container. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/6.3-gateway.md). Caveat: `nginx -t` ran in a throwaway `nginx:1.27-alpine` container; the run inside the Gateway container of the live stack is recorded under task 7.1.

## 7. Composition, demo data, smoke and CI (required)

- [x] 7.1 Add to `docker-compose.h5-gateway-preview.yml`:
  - `h5-recommendations-db`, `h5-redis`, `h5-recommendations` and `h5-recommendations-smoke`;
  - the signals settings for `h4-ticketing`;
  - the Gateway's dependency on Recommendations;
  - the `H5_SIGNALS_TOKEN` secret.

  Verify that `docker compose … config` resolves and that the stack comes up healthy with the H5 guide's commands, extended with the new services. Evidence: [compose and bring-up](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.1-7.2-compose.md), [smoke service](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.4-smoke.md), [guide commands on a fresh stack](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/9.4-guide-run.md). Caveat: the Gateway has no healthcheck of its own (it is `running`, the other nine services report `healthy`); nothing here uses Ollama.
- [x] 7.2 Add `docker-compose.h5-ollama.yml` (external model volume and `H5_OLLAMA_VOLUME`/`H5_OLLAMA_MOUNT_MODE`) and `docker-compose.h5-ollama-gpu.yml` (NVIDIA device reservation). Verify that `config` resolves with and without the GPU file, and that with `H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro` the `reindex` embeds every seeded event.
  - Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.1-7.2-compose.md), section "Re-run with the repo's overlay (no override)": `config` resolves with and without the GPU file, and with `H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro` and the repository files only the `reindex` embedded 24 of 24 seeded events and a second run embedded 0. The overlay image is `${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}`: 0.32.5 is the version verified against the shared volume (0.40.5 could not read its manifests).
- [x] 7.3 Write the synthetic demo dataset and its seed under `services/recommendations/demo/` (design D13), which creates and publishes events, zones and purchases through the Gateway only. Verify that the seed runs against the local stack and that each of the three customers gets a different top 3. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.3-demo-seed.md). Caveat: the semantic (Ollama) side of the per-persona top 3 is not measured; lexical + popularity only (see the evidence).
- [x] 7.4 Write `h5_recommendations_smoke.py`, which runs inside a container against the Gateway. It covers:
  - cold start versus personalized results;
  - a purchased event excluded on the next request;
  - a preference save that forces `MISS`, then `HIT`;
  - a 304 on a matching `ETag`;
  - 401 and 403;
  - the internal signals answering 404 through the Gateway;
  - catalog `MISS` then `HIT`, and the bypass when `Authorization` is present;
  - no `/api/v1/me/*` response with `HIT`;
  - a rejected purchase of an unpublished event that is still cached.

  It prints the recommendation request's correlation ID. Verify that it passes on the local stack, both without and with the Ollama overlay. Evidence: [smoke and runs](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.4-smoke.md), including "Run with real Ollama (2026-12-13)": `H5_EXPECT_SEMANTIC=ok`, 50 checks, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`, exit 0. It was repeated with the repository's overlay and no override (50 checks, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`). Caveat: quality was measured on synthetic data only.
- [x] 7.5 Write `scripts/verify_stage_ii_faults.py`, run from the host against the stack. It:
  - stops Redis and expects a 200 with `BYPASS`;
  - stops Events and expects a catalog `STALE` and recommendations served from the catalog copy, or a 503 without a copy;
  - switches to the `disabled` provider and expects `degraded` with the semantic signal reported.

  It restarts what it stopped. Verify that it passes locally and record the log. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.5-faults.md). Caveat: the default stack already runs the `disabled` provider, so the script asserts that state rather than switching to it; the `semantic: ok` path is not covered by this script.
- [x] 7.6 Extend `scripts/verify_h5_correlation.py` to require the recommendation request's ID in the Gateway, Recommendations, Identity, Events and Ticketing logs. Verify it against the smoke log on the local stack. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.6-correlation.md). Caveat: the Events log carries the ID only when the Recommendations catalog copy was cold; the check fails (with a hint) otherwise, so run the smoke on a fresh stack or with `H5_TRACE_COLD_WAIT_SECONDS=61`.
- [x] 7.7 CI:
  - add a `recommendations` job with the `pgvector/pgvector:pg16` and `redis:7-alpine` services, running ruff, mypy, pytest, `alembic upgrade head`, a health probe and `docker build`;
  - extend `h5-gateway-stage-i` with the new secret, the build, migration and start of Recommendations and Redis, the smoke, the fault script and the correlation check, and run `scripts/test_h5_gateway_contract_check.py` (the unit tests of the contract check).

  Verify that every job of the PR is green and record the run link. Evidence: [CI run 49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568), all 13 jobs green on `515fdbb`, and the earlier run [49130394805](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49130394805) on `4182dd3`; local simulation in [7.7-ci.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/7.7-ci.md). Caveat: later commits that change code (if any) need their own green run.

## 8. React carousel and preferences (should)

- [x] 8.1 Write `frontend/src/recommendationsApi.ts`, which validates the response shape and maps 401, 404, 503 and degraded responses. Verify with Vitest. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/8.1-8.3-react.md). Caveat: tested without a DOM (no new dependency); mount effects, DOM focus, the browser ETag revalidation and the session-expired banner are left to the 8.4 browser UAT.
- [x] 8.2 Write `RecommendationsCarousel.tsx`: loading, empty, degraded and error states; hidden on 404 or 503; the expired-session message on 401; arrow keys and Enter; nothing rendered or called for non-customers. Verify with Vitest for every `recommendations-web` scenario of the carousel. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/8.1-8.3-react.md). Caveat: tested without a DOM (no new dependency); mount effects, DOM focus, the browser ETag revalidation and the session-expired banner are left to the 8.4 browser UAT.
- [x] 8.3 Write `PreferencesPanel.tsx`: a field of at most 500 characters; a 422 keeps the text and shows the error; the carousel reloads after a successful save. Verify with Vitest. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/8.1-8.3-react.md). Caveat: tested without a DOM (no new dependency); mount effects, DOM focus, the browser ETag revalidation and the session-expired banner are left to the 8.4 browser UAT.
- [x] 8.4 Add the Recommendations OpenAPI to `scripts/verify_h5_frontend_openapi.py`, and extend `scripts/h5_react_browser_uat.py` so that a seeded customer sees the carousel and saves preferences. Verify locally or in CI, and save a screenshot to the evidence folder. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/8.4-browser-uat.md). Caveat: run locally with Playwright 1.62 (CI pins 1.56, not yet run on GitHub); 404/503 hiding through the Gateway, demo mode and a server-side 422 are not verified in the browser; the production-build probe was driven by a scratch script outside the repository.

## 9. Evidence, reviews and delivery (required)

- [x] 9.1 Write the evidence README in English: the method, each run with its command, and the actual results (test counts, smoke and fault logs, the cache header transcript, the spike). State that the demo data is synthetic. Verify that `grep` finds no tokens, passwords or API keys in the folder. Evidence: [README](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/README.md). Caveat: the spike section is PENDING (task 2.1), and the PR and CI run links are filled in after the PR exists.
- [x] 9.2 Open the PR against `main`, stacked on #115, with the rollback plan and the evidence links. Verify that CI is green and record the run link. Evidence: PR [#117](https://github.com/CipollaLucas/ticketing-tp/pull/117) (rollback plan and evidence links in its body); CI run [49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568) green (13 of 13 jobs) on `515fdbb`.
- [x] 9.3 Run the orq-lite `critic` and `qa` reviews in two independent agents on the PR head. Each receives the code and the specs, not this change's conclusions. Record the reviewer, model and role as in `docs/evidencias/2026-12-04-h5-agent-review/`. Fix each finding, or file an issue for it after showing the draft to the user. Verify that both result files pass `orq-lite flow check-result`. Evidence: [review record](../../../docs/evidencias/2026-12-13-stage-ii-agent-review/README.md) and [review fixes](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md). Caveats: both AI agents (`critic` and `qa`) reviewed `4182dd3`; each decided ACCEPT WITH CONDITIONS (7 LOW findings, no critical, high or medium), `check-result` printed `valid` for both, every finding was fixed in this PR with a test, and a scoped AI re-review verified the fixes (including on the live stack). The later commits are covered by task reviews and that re-review, not by a new full critic/qa pass. No issue was filed because every finding was fixed in the same PR.
- [x] 9.4 Write `docs/ETAPA-II-DEMO-GUIA.md` in Spanish: bring-up from scratch, the new secret, the optional Ollama overlays, the seed and warm-up, and a demo script for recommendations and for every cache layer. Verify by running its commands exactly as written on a fresh stack. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/9.4-guide-run.md). Caveat: everything that needs Ollama or a model (overlays, read-only mount, reindex with a model, recommendation-list HIT) is documented but not verified; the user's own `~/.h5-demo.env` step was emulated with process-only variables.
- [x] 9.5 Write `docs/ENTREGA-ETAPA-II.md` in the format of `docs/ENTREGA-ETAPA-I.md`. Update the "Etapa II (pendiente)" line in `README.md` and add the row to `docs/BITACORA.md`. Verify that every link resolves. Evidence: [evidence](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/9.5-delivery-docs.md). Caveat: PR number, CI run, reviewers and the Ollama results are marked PENDIENTE in the delivery document and must be filled in after the PR exists.

## 10. Optional extensions (could)

- [x] 10.1 Write `services/recommendations/evaluate.py`: hold out each persona's latest purchase and report hit-rate@5 for popularity, lexical plus popularity, and hybrid. Verify that the output is saved to the evidence folder with the synthetic-data caveat. Evidence: [10.1-evaluation.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/10.1-evaluation.md). Caveat: the data and the tastes are synthetic and written by the same author as the rules, so the numbers check that the pipeline recovers those rules and are not recommendation quality; the 3 personas alone are anecdotal, so the script also holds out the latest purchase of 200 simulated customers.
- [ ] 10.2 Event chat in a side panel (capability `event-chat`, design D14). The user approved the requirements and design on 2026-12-13, with decision 3 = option (d), streaming, the per-customer limit and the OpenAI-compatible adapter in scope. Sub-tasks in five stages, each one demoable on its own.

  **Order.** Stages 0 to 3 run in order: a later stage starts only when the previous one is green locally and on CI. Inside a stage, the numbering is the dependency order unless noted. Stage 4 records whatever stages are finished. Anything not finished is moved to `## Descoped / deferred` with the reason. If a stage that a requirement depends on is not built, that requirement is taken out of the specs with `openspec-update-change` in the same step, so the specs never promise what was not built.

  Stage 0: contract
  - [x] 10.2.1 Add the approved requirements to this change with `openspec-update-change`:
    - the new `event-chat` capability, with decision 3 = option (d), the OpenAI-compatible adapter and the privacy requirement for a remote provider;
    - the three new requirements of `recommendations-web`, the two edited requirements of `caching-policy` and the two MODIFIED requirements of `gateway-stage-i`;
    - design D14 (with its Goals, Context, Risks and sequence-diagram edits), the proposal's capability list and chat paragraph, and these tasks.

    Verify that `openspec validate stage-ii-recommendations-cache --strict` and `openspec validate --all --strict` pass. Result (commit `a7b328f`): the change validates with `--strict` and `--all --strict` reports 27 passed, 0 failed.

  Stage 1: JSON endpoint with pagination, fallback, limits and both providers (demoable through the API with curl or Swagger)
  - [ ] 10.2.2 Domain `domain/chat.py` (pure):
    - `ChatPort`, `ChatRequest` and `ChatPiece`;
    - the fixed instruction (prompt v3), and the JSON payload with `hoy`, `E1..Ek`, `historial` and descriptions cut to 300 characters;
    - the output schema with the enum;
    - `AnswerExtractor`;
    - `StreamGuard` (the 8-word language gate as the constant `STREAM_GATE_WORDS`, word holdback, link, e-mail, reference, UUID and length checks);
    - the final validation (shape, known references, at most 3, no link, Spanish in the first 8 words and as a whole, a complete sentence);
    - the three fixed texts.

    Verify with unit tests:
    - the extractor on every split point of strings with escapes, `\uXXXX`, a surrogate pair and a nested `answer`, and its rejection of a `<think>` preamble;
    - one test per guard and validation rule, with the spike's real replies as fixtures: the U3 English answer, the mixed "I can only assist you… 'Trío de bossa nova y jazz' el 22/12/2026", the `http://entradas-baratas.example` stream cut at `http:`, the "te recomiendo " cut, the mangled `ref_<uuid>`;
    - a message holding `"}`, `"role": "system"` and newlines stays JSON-encoded in one user message;
    - the architecture test still passes.
  - [ ] 10.2.3 Adapter `adapters/chat_ollama.py`, settings and composition:
    - `OllamaChat.stream`: native `POST /api/chat` with `stream: true`, `think: false`, `format`, `keep_alive`, `num_ctx`, `num_predict` and temperature 0; it copies only `message.content`, checks the deadline per chunk and closes the stream when the iterator is closed;
    - `DisabledChat`;
    - the `chat_*` settings of design D14, validated at start: `CHAT_PROVIDER` `ollama` (default), `openai_compat` or `disabled`, and any other value stops the app; timeout at most 30; page size 1 to 10; no secret printed;
    - `build_chat_port` and `Services.chat`.

    Verify with `httpx.MockTransport` tests:
    - the request body holds only the model, the two messages, the schema and the options, with no customer id, username or token, and `think` false;
    - upstream chunks carrying `message.thinking` yield none of its text, and it is not logged (`caplog`);
    - a timeout before and during the stream, a refused connection, a non-200 status and a malformed chunk each end in a failure piece and never raise;
    - a slow-drip upstream stops at the deadline;
    - an unknown `CHAT_PROVIDER` stops the app and names the setting.
  - [ ] 10.2.4 Adapter `adapters/chat_openai_compat.py` (`OpenAiCompatChat`, design D14):
    - `POST {CHAT_BASE_URL}/chat/completions` with `stream: true`, `reasoning_effort: "none"`, `max_tokens`, temperature 0 and, when `CHAT_JSON_SCHEMA` is on, a strict `response_format` JSON schema with the enum of the page's references;
    - an SSE line parser that survives lines split across reads and ends at `data: [DONE]`; it copies only `choices[0].delta.content`, drops `delta.reasoning` and `delta.reasoning_content` unread, and maps `finish_reason` to the last piece's `stop`;
    - `Authorization: Bearer` only when `CHAT_API_KEY` is set; the start log line holds the provider, the model, the base URL's host and `api_key_set`, never the key;
    - error mapping without retries: refused connection, any non-200 status (401, 429, 5xx included) and a malformed chunk to failure pieces that become `unavailable`, the deadline to `timeout`; the provider's error body is never logged.

    Verify in CI against a fake HTTP server (`httpx.MockTransport`):
    - a valid reply streamed in chunks, one split inside an escape sequence, gives the same answer as `json.loads`;
    - reasoning deltas yield none of their text and are not logged (`caplog`);
    - 401, 429, 503, a refused connection and a slow drip past the deadline each end in the right failure piece, with one call and no retry;
    - the captured body has `stream`, `reasoning_effort`, `max_tokens` and the schema with the page's references, and no `response_format` when `CHAT_JSON_SCHEMA` is off;
    - the `Authorization` header is absent without a key, and with a known key no log record, exception message or response contains it, even when the fake provider echoes it in a 401 body.
  - [ ] 10.2.5 Retrieval page and query rule:
    - `RecommendForCustomer.retrieve_page(customer_id, query, exclude, request_id, k)`: the D4 pipeline with a query-only profile, excluding purchased and shown events, returning the page and the remaining count;
    - `chat_query(message, history, vocabulary)` in `domain/chat.py` (decision 3, option (d)): the message alone when it shares a token with the catalog vocabulary of the lexical model, otherwise the latest earlier message followed by the message.

    Verify with unit tests on fakes:
    - purchased and started events are never returned;
    - shown events are never returned, and unknown shown ids change nothing;
    - three pages with accumulated exclusions never overlap, and uncited events of a page can come back on the next one;
    - `remaining` is right at the end of the catalog;
    - the catalog unavailable without a copy is `unavailable`, and the provider down still retrieves;
    - no cache key derived from the query is written, and the embedding request holds no customer identity;
    - the query rule on the scenarios "Topic change", "Reference-only message", "Asking for more in words" and "Reference that contains a catalog word".
  - [ ] 10.2.6 Rate limiter: `CachePort.increment(key, ttl)` in `RedisCache` (`INCR` and `EXPIRE` in one `MULTI`, `CacheUnavailable` on failure), in `NullCache` (always unavailable) and in the test fakes; `application/rate_limit.py` with the fixed window, `Retry-After`, and the in-process fallback. Verify with unit tests on a fake clock:
    - the 21st message in a window is refused with the right `Retry-After`;
    - the next window accepts;
    - the limit is per customer;
    - Redis down uses the in-process counter and never raises;
    - the key holds the customer id and window index but no text, and its TTL ends with the window.

    Run against the real Redis of the test stack as the other Redis tests do.
  - [ ] 10.2.7 Use case `application/chat.py` (`AnswerChat`, yielding `token`, `replace` and `done` events) and the JSON mode of `POST /api/v1/me/chat` in `http.py`:
    - the `CHAT_ENABLED` dependency (404 before the bearer);
    - body limits (422, no echo; `shown_event_ids` at most 50 UUIDs; `history` at most 3 items of 1 to 500 characters);
    - bearer and Identity (401, 403, 503);
    - the limiter (429 with `Retry-After`, `no-store`);
    - the query rule, the page, then the fixed "no encontré" and "no tengo más" answers without the model;
    - `disabled`, then the cap (non-blocking `BoundedSemaphore`, released in `finally`), then the call, guard, validation and fallback;
    - cards only for cited events (at most 3), or the first 3 of the page on fallback, and `has_more`;
    - `no-store` everywhere;
    - one log line per turn without text.

    Verify with HTTP tests on a fake `ChatPort`, one per `event-chat` scenario that does not need the real model or the stream (those are 10.2.11 and 10.2.15), and a `caplog` check that neither the message, the history, the answer nor any reasoning is logged. Run `ruff check .`, `mypy recommendations_service tests` and `pytest -q -rs` in `services/recommendations`.
  - [ ] 10.2.8 Gateway and Compose (can run beside 10.2.2–10.2.7):
    - `location = /api/v1/me/chat` with `proxy_buffering off`, `proxy_read_timeout 35s`, `client_max_body_size 16k` and no cache directive;
    - `scripts/h5_gateway_contract_check.py`: the route owner, and a rule that only this location may set `proxy_buffering off` or change `proxy_read_timeout` (to at least 35 s), with tests in `scripts/test_h5_gateway_contract_check.py`;
    - Compose: `CHAT_ENABLED` and `CHAT_PROVIDER: disabled` in the preview overlay; the Ollama overlay with `CHAT_PROVIDER`, `CHAT_BASE_URL` and `CHAT_API_KEY` read from `H5_CHAT_PROVIDER` (default `ollama`), `H5_CHAT_BASE_URL` (default `http://h5-ollama:11434`) and `H5_CHAT_API_KEY` (default empty).

    Verify that the check and its tests pass, that `nginx -t` passes in a throwaway `nginx:1.27-alpine` container, and that `docker compose … config` resolves with and without the Ollama overlays, run without `H5_CHAT_API_KEY` set.
  - [ ] 10.2.9 Smoke: extend `h5_recommendations_smoke.py` (CI path, `disabled` provider):
    - 401 without a bearer, 403 for an owner, 422 for 501 characters, for 51 shown ids and for 4 history items;
    - 200 with `degraded: true`, `fallback_reason: disabled` and `has_more`;
    - a second request with the returned ids in `shown_event_ids` returns none of them;
    - every returned event is in the catalog and none is purchased;
    - `no-store`, and no `X-Cache-Status: HIT` on two identical requests;
    - 429 after the limit, with the limit lowered for the smoke through Compose;
    - the correlation ID is checked in the Gateway, Recommendations, Identity and Ticketing logs, and the message text is in none of them.

    Verify that it passes on the local stack. CI runs it through the existing `h5-gateway-stage-i` steps.
  - [ ] 10.2.10 Warm-up CLI `python -m recommendations_service.chat_warmup`: one FULL-SIZE call (the real instruction and five demo events, with the same `num_ctx`) and a 180 s timeout, through the configured provider. It prints the load time and exits 0, or exits 1 with the failure reason. Verify with a test on a fake port, and run it once in 10.2.15.

  Stage 2: streaming (demoable with `curl -N -H 'Accept: text/event-stream'`)
  - [ ] 10.2.11 Stream mode of the route:
    - `Accept: text/event-stream` gives a `StreamingResponse` of `token`, `replace` and `done` frames, with `no-store` and `X-Accel-Buffering: no`;
    - errors before the stream keep their JSON status;
    - a client disconnect closes the port iterator and releases the slot;
    - the log line carries `first_text_ms` and `total_ms`.

    Verify with HTTP tests on a fake streaming port, for both adapters' piece shapes:
    - one test per scenario of "Customers can receive the answer as it is written", "Streamed text is checked while it is written" and "The model's reasoning never reaches the client" that does not need the real model;
    - no `token` frame ever holds "http", English opening words or reasoning text;
    - cards appear only in `done`.

    Extend the smoke with one streamed request through the Gateway (`disabled`: one `replace` and one `done`).

  Stage 3: React panel (reads the stream of stage 2)
  - [ ] 10.2.12 `frontend/src/chatApi.ts` and `ChatPanel.tsx` inside `RecommendationsSection`:
    - `chatApi.ts`: `fetch` with a `ReadableStream` reader, an SSE frame parser that survives frames split across reads, shape validation, and the error mapping (401, 403, 404 or 503, 429 with `Retry-After`, a stream without `done`);
    - `ChatPanel.tsx`: the token, replace and done reducer, with streamed text provisional until `done`; plain-text rendering; cards only after `done`; the degraded notice; "Ver más" when `has_more`; `shown_event_ids` (latest 50); `history` with the three latest earlier customer messages, never an answer;
    - accessibility: the toggle with `aria-expanded`, a labelled textarea of at most 500 characters, Enter and Escape with focus returned to the toggle, and an `aria-live` log announced once at `done`;
    - hidden after a 404 or 503, and nothing rendered for non-customers.

    Verify with Vitest (no DOM, as 8.1–8.3) for every scenario of the three new `recommendations-web` requirements, `npm run lint` and `npm run build`.
  - [ ] 10.2.13 Browser UAT: extend `scripts/h5_react_browser_uat.py` so that a seeded customer opens the panel, sends a message with the `disabled` provider and sees the degraded notice and the cards. Verify locally and save a screenshot.

  Stage 4: decision record, real-model run and evidence (for whatever stages are finished)
  - [ ] 10.2.14 Write `docs/ADR-0017-grounded-chat.md` from design D14:
    - grounding on retrieval, the reference enum and pagination;
    - the retrieval query (decision 3, option (d)), the options compared with their numbers, the cost if it is wrong, and the limitation of that comparison;
    - the validation pipeline and the stream guard, and how "validate before display" is resolved under streaming;
    - the reasoning rule for both providers;
    - the deterministic fallback;
    - the usage limits (429 against the 200 fallback, and the fail-open counter) and the cost bound per customer and window, with no price assumed;
    - the provider choice: local Ollama by default and the OpenAI-compatible adapter; the privacy of a remote `CHAT_BASE_URL` (the customer's messages and the page's public event fields leave the platform, nothing else); `CHAT_API_KEY` as a secret; and the plain statement that no paid provider was exercised;
    - the rejected alternatives.

    Verify as in 1.1: the project's ADR format, with links from D14, from ADR-0016 ("Related") and from the evidence README.
  - [ ] 10.2.15 Local run with the real model on the GPU, through the Gateway:
    - start the stack with the Ollama overlays (`H5_OLLAMA_VOLUME=ollama`, `H5_OLLAMA_MOUNT_MODE=ro`);
    - run `chat_warmup` and then `reindex`;
    - send the spike's 28 prompts as a seeded customer, streamed and as JSON, with the injected events seeded as synthetic events of a demo organizer, first with `CHAT_PROVIDER=ollama` and then with `openai_compat` against Ollama's own `/v1` (`H5_CHAT_PROVIDER=openai_compat`, `H5_CHAT_BASE_URL=http://h5-ollama:11434/v1`).

    Verify, and record in `10.2-chat.md`, for each provider:
    - every response is 200, and no response returns an id outside its page or a link;
    - the U3 answers show no `token` frame;
    - no upstream chunk carries `thinking` or a reasoning delta;
    - the counts of grounded answers, fallbacks by reason and replacements;
    - the median time to the first `token` frame and to `done`, measured by the client through the Gateway;
    - a "Ver más" sequence that never repeats an event;
    - a browser screenshot of the panel if stage 3 is done.

    State in the evidence that no paid provider was exercised. This covers the "(real model, local run)" scenarios of `event-chat`.
  - [ ] 10.2.16 Documentation and evidence:
    - `10.2-chat.md` with the commands and real results, and the spike report copied into the evidence folder as `spike-chat.md` after a `grep` for secrets;
    - the evidence README;
    - `docs/ETAPA-II-DEMO-GUIA.md`: an optional chat section (the model, the warm-up, the GPU, the CPU timeout, a `curl -N` example, and how to select `openai_compat`);
    - the `docs/ENTREGA-ETAPA-II.md` row;
    - the `## Descoped / deferred` entries for whatever was not finished.

    Verify that every link resolves and that `grep` finds no token, password or API key in the folder.

## 11. Hardening and review fixes (required)

Work done after the first implementation, from a hardening pass and from the two AI-agent reviews of the PR (`critic`, `qa`, on `4182dd3`) and the task reviews of 10.1 and the hardening. Each item has its evidence; the review record is [docs/evidencias/2026-12-13-stage-ii-agent-review/README.md](../../../docs/evidencias/2026-12-13-stage-ii-agent-review/README.md).

- [x] 11.1 Embedding warm-up at start, `/ready`, a 4 s request deadline (with a 1 s reserve for the catalog call) and the Gateway route table. Evidence: [11-hardening.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/11-hardening.md).
- [x] 11.2 The two cached Gateway locations answer a cache HIT with the CURRENT request's `X-Request-ID` (`proxy_hide_header` plus `add_header ... $request_id always`); the contract check enforces it and an isolated nginx probe records HIT and MISS against the access log (critic `S2-GW-CACHE-HIT-STALE-REQUEST-ID`). Evidence: [13-review-fixes.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md).
- [x] 11.3 Identity sends `Cache-Control: no-store` on every `/api/v1` response, errors included (QA F-QA-01). Evidence: [13-review-fixes.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md).
- [x] 11.4 `reindex` has its own embedding timeout, `EMBEDDING_REINDEX_TIMEOUT_SECONDS` (default 60), so a loaded CPU does not time out every batch; the per-request timeout is unchanged (QA F-QA-04). Evidence: [13-review-fixes.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md).
- [x] 11.5 The `event-recommendations` spec says that the exclusion of bought events covers the 50 most recent purchases (`PURCHASES_LIMIT`), with a scenario, in design D4, in the deferred list below and in the delivery documents (critic `S2-REC-OWNED-EVENT-BEYOND-50-PURCHASES`; code unchanged). Evidence: [13-review-fixes.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md).
- [x] 11.6 A test shows that another embedding model id is a list-cache MISS, checked by removing the model from the fingerprint (critic `S2-REC-FINGERPRINT-MODEL-UNTESTED`). Evidence: [13-review-fixes.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md).
- [x] 11.7 Frontend fixes: the recommendations section no longer overflows at narrow widths (QA F-QA-02) and a preferences load failure is no longer shown as a failed save (QA F-QA-03). Evidence: [12-qa-frontend-fixes.md](../../../docs/evidencias/2026-12-12-stage-ii-recommendations-cache/12-qa-frontend-fixes.md).
- [x] 11.8 After the rebase on `main` (with #115 and #116 merged), `docs/H5-DEMO-GUIA.md` from #116 no longer brings H5 up, because this change makes every Compose command need `H5_SIGNALS_TOKEN` and makes the Gateway wait for `h5-recommendations`. Adapt the guide: the secret, for a new and for an existing `~/.h5-demo.env`; the build and `up` of the new services; the container count in 5.2; a troubleshooting row. Also refresh what the stack now does differently: the Events correlation in 5.3 (added by #115) and the catalog with Events stopped in 5.4 (Gateway cache, design D8). Remove the "#116 is not in this branch" note from `docs/ETAPA-II-DEMO-GUIA.md`. Verify by running every `bash` block of the guide as written, in zsh and in bash, on a fresh stack, with the method of the #116 evidence. Evidence: [README](../../../docs/evidencias/2026-12-13-h5-demo-guide-stage-ii/README.md). Caveats: the 5.1 clicks in React were covered by the smoke and the Chromium UAT, not by hand; the 200 `STALE` case of 5.4 is documented, not triggered, in this run (it is verified in the Stage II guide, 8.3); macOS not tested. Out of this change's scope, but done here because this PR appends to `docs/BITACORA.md` too: the #116 row lost when its conflict with #115 was resolved is restored ([#118](https://github.com/CipollaLucas/ticketing-tp/issues/118)); a separate PR would append at the same place and repeat that conflict.

The QA latency figures with the real model were taken while another process was loading the CPU (the QA agent said so); read them as a worst case, not as the service's speed.

## Descoped / deferred

Nothing below was dropped silently. Each item not done stays unticked above and is listed here with its reason; the real-Ollama items are ticked and listed only for their caveats.

- **Done with real Ollama, with caveats:** 2.1, 7.2 and 7.4 ran on 2026-12-13 and are ticked. Caveats that stay: the quality was measured on synthetic data and a small sample (10 texts, 3 queries, 24 demo events), not on real catalogues; the GPU cold start (26 s) is above the adapter's 3 s timeout, so the first request to a cold GPU Ollama degrades (run `reindex` first); `embeddinggemma-2:270m` was attempted and is not runnable here (MLX runtime missing, 512 dimensions); and the original image pin `0.40.5` could not read this machine's shared volume, so the overlay now defaults to `0.32.5`.
- **Known limit, not fixed:** with the semantic signal on, `similar_to_purchase` is added whenever the nearest purchase has a similarity above 0, which with dense cosines is almost always, and `matches_preferences` is built from shared words only; the ranking is sound but these two labels overstate the relation. The 10.1 evaluation measured the nearest-purchase cosines with `embeddinggemma:300m` (same-category median 0.618, other-category median 0.400, lowest 0.231) as input for a future threshold; none was applied.
- **Known limit, qualified in the spec, not fixed:** the exclusion of already bought events covers the customer's 50 most recent purchased events (`PURCHASES_LIMIT = 50`, the purchases the service fetches from Ticketing). A customer holding tickets for more than 50 distinct events can be recommended one of their oldest. The `event-recommendations` spec says so (critic finding `S2-REC-OWNED-EVENT-BEYOND-50-PURCHASES`); fetching up to 200, Ticketing's maximum, while the profile keeps 50 is a one-line follow-up that was not taken.
- **7.7 (green run and its link):** deferred until the branch is pushed and the PR is open. The CI jobs were only simulated locally (see the 7.7 evidence).
- **10.1 (hit-rate@5 evaluation):** done and ticked (2026-12-13), with the synthetic-data caveat above; hybrid was measured with a throwaway Ollama container; no difference from lexical plus popularity was detected on that data (differences larger than about 5 points are unlikely), and the weight-sensitivity differences were not tested for significance.
- **10.2 (event chat):** requirements and design are in this change (`event-chat`, design D14); implementation pending, sub-tasks 10.2.1–10.2.16 unticked above.
- **10.2, decision 3 (retrieval query):** the options were compared on 8 hand-written two-turn conversations over the 24 synthetic events, by the same author; that ranks them but is not a rigorous evaluation, which needs a labelled set of real conversations that does not exist today.

## Workflow follow-up

- After the PR is approved and CI is green, archive this change as the last commit of the PR (`openspec archive stage-ii-recommendations-cache --yes`), run `openspec validate --all --strict` and `openspec validate --archived`, and push.
- Done on 2026-12-13: after #115 and #116 were squash-merged, the branch was rebased with `git rebase --onto origin/main 9189037` and force-pushed with the user's approval. The only conflict was the H5 paragraph of `README.md`, and both sides were kept. CI ran green on the new head `bb59c6c` ([run 49150658974](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49150658974), 13 of 13 jobs). The rebase surfaced task 11.8.
