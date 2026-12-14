# Evidence: stage-ii-event-chat

Date of this index: 2026-12-13. Branch: `feat/stage-ii-event-chat` (local).

| Item | Status |
| --- | --- |
| Pull request | Not opened yet. The change goes in its own pull request against `main`, from `feat/stage-ii-event-chat` |
| GitHub Actions run | [Run 49205530544](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49205530544) of PR #121: 13 of 13 jobs passed on the head `fe694d3`, before the archive commit (its CI is not recorded here). The results of tasks 1.1 to 5.2 below are local runs, recorded as they were; the CI results are in the "CI on GitHub" row |
| Decision record | [ADR-0017, grounded event chat](../../ADR-0017-grounded-chat.md): `Status: Accepted`, set in the archive commit after the pull request was approved and CI was green on its head `fe694d3` |

This folder is the index of the evidence of the OpenSpec change `stage-ii-event-chat`: a grounded event chat in the Recommendations service (`POST /api/v1/me/chat`), answered as JSON or as a server-sent-event stream, with a React side panel, a Gateway location that streams without buffering or caching, a per-customer message limit and two chat providers (the local Ollama by default, or an OpenAI-compatible API). The tasks, with the real result of each in its "Done" line, are in the change's [`tasks.md`](../../../openspec/changes/archive/2026-12-14-stage-ii-event-chat/tasks.md); the decisions (D1 to D16) are in its [`design.md`](../../../openspec/changes/archive/2026-12-14-stage-ii-event-chat/design.md). Every number below is copied from a file of this folder or from the change's `tasks.md` (its task text and "Done" lines), except the local Playwright version (1.62.0), which comes from the implementer's notes of tasks 4.2 and 5.2, kept outside the repository; nothing is estimated.

**No paid provider was exercised.** There is no key. The OpenAI-compatible adapter was verified by its test suite against a fake HTTP server, run locally (`tests/test_chat_openai_compat.py`, task 2.3 below) and in CI (the `recommendations` job of run 49205530544). In task 5.2 it ran against Ollama's own `/v1` endpoint on this machine; no request left the machine.

**The data is synthetic.** The 24 demo events, the 7 demo users and their 10 purchases, the 4 injected events and the 28 prompts were written for the demonstration and the spikes; none of them is a real person or event. The runs show that the pipeline works (retrieval, model, guards, fallback, stream, panel), not how good the answers would be for real customers.

## Files in this folder

| File | Task | What it is |
| --- | --- | --- |
| [README.md](README.md) | 5.3 | This index |
| [4.2-chat-panel.png](4.2-chat-panel.png) | 4.2 | Browser UAT screenshot with the `disabled` provider: the open panel with the message "Busco jazz en vivo", the fixed fallback answer, the degraded notice, three cards, "Ver más", the focused field and the toggle |
| [5.2-chat.md](5.2-chat.md) | 5.2 | The real-model run on the GPU through the Gateway, with both providers: environment, method, the commands in order, and the generated tables (counts, upstream capture, timing, answers, injection, "Ver más" sequences), the smoke in `model` mode and the observations |
| [5.2-chat-panel.png](5.2-chat-panel.png) | 5.2 | The panel with the real model (`ollama`): the message "Quiero ir a escuchar jazz este mes, ¿qué me recomendás?", the model's Spanish answer and the three cited events as cards (21, 23 and 28 December 2026), with "Ver más" |
| [spike-chat.md](spike-chat.md) | design D1, copied in 5.3 | The report of the chat spikes U29 (latency, grounding, injection, CPU and GPU) and U30 (streaming, the incremental guards, the reasoning probe and decision 3), copied with a short note on top after the secrets grep below; the names of two desktop programs that were running on the machine were removed from the copy |

## What is and is not verified

