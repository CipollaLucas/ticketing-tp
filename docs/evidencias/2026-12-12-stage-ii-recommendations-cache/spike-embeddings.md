# 2.1 - Embedding spike with a real Ollama (`embeddinggemma`)

Date: 2026-12-13. Branch `feat/stage-ii-recommendations-cache`. Compose project `h5-gateway-uat`. Synthetic data only
(the 24-event demo dataset of [7.3](7.3-demo-seed.md); nothing real).

**Result in one paragraph.** `embeddinggemma:300m` (768 dimensions) separates related from unrelated texts clearly in
Spanish: for each of three queries the related events rank above every unrelated event, with a cosine margin of
+0.236, +0.266 and +0.115. It runs on CPU (cold first call 1.7 s, warm 0.3 s per text) and on the RTX 2070 (warm
0.3 s per text, but a 26 s cold start). The default stays `embeddinggemma:300m`. Two findings differ from what the
task text assumed (details below): the image `ollama/ollama:0.40.5` (the original pin) cannot serve `embeddinggemma:300m`
from the shared `ollama` volume (it reports the model as not found), so the spike ran on `ollama/ollama:0.32.5` on the same
volume, which is now the overlay's default (`${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}`); and `embeddinggemma-2:270m` was
attempted but could not be run on this machine (it needs the MLX runtime, which the Linux images do not ship) and has 512
dimensions, not 768, so it is not a drop-in.

## Authorization and what was mounted

The user approved one thing: mounting the existing `ollama` Docker volume **read-only**. Nothing was pulled,
downloaded, written to the volume, pruned or deleted. The mount was checked on the running container:

```
$ docker inspect h5-gateway-uat-h5-ollama-1 --format '{{.Config.Image}} {{range .Mounts}}{{.Name}} rw={{.RW}}{{end}}'
ollama/ollama:0.32.5 ollama rw=false
```

The only write attempt Ollama made was a cache snapshot, refused by the read-only mount and logged as a warning
(`failed to persist model recommendations snapshot ... read-only file system`); it did not affect serving.
The read-only mount therefore **works** (the stop-and-ask rule of the task did not trigger).

## Setup (commands)

The three H5 files plus the Ollama overlay, as in section 10 of the guide, with the secrets generated inside one
process (never written to a file or printed). `OLLAMA_NOPRUNE=1` comes from the overlay.

```
export H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro
F=(-f docker-compose.h3-contract.yml -f docker-compose.h4-live.yml -f docker-compose.h5-gateway-preview.yml -f docker-compose.h5-ollama.yml)
dc up -d --no-deps --wait h5-ollama          # image ollama/ollama:0.40.5, the overlay's original pin (CPU)
dc exec -T h5-ollama ollama list             # 17 models listed; embeddinggemma:300m is NOT among them
```

`ollama list` with the pinned 0.40.5 lists `nomic-embed-text`, `embeddinggemma-2:270m` and 15 other models, but not
`embeddinggemma:300m`, and the log says why:

```
level=WARN source=manifest.go:1753 msg="bad manifest" name=registry.ollama.ai/library/embeddinggemma:300m
  error="lstat /root/.ollama/models/blobs/sha256-34270d0f7eaa48eec3a71be21b61d66773f765e5d89f6f669d6921b83ace8489: no such file or directory"
```

The manifest file and its three layer blobs are present in the volume (`present` for each digest; the model blob is
621867104 bytes), `ollama show embeddinggemma:300m` prints `gemma3`, `307.58M`, `embedding length 768`, but the
embedding call fails (HTTP 404 and 500, from the pinned 0.40.5 on CPU):

```
POST /v1/embeddings model=embeddinggemma:300m    -> 404 {"error":{"message":"model 'embeddinggemma:300m' not found","type":"not_found_error",...}}
POST /v1/embeddings model=embeddinggemma-2:270m  -> 500 {"error":{"message":"MLX runtime is not available: failed to load MLX dynamic library (searched: [/usr/lib/ollama /build/lib/ollama ...])","type":"api_error",...}}
POST /v1/embeddings model=nomic-embed-text       -> 200, 768 dimensions (not used further: it needs other task prompts)
```

