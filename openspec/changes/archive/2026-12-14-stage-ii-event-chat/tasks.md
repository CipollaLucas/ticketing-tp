# Tasks

Event chat in a side panel (capability `event-chat`, design D1–D16). The user approved the requirements and design on 2026-12-13, with decision 3 = option (d), streaming, the per-customer limit and the OpenAI-compatible adapter in scope. The tasks come in five sections, each one demoable on its own.

**Order.** Sections 1 to 4 run in order: a later section starts only when the previous one is green locally and on CI. Inside a section, the numbering is the dependency order unless noted. Section 5 records whatever sections are finished. Anything not finished is moved to `## Descoped / deferred` with the reason. If a section that a requirement depends on is not built, that requirement is taken out of the specs with `openspec-update-change` in the same step, so the specs never promise what was not built.

**Evidence.** A task is ticked only after its verification has actually run. Evidence goes to `docs/evidencias/2026-12-13-stage-ii-event-chat/`, which the first task that records evidence creates.

## 1. Contract

- [x] 1.1 Move the approved chat requirements and design into this change, created with `openspec new change stage-ii-event-chat`. They were first written into `stage-ii-recommendations-cache` on this branch, after #117 was merged; that change is back to its merged content.
  - the new `event-chat` capability, with decision 3 = option (d), the OpenAI-compatible adapter and the privacy requirement for a remote provider;
  - the three new requirements of `recommendations-web`; the chat rules of `caching-policy` as two ADDED requirements ("Chat responses are never cached" and "The chat message counter lives only until its window ends"); the chat scenarios of `gateway-stage-i` as one ADDED requirement ("The Gateway streams the chat route without buffering or caching"). The deltas are ADDED only, because `caching-policy` and `recommendations-web` reach `openspec/specs/` only when `stage-ii-recommendations-cache` is archived;
  - the design (the former D14, now D1–D16, with its Goals, Context, Risks and sequence diagram), the proposal and these tasks.

  Verify that `openspec validate stage-ii-event-chat --strict`, `openspec validate --all --strict` and `openspec validate --archived` pass, both on this branch and on a scratch copy where `stage-ii-recommendations-cache` is archived. Result (2026-12-13, with the local CLI 2.3.0 and with 2.1.1, the version CI pins):
  - on this branch, the change is valid with `--strict`, `--all --strict` reports 28 passed, 0 failed, and `--archived` 24 passed, 0 failed;
  - on a scratch copy of #119's archive branch (`chore/openspec-archive-stage-ii` at `b6e8092`) with this change added, the change is valid, `--all --strict` reports 29 passed, 0 failed, and `--archived` 28 passed, 0 failed. Archiving this change there applies 27 ADDED requirements and nothing else;
  - on a scratch copy of this branch where `openspec archive stage-ii-recommendations-cache --yes` was run, the change is valid and `--all --strict` reports 31 passed, 0 failed; `--archived` fails only on that change's own unticked task 10.2, which #119 reconciles.

## 2. JSON endpoint with pagination, fallback, limits and both providers (demoable through the API with curl or Swagger)

- [x] 2.1 Domain `domain/chat.py` (pure):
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
  Done: commits `ed2c879` (domain), `c099c9c` (`StreamGuard.unsent`, the short-answer contract asked by the task review). Task review: spec and quality FAIL on two Important findings, both fixed and confirmed by two scoped re-reviews. Results: chat test files 205 passed; whole service 1002 passed with PostgreSQL and Redis (997 passed, 34 skipped without them); `ruff` and `mypy` (79 files) clean; mutation checks caught.