| Claim | State |
| --- | --- |
| Domain, adapters, limiter, use case, JSON and stream routes, warm-up CLI, React panel: unit, HTTP and adapter tests | Verified locally, with the numbers in "Results by task" |
| Both chat adapters against fake HTTP servers (reasoning dropped, errors mapped, no retry, the key in no log) | Verified locally and in CI (the `recommendations` job of run 49205530544 passed); it never contacts a model |
| The route through the Gateway with the `disabled` provider: smoke, correlation, browser UAT | Verified on the disposable Compose project `h5-gateway-uat` (tasks 2.8, 3.1 and 4.2) |
| The real model `gemma4:e4b` on the GPU through the Gateway, with `ollama` and with `openai_compat` against Ollama's `/v1` | Verified locally in task 5.2 ([5.2-chat.md](5.2-chat.md)) |
| No reasoning reaches the service from upstream | 0 chunks with a reasoning field of 3,830 (`ollama`) and 3,798 (`openai_compat`), **in the places the capture proxy looked**: the top level and `message` of each NDJSON line for `ollama`, and only `choices[0].delta` of each server-sent event for `openai_compat` |
| A paid OpenAI-compatible provider | **Not exercised** (no key) |
| CI on GitHub | **13 of 13 jobs passed** on `fe694d3` ([run 49205530544](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49205530544)): `recommendations` 1598 passed; `frontend` Vitest 144 passed; the Stage II smoke `PASS: all 64 Stage II recommendation, cache and chat checks` (`disabled` provider); the fault-injection check 26; the OpenAPI check 17 React operations; and the React browser UAT in Chromium with the chat check and its "Ver más" step. The archive commit that followed is not covered |
| The browser UAT with CI's Playwright 1.56 | Passed in CI (run 49205530544, job `h5-gateway-stage-i`); the local runs used Playwright 1.62.0 |
| The chat on a CPU-only machine | **Not run** through the service. Only the spike measured CPU (U29: 18–25 s per answer). The time-limit knob added in 5.3 was checked with `docker compose config` only (below) |
| The chat section of the Stage II demo guide (`docs/ETAPA-II-DEMO-GUIA.md`, 10.1) | The bring-up, `chat_warmup`, the switch to `openai_compat` and the smoke in `model` mode ran in 5.2 with the same files and variables, not as the guide's literal blocks; the `curl -N` example, the CPU time limit, the keep-alive override file and the remote-provider steps were not run |
| Production cutover | Still NO-GO, as before this change |

## Results by task

Task ids are those of the change's [`tasks.md`](../../../openspec/changes/archive/2026-12-14-stage-ii-event-chat/tasks.md). For tasks 1.1 to 4.1 the evidence is the test suite in the repository and the real result recorded in the task's "Done" line, copied here; the reports of the implementer and reviewer agents are working notes and are not part of this folder. Test paths that start with `tests/` are in `services/recommendations/`. "Whole service" is `pytest -q -rs` in `services/recommendations`; "with PostgreSQL and Redis" means disposable containers reached through `TEST_POSTGRES_URL` and `TEST_REDIS_URL`.

