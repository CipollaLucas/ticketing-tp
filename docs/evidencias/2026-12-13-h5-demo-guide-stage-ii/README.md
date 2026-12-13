# Evidence: H5 demo guide adapted to Stage II and run verbatim (2026-12-13)

Change: `stage-ii-recommendations-cache`, task 11.8. Guide: [`docs/H5-DEMO-GUIA.md`](../../H5-DEMO-GUIA.md). The first run of the guide, before Stage II, is in [`2026-12-04-h5-demo-bash-guide`](../2026-12-04-h5-demo-bash-guide/README.md).

## Why the guide had to change

#116 added the guide, and it was merged after this branch was written. Rebasing this branch on `main` put the two together, and the guide stopped working with this change:

- Every Compose command on the H5 stack needs `H5_SIGNALS_TOKEN` (`${H5_SIGNALS_TOKEN:?...}` in `docker-compose.h5-gateway-preview.yml`), and the guide's `~/.h5-demo.env` did not have it.
- The guide neither built nor started `h5-recommendations`, `h5-recommendations-db` or `h5-redis`, and the Gateway now waits for `h5-recommendations` to be healthy.

Changes to the guide:

- Step 1 writes the fourth secret in a new file, and adds it to a file created before Stage II without touching the other values.
- Step 3 builds and starts the new services.
- The smoke counts were updated: 8 `PASS` lines, and 9 correlation lines since #115.
- 5.2 now lists ten containers.
- 5.3 follows the last accepted purchase (`status=201`). Since #115, the smoke's last `POST /api/v1/orders` is a revoked-token 401, so the old `grep` followed that request when no purchase had been made after the smoke. The paragraph now lists Events as the fourth log.
- 5.4 explains when the catalog answers 200 `STALE` from the Gateway cache instead of 504.
- A new troubleshooting row covers the missing secret.

## How the guide was run

- **Machine:** Linux (kernel 6.8), Docker Compose v2, Node 22.22, zsh and bash. Disk before the build: 17 GB free on `/home`.
- **Code:** `feat/stage-ii-recommendations-cache` at `bb59c6c` (rebased on `main` with #115 and #116), plus the guide edits of this task, in a separate worktree. The images were built from it.
- **Method:** the same as the first run. [`build_runs.py`](build_runs.py) extracts every `bash` block of the guide, in order, and runs it unchanged in one shell session. Each block is printed before its output. Only Docker's build progress lines were removed from the logs.
- **Secrets:** the runs used the existing `~/.h5-demo.env`, which already had `H5_SIGNALS_TOKEN`. Its checksum was the same before and after both runs. The new-file path and the pre-Stage II path of step 1 were checked separately in a throwaway `HOME` ([`secrets-check.log`](secrets-check.log)). No file in this folder contains any of the five secret values: each value was searched for byte by byte, with 0 hits.
- **Deviations** (in the bash run only, all marked `not a guide step` in the log):
  - The Vite line of step 4 ran in the background (`&`) so the run could continue. At the end, this run's Vite was stopped.
  - The Chromium UAT now also covers Stage II and needs the demo data, so the Stage II seed ([`ETAPA-II-DEMO-GUIA.md`](../../ETAPA-II-DEMO-GUIA.md), 5.1) ran before it. The UAT script ran unchanged, with `H5_UAT_BASE=http://127.0.0.1:5174`, in Playwright 1.62 on Python 3.12, in a throwaway virtualenv.
  - The 5.1 steps in React (create, publish, buy, change a role) were not clicked by hand. The smoke covers them in both runs, and the UAT covers them in Chromium in the bash run.

| Run | Steps | Result |
| --- | --- | --- |
| [`zsh-run.log`](zsh-run.log) | Requirements, 1, 2, 3, smoke and correlation, 5.1 (register), 5.2 to 5.5, 6 (teardown) | All blocks ran, exit 0. Smoke: 8 PASS. Correlation: 9 PASS. |
| [`bash-run.log`](bash-run.log) | The same setup on a fresh stack, then 4 (React on 5174), the seed, the Chromium UAT, 5.1 (register), 5.2 to 5.5 and 6 (teardown) | All blocks ran, exit 0. React and the catalog through Vite: 200. Seed: 7 users, 24 events, 10 purchases. UAT: exit 0, every line `PASS`, plus one `INFO` (the ETag revalidation on a remount is not observable under StrictMode, as in task 8.4). Screenshots: [`h5-browser/`](h5-browser/). |
| [`secrets-check.log`](secrets-check.log) | The step 1 block, run twice, in zsh and bash, with no file and with a three-variable file | Four variables, each once, mode 600. The pre-existing values are unchanged. |

An earlier zsh run (not kept) found the 5.3 problem: it followed the smoke's 401. The first bash run (not kept) stopped at the UAT, because its virtualenv used Python 3.10 and the script needs `datetime.UTC` (3.11 or later). Both runs above are complete reruns on a fresh stack.

## Observed results of the demo steps

Both shells gave the same results.

| Step | Result |
| --- | --- |
| 3 Bring-up | `{"status":"ok","mode":"three-service-preview"}` |
| 5.2 Service boundaries | 10 containers: 4 services, 4 databases and Redis `healthy`, plus the Gateway. The internal route from outside: 404. |
| 5.3 Correlation | The last accepted `POST /api/v1/orders` has one ID in four logs: the Gateway (`request_time`), Ticketing (`duration_ms`), Identity (`/api/v1/internal/auth/introspect`) and Events (`GET /api/v1/events/{id}`). |
| 5.4 Events stopped | Catalog: 504 in 2.0 s (that page was not in the Gateway cache). Stock: 503. Purchase: `503 Service Unavailable`, `"Events unavailable"`. The ticket count did not change. |
| 5.4 Events back | Same key: `201` with `idempotent-replayed: false`, then `200` with `idempotent-replayed: true`. One more ticket, not two. |
| 5.5 Only Ticketing recreated | Catalog (Events): 200. The stock and the ticket count did not change. |

The 200 `STALE` answer that 5.4 describes for a cached catalog page was not triggered in these runs. It is verified in [`ETAPA-II-DEMO-GUIA.md`](../../ETAPA-II-DEMO-GUIA.md) 8.3 and in the Stage II evidence.

macOS was not tested.
