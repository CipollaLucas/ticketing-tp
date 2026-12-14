# Proposal: stage-ii-event-chat

## Why

Stage II of the course project is about personalized event recommendations and caching. `stage-ii-recommendations-cache` (merged in #117) built the Recommendations service: a hybrid content-based ranking behind the Gateway, a three-layer cache, and a carousel, with no generative model in the request path. Its proposal left a conversational side panel as a stretch goal outside its specs.

The event chat lets a logged-in customer ask for upcoming events in their own words, on top of that recommender: the same retrieval picks the events, and a chat model only phrases the answer. It was first specified inside `stage-ii-recommendations-cache`; it now has its own change and pull request, so that change stays as it was merged and the chat is reviewed on its own.

## What Changes

- **A grounded event chat** (`POST /api/v1/me/chat`, capability `event-chat`) in Recommendations. A logged-in customer asks for events in their own words in a side panel. Recommendations retrieves one page of upcoming events with the same hybrid ranking, and a chat model writes a short Spanish answer that may cite only those events. The model is `gemma4:e4b` on the local Ollama by default; an OpenAI-compatible provider can be configured instead. The answer can stream; reasoning never reaches the client; a deterministic answer replaces the model's whenever it is off, slow, busy or invalid. The route is off by default, and its use is limited per customer.
- **React:** a chat side panel for customers in the catalog view, which shows the answer as it streams and the cited events as cards, with "Ver más" for the next page.
- **Caching:** chat responses are never cached, and the per-customer message counter is the only chat entry in the distributed cache.
- **Gateway:** the chat route has its own location, which passes the stream through without buffering or caching and with a read timeout above the service's chat timeout.
- **Decision record:** ADR-0017 (grounded chat) records the decisions of the design; it stays Proposed until this change is archived.

## Capabilities

### New Capabilities

- `event-chat`: a customer's free-text questions about upcoming events, answered by a chat model grounded on one page of retrieved events, with validated citations, streaming, a deterministic fallback, usage limits and a choice of chat provider (local Ollama by default, or OpenAI-compatible).

### Modified Capabilities

These three gain requirements only (ADDED); no existing requirement is changed.

- `recommendations-web`: the chat side panel for customers: availability, keyboard use, streamed answers and cards, and asking for more.
- `caching-policy`: chat responses are never cached, and the chat message counter lives only until its window ends.
- `gateway-stage-i`: the single public entrypoint routes the chat route to Recommendations and streams it without buffering or caching.

## Dependency

This change builds on `stage-ii-recommendations-cache` (merged in #117, archive pending). `recommendations-web` and `caching-policy` are introduced by that change and reach `openspec/specs/` when it is archived. This change adds requirements to them, so `stage-ii-recommendations-cache` is archived first. Because the deltas here are ADDED only, they validate both before and after that archive.

## Impact

- **New code:**
  - `services/recommendations/`: the chat domain, the use case, the rate limiter, the Ollama and OpenAI-compatible chat adapters, the route and a warm-up command;
  - `frontend/src/`: the chat panel and its API client.
- **Changed code:**
  - `gateway/three-service-preview.conf` (the chat location) and `scripts/h5_gateway_contract_check.py`;
  - `docker-compose.h5-gateway-preview.yml` and `docker-compose.h5-ollama.yml` (chat settings);
  - `services/recommendations/h5_recommendations_smoke.py` and `scripts/h5_react_browser_uat.py`.
- **Dependencies:** none new. The chat model `gemma4:e4b` is already in the local `ollama` volume and runs in the existing Ollama overlay; no new container.
- **APIs:** new `POST /api/v1/me/chat`, answered as JSON or as a server-sent-event stream.
- **CI:** runs the route with the `disabled` chat provider and tests both chat adapters against fake HTTP servers; it never contacts a model.
- **Docs:**
  - `docs/ADR-0017-grounded-chat.md`;
  - a chat section in `docs/ETAPA-II-DEMO-GUIA.md`, a row in `docs/ENTREGA-ETAPA-II.md`, and `docs/BITACORA.md`;
  - evidence under `docs/evidencias/2026-12-13-stage-ii-event-chat/`.

## Rollback plan

- **Chat:** `CHAT_ENABLED` is off by default, which answers 404 on the chat route. `CHAT_PROVIDER=disabled` keeps the route and answers with the deterministic fallback; switching a remote `openai_compat` provider back to `ollama` keeps the text on the platform. Nothing of a chat turn is stored, so there is nothing to migrate back.
- **Code:** reverting the PR removes the route, the panel, the Gateway location and the Compose settings. Recommendations, preferences and the carousel are unaffected.
- **OpenSpec:** if the change is not approved, nothing is archived. If the archive is reverted, `openspec validate --all --strict` must still pass.