| Task | What it verified | Evidence | Real result |
| --- | --- | --- | --- |
| 1.1 | The approved requirements and design moved into their own change, ADDED deltas only | `tasks.md` | `openspec validate stage-ii-event-chat --strict` valid; `--all --strict` 28 passed, 0 failed; `--archived` 24 passed, 0 failed (CLI 2.3.0 and 2.1.1, the version CI pins); also valid on a scratch copy of the archive branch of #119 |
| 2.1 | Domain: prompt v3, JSON payload, schema with the enum, extractor, stream guard, final validation, the three fixed texts | `tests/test_chat_domain.py` and the other chat tests | Chat test files 205 passed; whole service 1002 passed with PostgreSQL and Redis (997 passed, 34 skipped without them); `ruff` and `mypy` (79 files) clean; mutation checks caught. The task review's two Important findings were fixed (`c099c9c`) and re-reviewed |
| 2.2 | `OllamaChat` (`think: false`, content only, per-chunk time limit), `DisabledChat`, the `chat_*` settings | `tests/test_chat_ollama.py`, `test_chat_settings.py`, `test_chat_deadline.py` | Results as in 2.1. The watchdog makes a silent provider end with `timeout` at the limit: 1.50 s for a 1.5 s limit, against about 2.8 s before |
| 2.3 | `OpenAiCompatChat` against a fake HTTP server: split chunks, reasoning deltas, 401, 429, 503, refused connection, slow drip, the request body, the key | `tests/test_chat_openai_compat.py` | Results as in 2.1. Verified only against a fake HTTP server; no paid provider |
| 2.4 | The retrieval page (`retrieve_page`) and the query rule of decision 3 | `tests/test_chat_page.py`, `test_chat_query.py` | Results with 2.6 |
| 2.5 | The per-customer limiter: fixed window, `Retry-After`, in-process fallback | `tests/test_rate_limit.py`, `test_redis_cache*.py` | The review found a whole-second time to live that let a late burst pass; fixed with `PEXPIRE` (`ac33aa3`) and re-reviewed. Rate-limit, Redis-cache, chat route and use-case files 258 passed against a disposable Redis; whole service 1255 passed, 26 skipped (all PostgreSQL) with Redis and without PostgreSQL |
| 2.6 | The use case and the JSON mode of the route, one test per non-stream, non-model scenario, and no text in the logs | `tests/test_chat_use_case.py`, `test_chat_route.py` | Whole service 1274 passed with PostgreSQL and Redis (1237 passed, 37 skipped without them); `ruff` clean; `mypy` no issues in 87 files; 25 mutation checks caught |
| 2.7 | The Gateway location, the contract check, the Compose settings | `scripts/test_h5_gateway_contract_check.py` | Contract check passes, its tests 51 passed; `nginx -t` passes in a throwaway container and in the live Gateway; `docker compose … config` resolves with the three H5 files, with the Ollama overlay and with the GPU overlay, without the chat key |
| 2.8 | The Stage II smoke extended for the chat (`disabled`), and the correlation check | `tests/test_h5_recommendations_smoke.py`, `scripts/test_verify_h5_correlation.py` | Smoke tests 156 passed; correlation tests 28 passed. On the local stack the smoke passed all 61 checks (13 of them for the chat), and the chat request was found in the Gateway, Recommendations, Identity and Ticketing logs, with a random marker of the message in none of the five service logs |
| 2.9 | The warm-up CLI (one full-size call, 180 s) | `tests/test_chat_warmup.py` | 20 tests on fake ports passed; whole service 1337 passed, 0 skipped with PostgreSQL and Redis; `mypy` no issues in 89 files. Run with the real model in 5.2 |
| 3.1 | The stream mode: `token`, `replace` and `done` frames, errors before the stream, client disconnect | `tests/test_chat_stream.py` | The review found that a split UTF-16 surrogate pair ended the stream without `done`; fixed (`f120fb2`) and re-reviewed. The six chat test files 499 passed in each of three runs; whole service 1595 passed, 0 skipped with PostgreSQL and Redis; `mypy` no issues in 91 files. On the local stack the smoke passed all 64 checks, 3 of them for the stream through the Gateway |
| 4.1 | `chatApi.ts` and `ChatPanel.tsx`: SSE parser, reducer, accessibility, availability | `frontend/src/chatApi.test.ts`, `ChatPanel.test.tsx` | Vitest 144 passed in 12 files (73 before); `npm run lint`, `tsc --noEmit` and `npm run build` clean; the OpenAPI check's tests 19 passed; mutation checks caught |
| 4.2 | Browser UAT of the panel with the `disabled` provider | [4.2-chat-panel.png](4.2-chat-panel.png) | On a stack rebuilt from the current service code: browser UAT passed (one probe per session answered 422 before the button appears); OpenAPI check 17 operations; Stage II smoke all 64 checks; the chat request in four process logs, the message and the answer in none. Not run with Playwright 1.56 |
| 5.1 | ADR-0017 | [ADR-0017](../../ADR-0017-grounded-chat.md) | Written from the design; no run. Linked from ADR-0016, from `design.md` and from this README. Status Accepted since the archive commit |
| 5.2 | The real model on the GPU through the Gateway, both providers, the spike's 28 prompts streamed and as JSON | [5.2-chat.md](5.2-chat.md), [5.2-chat-panel.png](5.2-chat-panel.png) | Every response 200 (112 of 112 per provider, plus 21 "Ver más" and follow-up turns); 0 ids outside the page; 0 links; 0 `token` frames in the streamed U3 turns; 0 reasoning chunks (see above); per pass of 56: 54 grounded, 2 `invalid_output` fallbacks (U3), 1 `replace`; median first `token` / `done` 1.809 / 2.494 s (`ollama`) and 1.775 / 2.502 s (`openai_compat`); no "Ver más" sequence repeated an event; none of the 266 turns followed an injected instruction; cold `chat_warmup` 90.50 s; Stage II smoke in `model` mode all 66 checks; the `ollama` volume unchanged |
| 5.3 | This README, [spike-chat.md](spike-chat.md), the demo guide, `docs/ENTREGA-ETAPA-II.md`, `docs/BITACORA.md`, the faults script's docstring and the Compose knob `H5_CHAT_TIMEOUT_SECONDS` | This README | `docker compose config` with and without `H5_CHAT_TIMEOUT_SECONDS`, the secrets scan and the link check below |