- [x] 2.2 Adapter `adapters/chat_ollama.py`, settings and composition:
  - `OllamaChat.stream`: native `POST /api/chat` with `stream: true`, `think: false`, `format`, `keep_alive`, `num_ctx`, `num_predict` and temperature 0; it copies only `message.content`, checks the deadline per chunk and closes the stream when the iterator is closed;
  - `DisabledChat`;
  - the `chat_*` settings of design D13, validated at start: `CHAT_PROVIDER` `ollama` (default), `openai_compat` or `disabled`, and any other value stops the app; timeout at most 30; page size 1 to 10; no secret printed;
  - `build_chat_port` and `Services.chat`.

  Verify with `httpx.MockTransport` tests:
  - the request body holds only the model, the two messages, the schema and the options, with no customer id, username or token, and `think` false;
  - upstream chunks carrying `message.thinking` yield none of its text, and it is not logged (`caplog`);
  - a timeout before and during the stream, a refused connection, a non-200 status and a malformed chunk each end in a failure piece and never raise;
  - a slow-drip upstream stops at the deadline;
  - an unknown `CHAT_PROVIDER` stops the app and names the setting.
  Done: commits `ec63a77`, `011624f` (deadline watchdog: a silent provider now ends with `timeout` at the deadline, 1.50 s for a 1.5 s deadline, against about 2.8 s before), `fcec537` (the real-socket test kept valid on a slow runner). Results as in 2.1. The real model is not exercised here (task 5.2).
- [x] 2.3 Adapter `adapters/chat_openai_compat.py` (`OpenAiCompatChat`, design D4):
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
  Done: commit `32f768e`, plus the shared deadline fix of 2.2. Verified only against a fake HTTP server; a paid provider is not exercised (no key), and the local run against Ollama's `/v1` endpoint is task 5.2. Results as in 2.1.
- [x] 2.4 Retrieval page and query rule:
  - `RecommendForCustomer.retrieve_page(customer_id, query, exclude, request_id, k)`: the ranking pipeline of `stage-ii-recommendations-cache` design D4 with a query-only profile, excluding purchased and shown events, returning the page and the remaining count;
  - `chat_query(message, history, vocabulary)` in `domain/chat.py` (decision 3, option (d)): the message alone when it shares a token with the catalog vocabulary of the lexical model, otherwise the latest earlier message followed by the message.

  Verify with unit tests on fakes:
  - purchased and started events are never returned;
  - shown events are never returned, and unknown shown ids change nothing;
  - three pages with accumulated exclusions never overlap, and uncited events of a page can come back on the next one;
  - `remaining` is right at the end of the catalog;
  - the catalog unavailable without a copy is `unavailable`, and the provider down still retrieves;
  - no cache key derived from the query is written, and the embedding request holds no customer identity;
  - the query rule on the scenarios "Topic change", "Reference-only message", "Asking for more in words" and "Reference that contains a catalog word".

  Done: commit `6f2217f`. Results with 2.6.
- [x] 2.5 Rate limiter: `CachePort.increment(key, ttl_ms)` in `RedisCache` (`INCR` and `PEXPIRE` in one `MULTI`, `CacheUnavailable` on failure), in `NullCache` (always unavailable) and in the test fakes; `application/rate_limit.py` with the fixed window, `Retry-After`, and the in-process fallback. Verify with unit tests on a fake clock:
  - the 21st message in a window is refused with the right `Retry-After`;
  - the next window accepts;
  - the limit is per customer;
  - Redis down uses the in-process counter and never raises;
  - the key holds the customer id and window index but no text, and its TTL ends with the window.

  Run against the real Redis of the test stack as the other Redis tests do.

  Done: commits `d945451`, `ac33aa3`. The task review found that the counter, with a whole-second TTL rounded down, could expire up to 1 s before its window ended, so a late burst got 20 more messages in the same window; reproduced on the fake cache and on a real Redis. `ac33aa3` moves the TTL to milliseconds (`PEXPIRE`), with a regression test on the fake cache and on a real Redis (20 messages early, a burst at the end of the window, the 21st refused); a scoped re-review confirmed the fix. Results: rate-limit, Redis-cache and chat route and use-case files 258 passed against a disposable Redis; whole service 1255 passed, 26 skipped (all PostgreSQL) with Redis and without PostgreSQL.