The local image `ollama/ollama:0.32.5` mounts the same volume read-only and lists and serves the model
(`embeddinggemma:300m  85462619ee72  621 MB`). The spike ran before the overlay was fixed, so the image was
swapped through a Compose override file kept **outside the repo** (`ollama-0325.yml`, only `image: ollama/ollama:0.32.5`),
as one more `-f` after the overlay. Everything below ran on 0.32.5. The overlay was changed afterwards to use that
version by default, and the live stack was run again without any override (see `7.1-7.2-compose.md`).

```
F=(... -f docker-compose.h5-ollama.yml -f <scratchpad>/ollama-0325.yml)                                  # CPU
F=(... -f docker-compose.h5-ollama.yml -f docker-compose.h5-ollama-gpu.yml -f <scratchpad>/ollama-0325.yml)  # GPU
dc up -d --no-deps --wait h5-ollama          # recreated for each run, so the first call is a cold one
docker run --rm --network h5-gateway-uat_default -v <scratchpad>:/spike:ro -e PYTHONPATH=/app \
  --entrypoint python h5-gateway-uat-h5-recommendations /spike/spike.py http://h5-ollama:11434/v1 embeddinggemma:300m 20
```

The script runs in the Recommendations image so that it uses the service's own `document_text`, `apply_prompt` and
the demo dataset; it lives outside the repo and is a throwaway. GPU: `docker info` lists the `nvidia` runtime, the
GPU overlay started, and Ollama logged `library=CUDA ... name=CUDA0 description="NVIDIA GeForce RTX 2070"`, with
`ollama ps` showing `100% GPU` (the CPU run logged `library=cpu`).

## What the adapter sends (reused, not re-invented)

