# ADR-0016 — Hybrid content-based recommender and embedding providers

> **Estado actual (14/12/2026): GO para el despliegue del TP con datos sintéticos**, por decisión del responsable. Las menciones anteriores a NO-GO conservan el contexto histórico. Ver [decisión](H5-TECHNICAL-ACCEPTANCE-DECISION.md) y [ensayo](evidencias/2026-12-14-legacy-rehearsal-automated.md).

Status: Accepted (2026-12-13; proposed 2026-12-12). Implemented and merged in [PR #117](https://github.com/CipollaLucas/ticketing-tp/pull/117) (`1dcc948`), with CI green on its head `b9183de`; accepted when the change was archived. Decided in the OpenSpec change `stage-ii-recommendations-cache` (design D4–D6); implemented in that change. The status becomes Accepted in the archive commit, after the pull request is approved and CI is green. Complements [ADR-0005](ADR-0005-microservices-hexagonal.md) and [ADR-0015](ADR-0015-caching-strategy.md). Related: [ADR-0017](ADR-0017-grounded-chat.md) (grounded event chat, change `stage-ii-event-chat`, Accepted), which retrieves each chat page with this ranking. No production cutover (still NO-GO).

## Context

Stage II asks for personalized event recommendations from the customer's history and preferences. The data available is small:
- Events has public event text (name, description, venue, dates, owner). It has no categories.
- Ticketing has the purchases per customer and the tickets sold per event. No route exposes them yet.
- A customer's free-text preferences would be stored by the new Recommendations service.

There are few customers and orders, so collaborative filtering would learn little. The service must answer in milliseconds once warm, explain each recommendation and keep working when a dependency fails. CI has no model and no network access to providers.

The local machine has an RTX 2070 (8 GB) and an Ollama volume that already holds `embeddinggemma:300m`, `embeddinggemma-2:270m` and `gemma4:e4b`.

## Decision

### A hybrid ranking with three signals, no generative model in the request path

For a customer, the candidates are the events from the catalog copy (up to 500) that are published, have `start_at > now` and are not in the customer's purchases (only the latest 50 purchased events are fetched and excluded; a customer holding tickets for more than 50 distinct events can be recommended one of their oldest; a known limit, qualified in the `event-recommendations` spec). Three rankings are computed over them:

- **Dense:** cosine similarity between embeddings. The score is the mean, over the parts present, of `cos(weighted centroid of purchased-event vectors, e)` and `cos(preference query vector, e)`. It places "saxophone and trumpet concert" near "jazz night" with no words in common.
- **Lexical:** TF-IDF with sublinear tf and smoothed idf, over candidates and history. Tokens come from name, venue and description, with accents folded and Spanish and English stopwords removed, plus `venue:<slug>` and `organizer:<owner_id>` tokens. The profile is the weighted sum of the purchase vectors plus the preference vector. It catches exact names (artist, "Teatro Colón", the organizer) that embeddings blur, and it keeps working when the model is down.
- **Popularity:** valid tickets sold in the last 90 days. Only events with at least one ticket enter this ranking. It is the only signal for a new customer and it breaks near-ties.

**History weight.** The latest 50 purchased events count, each with weight `(1 + ln tickets) * 0.5 ^ (age_days / 90)`, a 90-day half-life.

### Weighted Reciprocal Rank Fusion, then MMR

The rankings are fused by rank, not by raw score, because cosines from different spaces cannot be compared without calibration:

`score(e) = sum over rankings s of w_s / (60 + rank_s(e))`

with `w_dense = 1.0`, `w_lexical = 0.7` and `w_popularity = 0.3`. Only the rankings that exist take part.

The top 30 fused items go through Maximal Marginal Relevance with `λ = 0.7`. Similarity is the dense cosine when available, otherwise the lexical one. Ties are broken by earlier start, then by event id.

The weights, `λ` and the half-life are starting values. Tuning them changes no spec.

### Cold start and degraded modes

- No history and no preferences: popularity only, with `strategy = popularity`. With no sales either: earliest start.
- Embedding provider down, timed out or `disabled`: the dense ranking is left out and the response says so (`signals.semantic` is `unavailable` or `disabled`, `degraded = true`). Lexical and popularity still rank.
- Ticketing signals unavailable: the history and popularity signals are marked `unavailable`.
- Events catalog unavailable with no cached copy: the service answers 503 and invents no events.

### Reasons

Each picked item carries reasons, in this order, with at least one:
1. `same_venue` or `same_organizer` (a special token matched a purchase);
2. `similar_to_purchase` (the nearest purchased event by the item's strongest signal, with its name);
3. `matches_preferences` (with up to three shared terms);
4. `popular` (the item is in the popularity ranking);
5. `starting_soon` (only when none of the others applies).

### Embeddings through a provider port

`EmbeddingPort.embed(texts, kind) -> list[vector]`, where `kind` is `document` or `query`. Two adapters:

- **`openai-compatible`:** `POST {base_url}/embeddings` over httpx, with no vendor SDK. It is meant for Ollama (`http://h5-ollama:11434/v1`) and OpenAI (`https://api.openai.com/v1`, with an API key); the OpenAI case has never been run. The store is `vector(768)` and the adapter sends no `dimensions`, so a provider must return 768-dimensional vectors or the semantic signal is always `unavailable`. Another provider is another adapter, or its own compatible endpoint, with no change to the use case.
- **`disabled`:** always unavailable. CI uses it, and so does any environment without a model.

Each request has a 3 s timeout and at most 64 texts. A failure makes the semantic signal `unavailable` for that request; nothing is retried in the request path.

**Default model: `embeddinggemma:300m` on Ollama.** It is a dedicated multilingual embedding model of 768 dimensions, small enough for CPU. `gemma4:e4b` is a generative model and is not trained to produce similarity vectors. Requests use EmbeddingGemma's task prompts: `title: {name} | text: {venue}. {description}` for documents and `task: search result | query: {text}` for preference queries. The model id is configuration. The spike of task 2.1 (2026-12-13, synthetic Spanish data, details in `spike-embeddings.md` of the evidence folder) measured `embeddinggemma:300m` with these prompts: 768 dimensions, and for each of three queries the related events scored above every unrelated one (cosine margins +0.236, +0.266, +0.115), on CPU and on an RTX 2070; warm latency was about 0.3 s per text on both, and a cold GPU start took 26 s, longer than the 3 s adapter timeout. The alternative `embeddinggemma-2:270m` could not be run on that machine (it needs the MLX runtime) and has 512 dimensions, so it would need a schema change, not only configuration. The sample is small and synthetic; it validates the pipeline, not real-world quality.

### Vectors in pgvector, keyed by content

Table `event_embeddings(event_id, model, content_sha256, dims, embedding vector, created_at)`, primary key `(event_id, model, content_sha256)`. The migration runs `CREATE EXTENSION IF NOT EXISTS vector`; the database image is `pgvector/pgvector:pg16`.
- Missing vectors for candidates and purchased events are embedded in one batch and inserted with `ON CONFLICT DO NOTHING`.
- A changed description or a new model produces a new key, so stale vectors are never read.
- The dense ranking is computed in SQL (`1 - (embedding <=> :q)`) over the candidate keys. The vectors of every candidate (up to 500) are loaded per request, because the MMR pool (the top 30 by fused score) is known only after fusion.
- With hundreds of events an exact scan is enough. An HNSW index is Stage III scaling work.
- `python -m recommendations_service.reindex` embeds the whole catalog, so the first demo request does not pay the embedding cost.

### Privacy: OpenAI versus local Ollama

Only the event text and the preference text are sent to the provider. Never ids, usernames, tokens or purchase records.

- **Local Ollama (default):** nothing leaves the machine.
- **OpenAI (opt-in):** the event text, which is public, and the customer's free-text preference, which is personal, go to a third party, and an API key is required. The retention and training terms are the provider's and have not been assessed here. Enabling it is a deliberate configuration choice, not the default, and it must not be used for real customer data without that review. The key is configuration, never committed and never logged.
- **CI and tests:** the `disabled` adapter and fixed vectors; CI never contacts a provider.

Event descriptions are written by owners. In this design they reach only the embedding endpoint as data to be embedded, never a prompt that follows instructions.

## Alternatives considered

- **A weighted sum of normalized scores:** fragile across score distributions.
- **LLM reranking:** seconds per request, a provider cost, and owner-written descriptions would reach a prompt.
- **Collaborative filtering or a trained model:** too few customers and orders.
- **Event categories:** they would need an Events schema change. They move to Stage III.
- **LiteLLM or LangChain:** heavy dependencies, which `AGENTS.md` asks to justify, for two HTTP calls.
- **`bge-m3`:** it would need a new 1.2 GB download.
- **OpenAI as the default:** it needs a key and sends data off the machine.
- **Float arrays and NumPy for vectors:** no extension, but the ranking would not be SQL.
- **Redis vector search:** it mixes an evictable cache with a durable index.
- **A vector database (Qdrant, Chroma):** another service for no benefit at this size.

## Consequences

- Recommendations take milliseconds when warm and each item is explainable from event data, purchases and preferences.
- Quality on synthetic demo data validates the pipeline, not real-world quality. The evidence says so.
- Ticketing must expose two read-only private routes for purchase signals, off by default, behind a service credential and `no-store`.
- Ollama is optional and local only. Machines without a GPU can use the CPU overlay.

## Rollback

Set the embedding provider to `disabled` (`EMBEDDING_PROVIDER=disabled`): the service keeps ranking with the lexical and popularity signals. A cached list that is a HIT can still report `semantic: ok` for up to 120 s (the list TTL) after the switch, because the fingerprint does not include the provider state; a MISS reports `disabled` at once. Turning off the Ticketing signals flag degrades history and popularity. Legacy is untouched.

## Verification

Each decision maps to a scenario in the `event-recommendations` and `customer-preferences` specs (main specs in `openspec/specs/`; deltas in the archived change, `openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/specs/`). Results are recorded in `docs/evidencias/2026-12-12-stage-ii-recommendations-cache/`.