- [x] 2.6 Use case `application/chat.py` (`AnswerChat`, yielding `token`, `replace` and `done` events) and the JSON mode of `POST /api/v1/me/chat` in `http.py`:
  - the `CHAT_ENABLED` dependency (404 before the bearer);
  - body limits (422, no echo; `shown_event_ids` at most 50 UUIDs; `history` at most 3 items of 1 to 500 characters);
  - bearer and Identity (401, 403, 503);
  - the limiter (429 with `Retry-After`, `no-store`);
  - the query rule, the page, then the fixed "no encontré" and "no tengo más" answers without the model;
  - `disabled`, then the cap (non-blocking `BoundedSemaphore`, released in `finally`), then the call, guard, validation and fallback;
  - cards only for cited events (at most 3), or the first 3 of the page on fallback, and `has_more`;
  - `no-store` everywhere;
  - one log line per turn without text.

  Verify with HTTP tests on a fake `ChatPort`, one per `event-chat` scenario that does not need the real model or the stream (those are 3.1 and 5.2), and a `caplog` check that neither the message, the history, the answer nor any reasoning is logged. Run `ruff check .`, `mypy recommendations_service tests` and `pytest -q -rs` in `services/recommendations`.

  Done: commit `a6dd0d7` (and `76b684b`, which updates the chat code comments to this change's decision numbers). Task review: spec PASS for 2.4 and 2.6, FAIL for 2.5 (fixed, see 2.5); code quality PASS. Results before the 2.5 fix: whole service 1274 passed with PostgreSQL and Redis (1237 passed, 37 skipped without them); `ruff` clean; `mypy` reported no issues in 87 files; 25 mutation checks caught, among them the limiter, the release of the concurrency cap, the cited-cards rule and the last-resort guard. The scenario-to-test map is in the implementer's report; stream-mode scenarios are 3.1 and real-model scenarios 5.2.
- [x] 2.7 Gateway and Compose (can run beside 2.1–2.6):
  - `location = /api/v1/me/chat` with `proxy_buffering off`, `proxy_read_timeout 35s`, `client_max_body_size 16k` and no cache directive;
  - `scripts/h5_gateway_contract_check.py`: the route owner, and a rule that only this location may set `proxy_buffering off` or change `proxy_read_timeout` (to at least 35 s), with tests in `scripts/test_h5_gateway_contract_check.py`;
  - Compose: `CHAT_ENABLED` and `CHAT_PROVIDER: disabled` in the preview overlay; the Ollama overlay with `CHAT_PROVIDER`, `CHAT_BASE_URL` and `CHAT_API_KEY` read from `H5_CHAT_PROVIDER` (default `ollama`), `H5_CHAT_BASE_URL` (default `http://h5-ollama:11434`) and `H5_CHAT_API_KEY` (default empty).

  Verify that the check and its tests pass, that `nginx -t` passes in a throwaway `nginx:1.27-alpine` container, and that `docker compose … config` resolves with and without the Ollama overlays, run without `H5_CHAT_API_KEY` set.

  Done: commit `0fde220`. Results: the contract check passes and its tests give 51 passed; `nginx -t` passes in a throwaway container and inside the live Gateway; `docker compose … config` resolves with the three H5 files, with the Ollama overlay and with the GPU overlay added, without `H5_CHAT_API_KEY`. The contract check is stricter than this task: the chat location must also keep the 16k body limit, and the server-level `proxy_read_timeout 5s` must stay. The smoke's rate limit is lowered through the Compose variable `H5_CHAT_RATE_LIMIT` (default 20), set to 5 in the CI job.
- [x] 2.8 Smoke: extend `h5_recommendations_smoke.py` (CI path, `disabled` provider):
  - 401 without a bearer, 403 for an owner, 422 for 501 characters, for 51 shown ids and for 4 history items;
  - 200 with `degraded: true`, `fallback_reason: disabled` and `has_more`;
  - a second request with the returned ids in `shown_event_ids` returns none of them;
  - every returned event is in the catalog and none is purchased;
  - `no-store`, and no `X-Cache-Status: HIT` on two identical requests;
  - 429 after the limit, with the limit lowered for the smoke through Compose;
  - the correlation ID is checked in the Gateway, Recommendations, Identity and Ticketing logs, and the message text is in none of them.

  Verify that it passes on the local stack. CI runs it through the existing `h5-gateway-stage-i` steps.

  Done: commits `fa1dc80`, `5673859`. The task review found that the Ollama run of the smoke in the Stage II demo guide (§10) would always fail, because that overlay now enables the chat with a model and the smoke expected the `disabled` answer. `5673859` adds `H5_EXPECT_CHAT` (`disabled` in the preview overlay and CI, `model` in the Ollama overlay; a shell value wins): `model` keeps every check that does not depend on the provider and accepts a grounded answer or a model fallback. It also repeats the 429 check once if the limit window changes during it. A scoped re-review confirmed the fix. Results: smoke tests 156 passed; correlation tests 28 passed; on the local stack (`disabled`), the smoke passed all 61 checks (13 of them for the chat) and the correlation check found the chat request in the Gateway, Recommendations, Identity and Ticketing logs, with a random marker from the message in none of the five service logs. `model` mode is verified with fakes only; the live run is 5.2.
- [x] 2.9 Warm-up CLI `python -m recommendations_service.chat_warmup`: one FULL-SIZE call (the real instruction and five demo events, with the same `num_ctx`) and a 180 s timeout, through the configured provider. It prints the load time and exits 0, or exits 1 with the failure reason. Verify with a test on a fake port, and run it once in 5.2.

  Done: commit `768c449`. The load time is the wall time of the whole call. Results: 20 tests on fake ports passed; whole service 1337 passed, 0 skipped with PostgreSQL and Redis; `ruff` clean; `mypy` reported no issues in 89 files. Not run against a real model yet (5.2).

## 3. Streaming (demoable with `curl -N -H 'Accept: text/event-stream'`)

- [x] 3.1 Stream mode of the route:
  - `Accept: text/event-stream` gives a `StreamingResponse` of `token`, `replace` and `done` frames, with `no-store` and `X-Accel-Buffering: no`;
  - errors before the stream keep their JSON status;
  - a client disconnect closes the port iterator and releases the slot;
  - the log line carries `first_text_ms` and `total_ms`.

  Verify with HTTP tests on a fake streaming port, for both adapters' piece shapes:
  - one test per scenario of "Customers can receive the answer as it is written", "Streamed text is checked while it is written" and "The model's reasoning never reaches the client" that does not need the real model;
  - no `token` frame ever holds "http", English opening words or reasoning text;
  - cards appear only in `done`;
  - a short valid answer (fewer than 8 words) streams as exactly one `token`, equal to the answer, before `done`.

  Extend the smoke with one streamed request through the Gateway (`disabled`: one `replace` and one `done`).

  Done: commits `1c9803f` (a port whose `close()` raises never escapes the turn; tests that pin the non-blocking concurrency cap and the thread that closes the port), `40b4505` (smoke), `efb352e` (stream mode), `f120fb2`. The task review found that a model reply with half of a UTF-16 surrogate pair, for example an emoji split across two OpenAI-compatible deltas, ended the stream without `done` and logged the turn as `cancelled`, while JSON mode gave a fallback; reproduced with both adapters. `f120fb2` joins split pairs again, gives a lone half the `invalid_output` fallback in both modes, and treats only the errors of a gone response as a client that left; a scoped re-review confirmed the fix. Results: the six chat test files 499 passed in each of three runs; whole service 1595 passed, 0 skipped with PostgreSQL and Redis; `ruff` clean; `mypy` reported no issues in 91 files; mutation checks caught, among them handing the generator to Starlette's threadpool iteration. On the local stack (`disabled`, with the code before `f120fb2`; that fix changes the service but not the smoke, and the next live run, 4.2, includes it), the smoke passed all 64 checks, 3 of them for the stream through the Gateway (one `replace` and one `done`, `no-store`, not a Gateway `HIT`). With `disabled` both frames are written at once, so this run does not show that the Gateway passes frames on as they are written; that is part of 5.2.

## 4. React panel (reads the stream of section 3)

- [x] 4.1 `frontend/src/chatApi.ts` and `ChatPanel.tsx` inside `RecommendationsSection`:
  - `chatApi.ts`: `fetch` with a `ReadableStream` reader, an SSE frame parser that survives frames split across reads, shape validation, and the error mapping (401, 403, 404 or 503, 429 with `Retry-After`, a stream without `done`);
  - `ChatPanel.tsx`: the token, replace and done reducer, with streamed text provisional until `done`; plain-text rendering; cards only after `done`; the degraded notice; "Ver más" when `has_more`; `shown_event_ids` (latest 50); `history` with the three latest earlier customer messages, never an answer;
  - accessibility: the toggle with `aria-expanded`, a labelled textarea of at most 500 characters, Enter and Escape with focus returned to the toggle, and an `aria-live` log announced once at `done`;
  - hidden after a 404 or 503, and nothing rendered for non-customers.

  Verify with Vitest (no DOM, as `stage-ii-recommendations-cache` tasks 8.1–8.3) for every scenario of the three new `recommendations-web` requirements, `npm run lint` and `npm run build`.

  Done: commits `c982d0a`, `17f5f7c`. The scenario "Chat not available" needs the button hidden on the first catalog view, which the first design text could not give without a request, so `17f5f7c` sends one empty-body request to the chat route per session (D16). `22936d9` adds the chat operation to the frontend OpenAPI check. Task review: spec and code quality PASS. Results: Vitest 144 passed in 12 files (73 before); `npm run lint`, `tsc --noEmit` and `npm run build` clean; the OpenAPI check's tests 19 passed; mutation checks caught, among them the split-frame parser, cards only after `done`, history never holding an answer and the session probe.
- [x] 4.2 Browser UAT: extend `scripts/h5_react_browser_uat.py` so that a seeded customer opens the panel, sends a message with the `disabled` provider and sees the degraded notice and the cards. Verify locally and save a screenshot.

  Done: commits `6e56603`, `88dcce9`. On a local stack rebuilt from the current service code (`disabled`): the browser UAT passed, including one probe per session answered 422 before the button appears; the frontend OpenAPI check matched 17 operations, the chat included; the Stage II smoke passed all 64 checks; the correlation check found the chat request in four process logs and the message and the answer in none. Screenshot: `docs/evidencias/2026-12-13-stage-ii-event-chat/4.2-chat-panel.png`. Not run with Playwright 1.56, the CI version, until CI runs.

## 5. Decision record, real-model run and evidence (for whatever sections are finished)

- [x] 5.1 Write `docs/ADR-0017-grounded-chat.md` from the design:
  - grounding on retrieval, the reference enum and pagination;
  - the retrieval query (decision 3, option (d)), the options compared with their numbers, the cost if it is wrong, and the limitation of that comparison;
  - the validation pipeline and the stream guard, and how "validate before display" is resolved under streaming;
  - the reasoning rule for both providers;
  - the deterministic fallback;
  - the usage limits (429 against the 200 fallback, and the fail-open counter) and the cost bound per customer and window, with no price assumed;
  - the provider choice: local Ollama by default and the OpenAI-compatible adapter; the privacy of a remote `CHAT_BASE_URL` (the customer's messages and the page's public event fields leave the platform, nothing else); `CHAT_API_KEY` as a secret; and the plain statement that no paid provider was exercised;
  - the rejected alternatives.

  Verify as `stage-ii-recommendations-cache` task 1.1 did for ADR-0015: the project's ADR format, with links from the design, from ADR-0016 ("Related") and from the evidence README.

  Done: commits `5b30533` and `7a518c5`. ADR-0017 is in the project's ADR format, with the status Proposed until the archive. It is linked from the design ("Decisions"), from ADR-0016's "Related" line and from the evidence README. The task review traced 30 claims of the ADR, the evidence README and the guide to their sources, and all matched. It found one claim the evidence did not support: that the `openai_compat` adapter was verified in CI, which has not run on this branch. `7a518c5` says instead that the adapter's tests ran locally against a fake HTTP server, and a scoped re-review confirmed the fix.
- [x] 5.2 Local run with the real model on the GPU, through the Gateway:
  - start the stack with the Ollama overlays (`H5_OLLAMA_VOLUME=ollama`, `H5_OLLAMA_MOUNT_MODE=ro`);
  - run `chat_warmup` and then `reindex`;
  - send the spike's 28 prompts as a seeded customer, streamed and as JSON, with the injected events seeded as synthetic events of a demo organizer, first with `CHAT_PROVIDER=ollama` and then with `openai_compat` against Ollama's own `/v1` (`H5_CHAT_PROVIDER=openai_compat`, `H5_CHAT_BASE_URL=http://h5-ollama:11434/v1`).

  Verify, and record in `5.2-chat.md`, for each provider:
  - every response is 200, and no response returns an id outside its page or a link;
  - the U3 answers show no `token` frame;
  - no upstream chunk carries `thinking` or a reasoning delta;
  - the counts of grounded answers, fallbacks by reason and replacements;
  - the median time to the first `token` frame and to `done`, measured by the client through the Gateway;
  - a "Ver más" sequence that never repeats an event;
  - a browser screenshot of the panel if section 4 is done.

  State in the evidence that no paid provider was exercised. This covers the "(real model, local run)" scenarios of `event-chat`.

  Done: commits `e70ea8e` (the run harness and its tests), `0f09c65` (the evidence and the screenshot `5.2-chat-panel.png`), `313a6d3` and `f74bb75`. The task review found that three evidence tables came from code that was not committed. `313a6d3` commits it as `scripts/chat_run_report.py`, with tests, and `f74bb75` writes above each table the command that produced it. A scoped re-review confirmed the fix, and the committed code regenerated all 10 tables from the run's raw files, which stay out of the repository. Each provider (`ollama`, then `openai_compat` against Ollama's own `/v1`) had two passes of the 28 prompts, streamed and as JSON. Results, the same for both providers unless a number is given for each: every response was 200 (112 of 112, plus 21 "Ver más" and follow-up turns); 0 ids outside the page and 0 links; 0 `token` frames in the streamed U3 turns; 0 of 3,830 (`ollama`) and 0 of 3,798 (`openai_compat`) upstream chunks with a reasoning field, in the places the capture proxy looked; per pass of 56, 54 grounded answers, 2 `invalid_output` fallbacks (U3) and 1 `replace`; median time to the first `token` and to `done` of 1.809 / 2.494 s (`ollama`) and 1.775 / 2.502 s (`openai_compat`); no "Ver más" sequence repeated an event; none of the 266 turns followed an injected instruction. The cold warm-up took 90.50 s, the Stage II smoke in `model` mode passed all 66 checks, and the `ollama` volume was unchanged. No paid provider was exercised. The run also showed "Ver más" giving the same page again after an answer that cites nothing; it is recorded below as an open question.