`OpenAICompatibleEmbedding` posts `{"model": ..., "input": [...]}` to `{base_url}/embeddings`, and
`domain/embedding.py` builds the texts: a document is `"title: " + "{name} | text: {venue}. {description}"`, a query is
`"task: search result | query: " + text` (EmbeddingGemma's retrieval prompts). The script calls the same two functions,
so the spike used exactly the adapter's prompt format.

## Script body (throwaway, outside the repo)

```python
KEYS = {  # event key -> theme (ground truth for "related")
    "jazz-cuarteto": "jazz", "jazz-bossa-trio": "jazz",
    "standup-sin-filtro": "humor", "standup-festival-humor": "humor",
    "teatro-drama-tren": "teatro", "teatro-experimental-espejos": "teatro",
    "futbol-clasico-barrio": "futbol", "futbol-ascenso": "futbol",
    "tango-milonga": "tango", "tech-conferencia-software": "tech",
}
docs = [apply_prompt(DOCUMENT, document_text(e.name, e.venue, e.description)) for e in events]
QUERIES = {"jazz": "jazz en vivo con saxo y piano",
           "humor": "comedia y stand-up, quiero reírme",
           "jazz_hard": "música improvisada con instrumentos de viento"}   # no theme word at all
queries = {k: apply_prompt(QUERY, v) for k, v in QUERIES.items()}

def embed(client, texts):            # POST {base}/embeddings, returns (matrix, milliseconds)
    ...
_, cold = embed(c, [docs[0]])                                        # first call after the container started
single = [embed(c, [docs[i % 10]])[1] for i in range(warm_runs)]     # 20 warm single-text calls
batch  = [embed(c, docs)[1] for _ in range(10)]                      # 10 warm calls of the 10 documents
D, _ = embed(c, docs); Q, _ = embed(c, list(queries.values()))
cos = lambda a, b: a @ b / (norm(a) * norm(b))                       # then rank events per query, and compare pairs
```

## Results

### Dimension

`embeddinggemma:300m` returns **768** values per text (`dims=768` in the `/v1/embeddings` response and
`embedding length 768` in `ollama show`), which matches the `vector(768)` column and the adapter's `EMBEDDING_DIMENSIONS=768`.
`embeddinggemma-2:270m` reports `embedding length 512` (`ollama show`, architecture `embedding_gemma2`, `nvfp4`,
`requires 0.36.0`). With the store at `vector(768)` the adapter treats a 512-value answer as a wrong dimension count
and reports the semantic signal unavailable; using that model would need a new migration (`vector(512)`) and
`EMBEDDING_DIMENSIONS=512`, i.e. a code and schema change, not only configuration. It also could not be run here
(see the failures above: both 0.40.5 and 0.32.5 answer that the MLX dynamic library is not available), so no
cosine or latency number exists for it.

### Latency (milliseconds, `embeddinggemma:300m`, Ollama 0.32.5, one run per configuration)

| Hardware | Cold first call (single text, model load) | Warm, one text: median (min-max), n=20 | Warm, 10 texts in one request: median (min-max), n=10 |
| --- | --- | --- | --- |
| CPU (24 cores) | 1687 | 308.0 (277.6-345.5) | 577.1 (525.6-600.3) |
| GPU (RTX 2070, 100% GPU) | 26207 | 299.5 (250.9-383.0) | 444.3 (423.4-466.7) |

- Warm single-text latency is about the same on CPU and GPU (about 0.3 s; where the time goes was not investigated); the
  GPU helps only the batch (about 23% less).
- The GPU cold start (CUDA initialisation plus loading the model) took 26.2 s, far above the adapter's 3 s timeout:
  the first request to a cold GPU Ollama would exceed that timeout (the adapter reports it unavailable and the list is degraded, not an error; not exercised). CPU's 1.7 s cold
  start fits. The `reindex` warm-up (guide section 5.2) is therefore worth doing first, and the overlay should not
  be assumed ready just because the container is healthy.
- One run per configuration on a shared desktop machine: the figures show the order of magnitude, not a benchmark.

### Ranking: do related texts score above unrelated ones?

Related means the same theme (jazz, humor, theatre, football). Cosine similarity of the query to each of the 10
events (CPU run; the GPU run differs by at most 0.0006 per number, and the order is identical):

```
query "jazz en vivo con saxo y piano" (related: jazz)
  0.5958 * jazz-cuarteto          0.2380   standup-sin-filtro      0.1298   teatro-drama-tren
  0.5713 * jazz-bossa-trio        0.2150   standup-festival-humor  0.1223   teatro-experimental-espejos
  0.3353   tango-milonga          0.1490   tech-conferencia-sw     0.1010   futbol-clasico-barrio
                                                                    0.0832   futbol-ascenso
  related min 0.5713, unrelated max 0.3353, margin +0.2360

query "comedia y stand-up, quiero reírme" (related: humor)
  0.5179 * standup-sin-filtro     0.2511   jazz-bossa-trio         0.1669   teatro-experimental-espejos
  0.5169 * standup-festival-humor 0.2079   jazz-cuarteto           0.1531   tech-conferencia-sw
                                  0.1913   tango-milonga           0.1266   futbol-ascenso ... 0.0991 teatro-drama-tren
  related min 0.5169, unrelated max 0.2511, margin +0.2658

query "música improvisada con instrumentos de viento" (related: jazz; no word of the theme in the query)
  0.3495 * jazz-cuarteto          0.2143   tango-milonga           0.1613   teatro-experimental-espejos ... 0.0355 tech-conferencia-sw
  0.3291 * jazz-bossa-trio
  related min 0.3291, unrelated max 0.2143, margin +0.1148
```

In all three the related events are the top two, above every unrelated event. Between events (document vs document):

```
related pairs   (n=4): 0.6759 standup/standup, 0.6104 futbol/futbol, 0.5900 jazz/jazz, 0.5237 teatro/teatro   mean 0.6000
unrelated pairs (n=41): mean 0.3448, min 0.2421, max 0.6100 (jazz-cuarteto / tango-milonga)
every related pair above the MEAN unrelated pair: True
every related pair above the MAX unrelated pair:  False
```

Honest reading: the pairwise separation is clear on average (0.600 against 0.345) but not absolute: the jazz quartet
and the tango milonga are as close as two football matches (0.6097 against 0.6104) because both are live concerts in
the same venue (Sala Los Cedros), which the document text includes. Query-to-event ranking, which is what the service
uses for preferences, was correct in all three cases.

Limits of this evidence: 10 synthetic texts, 3 queries, one language; the demo descriptions repeat theme phrases
("Concierto de jazz en vivo con saxo, piano e improvisación"), which makes the task easier than real catalogues.
It shows that the model and the adapter's prompts work, not how good real recommendations are. The hit-rate@5
evaluation (task 10.1) is still not done (done later, see [10.1-evaluation.md](10.1-evaluation.md)).

## Choice

**Keep `embeddinggemma:300m` as the default** (`EMBEDDING_MODEL=embeddinggemma:300m`, 768 dimensions): it works, it
fits the schema and it ranks the related events first. `embeddinggemma-2:270m` is not recommended: it did not run
here and has 512 dimensions.

## What was decided afterwards

1. **The image pin was fixed in this change.** `docker-compose.h5-ollama.yml` now has
   `image: ${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}` (0.32.5 is the version verified against the shared volume; 0.40.5 could not read its
   model manifests). Teammates using their own volume and a pull use the same default; `H5_OLLAMA_IMAGE` overrides it. With the repository
   files only, `reindex` then embedded 24 of 24 events and the semantic smoke passed (`7.1-7.2-compose.md`, `7.4-smoke.md`).
2. **Task 2.1** was amended to what happened: `embeddinggemma-2:270m` was attempted and is not runnable here (MLX runtime missing; 512
   dimensions, not a drop-in), and `embeddinggemma:300m` was measured on CPU and GPU. Caveats: synthetic data, a small sample (10 texts,
   3 queries), and a GPU cold start of 26 s, above the adapter's 3 s timeout.

## Appendix: raw output of the two runs (`embeddinggemma:300m`, Ollama 0.32.5)

CPU run:

```text
### CPU, ollama 0.32.5, embeddinggemma:300m
model=embeddinggemma:300m dims=768
latency_ms cold_first_call=1687 warm_single median=308.0 min=277.6 max=345.5 (n=20); warm_batch_of_10 median=577.1 min=525.6 max=600.3 (n=10)

== query vs event (cosine), ranked
query "jazz en vivo con saxo y piano" (related theme: jazz)
  0.5958 * jazz-cuarteto
  0.5713 * jazz-bossa-trio
  0.3353   tango-milonga
  0.2380   standup-sin-filtro
  0.2150   standup-festival-humor
  0.1490   tech-conferencia-software
  0.1298   teatro-drama-tren
  0.1223   teatro-experimental-espejos
  0.1010   futbol-clasico-barrio
  0.0832   futbol-ascenso
  related min=0.5713 unrelated max=0.3353 margin=+0.2360 related_above_all_unrelated=True
query "comedia y stand-up, quiero reírme" (related theme: humor)
  0.5179 * standup-sin-filtro
  0.5169 * standup-festival-humor
  0.2511   jazz-bossa-trio
  0.2079   jazz-cuarteto
  0.1913   tango-milonga
  0.1669   teatro-experimental-espejos
  0.1531   tech-conferencia-software
  0.1266   futbol-ascenso
  0.1230   futbol-clasico-barrio
  0.0991   teatro-drama-tren
  related min=0.5169 unrelated max=0.2511 margin=+0.2658 related_above_all_unrelated=True
query "música improvisada con instrumentos de viento" (related theme: jazz)
  0.3495 * jazz-cuarteto
  0.3291 * jazz-bossa-trio
  0.2143   tango-milonga
  0.1613   teatro-experimental-espejos
  0.1455   standup-sin-filtro
  0.1126   standup-festival-humor
  0.1018   teatro-drama-tren
  0.0717   futbol-ascenso
  0.0628   futbol-clasico-barrio
  0.0355   tech-conferencia-software
  related min=0.3291 unrelated max=0.2143 margin=+0.1148 related_above_all_unrelated=True

== event vs event
  related   0.6759 standup-sin-filtro / standup-festival-humor
  related   0.6104 futbol-clasico-barrio / futbol-ascenso
  related   0.5900 jazz-cuarteto / jazz-bossa-trio
  related   0.5237 teatro-drama-tren / teatro-experimental-espejos
  unrelated pairs: n=41 mean=0.3448 max=0.6100 (jazz-cuarteto / tango-milonga) min=0.2421
  related pairs:   n=4 mean=0.6000 min=0.5237
  every related pair above the mean unrelated pair: True
  every related pair above the max unrelated pair:  False
```

GPU run (Compose progress lines dropped; the closing `ollama ps` and `nvidia-smi` lines belong to this run):

```text
ollama version is 0.32.5
ollama/ollama:0.32.5 ollama rw=false
h5-ollama-1  | time=2026-12-13T15:34:36.925Z level=INFO source=types.go:32 msg="inference compute" id=0 filter_id=0 library=CUDA compute=7.5 name=CUDA0 description="NVIDIA GeForce RTX 2070" libdirs=ollama,cuda_v13 driver=13.3 pci_id=0000:08:00.0 type=discrete total="7.6 GiB" available="6.9 GiB"
### GPU, ollama 0.32.5, embeddinggemma:300m
model=embeddinggemma:300m dims=768
latency_ms cold_first_call=26207 warm_single median=299.5 min=250.9 max=383.0 (n=20); warm_batch_of_10 median=444.3 min=423.4 max=466.7 (n=10)

== query vs event (cosine), ranked
query "jazz en vivo con saxo y piano" (related theme: jazz)
  0.5960 * jazz-cuarteto
  0.5714 * jazz-bossa-trio
  0.3351   tango-milonga
  0.2377   standup-sin-filtro
  0.2148   standup-festival-humor
  0.1489   tech-conferencia-software
  0.1292   teatro-drama-tren
  0.1222   teatro-experimental-espejos
  0.1006   futbol-clasico-barrio
  0.0831   futbol-ascenso
  related min=0.5714 unrelated max=0.3351 margin=+0.2363 related_above_all_unrelated=True
query "comedia y stand-up, quiero reírme" (related theme: humor)
  0.5184 * standup-sin-filtro
  0.5172 * standup-festival-humor
  0.2517   jazz-bossa-trio
  0.2079   jazz-cuarteto
  0.1917   tango-milonga
  0.1672   teatro-experimental-espejos
  0.1532   tech-conferencia-software
  0.1271   futbol-ascenso
  0.1235   futbol-clasico-barrio
  0.0992   teatro-drama-tren
  related min=0.5172 unrelated max=0.2517 margin=+0.2655 related_above_all_unrelated=True
query "música improvisada con instrumentos de viento" (related theme: jazz)
  0.3495 * jazz-cuarteto
  0.3295 * jazz-bossa-trio
  0.2145   tango-milonga
  0.1615   teatro-experimental-espejos
  0.1459   standup-sin-filtro
  0.1131   standup-festival-humor
  0.1016   teatro-drama-tren
  0.0721   futbol-ascenso
  0.0628   futbol-clasico-barrio
  0.0361   tech-conferencia-software
  related min=0.3295 unrelated max=0.2145 margin=+0.1150 related_above_all_unrelated=True

== event vs event
  related   0.6758 standup-sin-filtro / standup-festival-humor
  related   0.6103 futbol-clasico-barrio / futbol-ascenso
  related   0.5900 jazz-cuarteto / jazz-bossa-trio
  related   0.5235 teatro-drama-tren / teatro-experimental-espejos
  unrelated pairs: n=41 mean=0.3447 max=0.6097 (jazz-cuarteto / tango-milonga) min=0.2421
  related pairs:   n=4 mean=0.5999 min=0.5235
  every related pair above the mean unrelated pair: True
  every related pair above the max unrelated pair:  False
NAME                   ID              SIZE      PROCESSOR    CONTEXT    UNTIL              
embeddinggemma:300m    85462619ee72    681 MB    100% GPU     2048       4 minutes from now    
memory.used [MiB]
1490 MiB
```