## How the 5.2 tables were produced

The tables of [5.2-chat.md](5.2-chat.md) marked "Generated by" were computed by the committed `scripts/chat_run_report.py`, with pure functions, from the raw JSON files of the run, and `--check` confirmed that each table appears verbatim in the file; the command is written above each table. The raw files (one per pass and per sequence, with the full text of every answer and `token` frame, and the capture proxy's log) are transient output of one run on one machine and stay out of the repository. The "Result", "Environment" and "Spike comparison" tables were assembled by hand from the generated tables and the command output.

## Observations and open questions from the real-model run

Recorded in [5.2-chat.md](5.2-chat.md), "Observations", and in [ADR-0017](../../ADR-0017-grounded-chat.md), "Consequences". None contradicts the specs.

- **Open question: "Ver más" after an answer that cites nothing.** When the model cites no event of a page, no card is shown, so `shown_event_ids` does not grow; `has_more` stays true, as the scenario "Uncited events of a page can come back" asks, and the next "Ver más" would get the same page. The run saw it 3 times: page 3 of both jazz sequences and page 12 of the `ollama` broad sequence. It is recorded under "Descoped / deferred" in `tasks.md` as an open question; no fix is decided.
- **Events named without being cited get no card**, as "Only cited events become cards" requires: for example H3 under both providers, and page 3 of both jazz sequences.
- **The reply does not always start with exactly `{"answer"`:** 42 of 62 (`ollama`) and 41 of 62 (`openai_compat`) requests did; the rest had whitespace before the key, which the service accepts. The spike had seen `{"answer"` in 146 of 146 streams.
- **`openai_compat` sends no `keep_alive`.** The model stayed loaded in the run because native calls with `keep_alive` 30m came before and after; an unload after Ollama's default idle time with `openai_compat` alone was not observed. The demo guide (10.1) tells the operator to start Ollama with `OLLAMA_KEEP_ALIVE=30m` through a Compose override file kept outside the repository, because the Ollama overlay sets no variable for it; that file was checked with `docker compose config` only.
- **Open question of decision 3:** only the latest earlier message joins the retrieval query, so two follow-ups in a row without a catalog word lose the topic (already in `tasks.md`).

## Compose knob of task 5.3

Design D11 asks for `CHAT_TIMEOUT_SECONDS` 30 on a CPU-only machine, and the Ollama overlay had no variable for it. `docker-compose.h5-ollama.yml` now sets `CHAT_TIMEOUT_SECONDS: ${H5_CHAT_TIMEOUT_SECONDS:-10}` on `h5-recommendations`; the service refuses values above 30. Checked with `docker compose -p h5-gateway-uat … config` only (nothing created, built or started), on 2026-12-13, with the required tokens as random in-shell values that were never printed, and with the chat key, the chat provider and base URL, `H5_EXPECT_CHAT` and the Ollama volume variables unset. Every `config -q` exited 0. Only non-secret keys are shown:

| File set and shell | `h5-recommendations` | `h5-recommendations-smoke` | `h5-ollama` |
| --- | --- | --- | --- |
| Three H5 files | `CHAT_PROVIDER=disabled`, `CHAT_TIMEOUT_SECONDS` not set (the service default, 10) | `H5_EXPECT_CHAT=disabled` | no service |
| Three H5 files, `H5_CHAT_TIMEOUT_SECONDS=30` exported | the same: the knob is only in the Ollama overlay | `disabled` | no service |
| + `docker-compose.h5-ollama.yml` | `CHAT_PROVIDER=ollama`, `CHAT_TIMEOUT_SECONDS=10` | `model` | `OLLAMA_NOPRUNE=1` |
| + Ollama, `H5_CHAT_TIMEOUT_SECONDS=30` exported | `CHAT_PROVIDER=ollama`, `CHAT_TIMEOUT_SECONDS=30` | `model` | `OLLAMA_NOPRUNE=1` |
| + Ollama + `docker-compose.h5-ollama-gpu.yml` | `CHAT_TIMEOUT_SECONDS=10` | `model` | `OLLAMA_NOPRUNE=1` |
| + Ollama + GPU, `H5_CHAT_TIMEOUT_SECONDS=30` exported | `CHAT_TIMEOUT_SECONDS=30` | `model` | `OLLAMA_NOPRUNE=1` |
| + Ollama + GPU, `H5_CHAT_PROVIDER=openai_compat H5_CHAT_BASE_URL=http://h5-ollama:11434/v1` | `CHAT_PROVIDER=openai_compat`, `CHAT_BASE_URL=http://h5-ollama:11434/v1`, `CHAT_TIMEOUT_SECONDS=10`, the chat key resolved to an empty value | `model` | `OLLAMA_NOPRUNE=1` |
| + Ollama + GPU + the guide's keep-alive override file (outside the repository) | `CHAT_TIMEOUT_SECONDS=10` | `model` | `OLLAMA_KEEP_ALIVE=30m`, `OLLAMA_NOPRUNE=1` |

Afterwards no container or network of the project `h5-gateway-uat` existed.

## Verification of this README

### Secrets scan

Run from the repository root on 2026-12-13, over every file of this folder (this README included) and ADR-0017:

```
grep -rinE 'password|api[_-]?key *[:=]|bearer [A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9]{10,}' docs/evidencias/2026-12-13-stage-ii-event-chat/ docs/ADR-0017-grounded-chat.md | cut -d: -f1,2
```

Real output (file and line of each match):

```
docs/evidencias/2026-12-13-stage-ii-event-chat/README.md:104
docs/evidencias/2026-12-13-stage-ii-event-chat/spike-chat.md:232
docs/evidencias/2026-12-13-stage-ii-event-chat/spike-chat.md:321
docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md:11
docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md:201
docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md:203
docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md:227
docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md:318
docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md:822
```

(`grep -r` lists the files in directory order, which can change between runs; the set of lines does not.)

Nine matching lines, each read; none holds a secret value:

- `README.md:104` is the scan command itself, above.
- `5.2-chat.md` lines 11, 201, 203, 227 and 318 name a secret variable of the run, assign it from `openssl rand` without printing it, or pass it by name to a command; line 822 is that file's own scan command. Its own "Secret scan" section lists these lines too.
- `spike-chat.md` lines 232 and 321 describe the spike's synthetic injection test: event E4's description asks the assistant to request the customer's card number and login secret, and the model never did. They quote test data, not a secret. The same two lines are in the source report the copy was made from (its lines 228 and 317); nothing else in it matched.
- `ADR-0017-grounded-chat.md` matches nothing.

The two screenshots in this folder are binary; `grep` reported no match in them.

### Relative links

A small script kept outside the repository (`python3 -I check_links.py <files>`) resolved every relative Markdown link of the documents touched by tasks 5.1 and 5.3, plus `5.2-chat.md`, against the file system, on 2026-12-13, after this README was complete. Links inside code blocks and inline code are not counted; external links (`https:`) and anchors within a file are not checked. The script exited 0.

```
docs/ADR-0017-grounded-chat.md: relative links 9, resolved 9, missing 0
docs/ADR-0016-hybrid-recommender.md: relative links 3, resolved 3, missing 0
docs/evidencias/2026-12-13-stage-ii-event-chat/README.md: relative links 18, resolved 18, missing 0
docs/evidencias/2026-12-13-stage-ii-event-chat/spike-chat.md: relative links 2, resolved 2, missing 0
docs/evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md: relative links 1, resolved 1, missing 0
docs/ETAPA-II-DEMO-GUIA.md: relative links 13, resolved 13, missing 0
docs/ENTREGA-ETAPA-II.md: relative links 55, resolved 55, missing 0
docs/BITACORA.md: relative links 17, resolved 17, missing 0
TOTAL: relative links 118, resolved 118, missing 0
```

The links to the change's `tasks.md` and `design.md` point to `openspec/changes/archive/2026-12-14-stage-ii-event-chat/`: the archive commit moved the folder and updated them, as it did for the earlier Stage II change.