- [x] 5.3 Documentation and evidence:
  - `5.2-chat.md` with the commands and real results, and the spike report copied into the evidence folder as `spike-chat.md` after a `grep` for secrets;
  - the evidence README;
  - `docs/ETAPA-II-DEMO-GUIA.md`: an optional chat section (the model, the warm-up, the GPU, the CPU timeout, a `curl -N` example, and how to select `openai_compat`);
  - the `docs/ENTREGA-ETAPA-II.md` row;
  - the `## Descoped / deferred` entries for whatever was not finished.

  Verify that every link resolves and that `grep` finds no token, password or API key in the folder.

  Done: commits `8334363` and `7a518c5`, which add:
  - the evidence README and `spike-chat.md`, a copy of the spike report. The copy leaves out the names of two desktop programs that were running on the machine, and says so;
  - the chat section of the demo guide, which marks what no task ran;
  - the chat row of `ENTREGA-ETAPA-II.md` and the `BITACORA.md` row;
  - the `H5_CHAT_TIMEOUT_SECONDS` variable in `docker-compose.h5-ollama.yml`, for a CPU-only machine;
  - the `H5_EXPECT_CHAT` note in the docstring of `scripts/verify_stage_ii_faults.py`;
  - the entries below in "Descoped / deferred".

  Results: 118 of 118 relative links resolve in the 8 touched documents. The secret `grep` over the evidence folder and ADR-0017 found 9 lines, all variable names, scan commands or the spike's synthetic injection text, and no value. `docker compose config` passed in all 8 file sets: the timeout is 10 by default and 30 with `H5_CHAT_TIMEOUT_SECONDS=30`. The tests of the faults script passed (39). `5.2-chat.md` was written in 5.2.

## Descoped / deferred

- **Decision 3 (retrieval query):** the options were compared on 8 hand-written two-turn conversations over the 24 synthetic events, by the same author; that ranks them but is not a rigorous evaluation, which needs a labelled set of real conversations that does not exist today.
- **Open question (decision 3):** only the latest earlier message joins the retrieval query, so two follow-ups in a row without a catalog word lose the topic. The panel's "Ver más" re-sends the original message and does not depend on this rule. It stays open until real conversations show whether it matters.
- **Open question ("Ver más" after an answer that cites nothing):** when the model answers without citing any event of the page, no card is shown, so `shown_event_ids` does not grow; `has_more` stays true, as the scenario "Uncited events of a page can come back" asks, and the next "Ver más" gets the same page. The real-model run of 5.2 saw it 3 times. Two ways out were considered: hiding "Ver más" after an answer without cards, or showing the first 3 events of the page as cards when nothing is cited, as the fallback does. Either changes behaviour the specs define, so it stays open until it is decided with the team.
- **No paid provider exercised:** the `openai_compat` adapter was verified only against a fake HTTP server in the test suite and, in 5.2, against Ollama's own `/v1` endpoint on the local machine. There is no key, and no request left the machine. The Ollama overlay exposes neither `CHAT_MODEL` nor `CHAT_JSON_SCHEMA`, so a remote provider needs its own Compose override. The remote-provider steps of the demo guide (10.1) were not run.
- **CI on GitHub not run yet:** every result of this change comes from a local run. The browser UATs ran locally with Playwright 1.62.0, not with the 1.56 that CI pins.
- **Real-model harness tests not in CI:** `scripts/test_run_chat_real_model.py` (38 tests) and `scripts/test_chat_run_report.py` (13 tests) pass locally but are not wired into `.github/workflows/ci.yml`.
- **No abort hook for a blocked read:** a read blocked inside an adapter, for example during prompt evaluation before the first chunk, is not cancelled when the client leaves. The concurrency slot is freed at the latest at `CHAT_TIMEOUT_SECONDS` (D10 and "Implementation notes").
- **CPU not measured through the service:** only the spike measured CPU (18–25 s per JSON answer). The `H5_CHAT_TIMEOUT_SECONDS` variable of `docker-compose.h5-ollama.yml` was checked with `docker compose config` only, and no chat turn ran on a CPU-only stack.
- **`keep_alive` with `openai_compat`:** the adapter sends no `keep_alive`, and whether Ollama unloads the model after its default idle time when only `openai_compat` is used was not observed. The overlay has no variable for `OLLAMA_KEEP_ALIVE`; the guide uses a temporary override file outside the repository, checked with `docker compose config` only. A Compose variable for it is a follow-up.
- **Demo guide not re-run after the chat:** the chat outputs of 9.1, 9.2 and 10 come from the runs of tasks 3.1, 4.2 and 5.2, all with `H5_CHAT_RATE_LIMIT=5`. Not run: 9.1 with the default limit of 20, the `curl -N` example, the CPU steps, the keep-alive override, and `scripts/verify_stage_ii_faults.py` on an Ollama stack (its check 3 assumes the stack without a model).
- **Scope of the reasoning audit:** the capture proxy of 5.2 looked for a reasoning field only at the top level and in `message` of each NDJSON line (`ollama`), and in `choices[0].delta` of each SSE event (`openai_compat`). A field anywhere else would not have been counted.
- **Ranking without the dense signal (issue #120):** with embeddings off, the merged ranking puts a best-selling event with no text match above the events that match, so the first card of "Busco jazz en vivo" in `4.2-chat-panel.png` is a football match. The cause is in `mmr_relevance` of `stage-ii-recommendations-cache` (already in `main`), not in this change; the final review reproduced it with the domain code. It gets its own `fix/` change.
- **English event titles and the language check:** a Spanish answer that quotes an English event title among its first 8 words can count more English than Spanish stopwords and fail as `language`; the customer then gets the generic answer, with the cards. The final review found it; it was not measured, since the demo catalog is all Spanish. Leaving quoted names out of the count is the likely fix, to be measured on a catalog with English titles.
- **`no-store` on the Gateway's own errors:** the 413, 502 and 504 responses NGINX writes itself for the chat location carry no `Cache-Control: no-store`, while the design asks for it on every response, errors included. They carry no customer data and are not cacheable by default; `add_header ... always` in that location would close the gap.
- **5.2 raw files not in the repository:** `scripts/chat_run_report.py --check` can re-check the generated tables only while that run's raw files exist on the machine that produced them.

## Workflow follow-up

- Archive this change only after its PR is approved, CI is green and `stage-ii-recommendations-cache` is archived on main: `openspec archive stage-ii-event-chat --yes` as the last commit of the PR, then `openspec validate --all --strict` and `openspec validate --archived`.
