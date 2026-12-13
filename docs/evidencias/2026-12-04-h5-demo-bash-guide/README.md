# Evidence: H5 demo guide run verbatim (2026-12-04)

Change: `h5-demo-bash-guide`. Guide: [`docs/H5-DEMO-GUIA.md`](../../H5-DEMO-GUIA.md).

## How the guide was run

- **Machine:** Linux (kernel 6.8), Docker Compose v2, Node 22.22, zsh and bash. The Legacy stack kept running on 5173 and 8000 the whole time.
- **Code:** branch `docs/h5-demo-bash-guide`, stacked on #110 (`ddaa1e1`). The images were built from this branch.
- **Method:** [`build_runs.py`](build_runs.py) extracts every `bash` block of the guide, in order, and runs it unchanged in one shell session. Each block is printed before its output. Only Docker's build progress lines were removed from the logs. Neither log contains the three secrets: they were checked with `grep -F` against `~/.h5-demo.env`.
- **Deviations:**
  - The Vite line of step 4 ran in the background (`&`) so the run could continue.
  - The Chromium UAT ran from a copy of `scripts/h5_react_browser_uat.py` with only `BASE` changed to port 5174 ([`uat-copy.diff`](uat-copy.diff)).

| Run | Steps | Result |
| --- | --- | --- |
| [`zsh-run.log`](zsh-run.log) | Requirements, 1, 2, 3, smoke and correlation, 5.2 to 5.5, 6 (teardown) | All blocks ran. Smoke: 6 PASS; correlation: 5 PASS. |
| [`bash-run.log`](bash-run.log) | The same setup on a fresh stack, then 4 (React on 5174), the Chromium UAT, and 5.2 to 5.5. The stack stayed up. | All blocks ran. React and the catalog through Vite: 200. Chromium UAT: 2 PASS; screenshots in [`h5-browser/`](h5-browser/). |
| [`register-role-check.log`](register-role-check.log) | The 5.1 register block (added after the two full runs), in zsh and bash, then the administrator's role change through the API that "Cambiar rol" calls | Each shell printed a UUID; the role change answered 200. The first bash attempt ran in the same second as zsh, got the same username and 409; the rerun passed. |
| [`troubleshooting-check.log`](troubleshooting-check.log) | The troubleshooting fixes against the running stack | `docker ps --filter publish=8091` lists the Gateway; recreating the Gateway gives health 200 and catalog 200. A shell without the secrets gets Compose's `required variable H3_INTERNAL_TOKEN is missing a value`, and a second Vite on 5174 gets `Port 5174 is already in use`. `docker builder prune` was not run, because it deletes the build cache of every project; only its `--help` was checked. |

`~/.h5-demo.env` was created with mode 600 in the zsh run. The bash run left it unchanged: its checksum was the same before and after.

## Observed results of the demo steps

Both shells gave the same results.

| Step | Result |
| --- | --- |
| 5.2 Service boundaries | 7 containers: 3 services and 3 databases `healthy`, plus the Gateway. Internal route from outside: 404. |
| 5.3 Correlation | The last `POST /api/v1/orders` appears with one ID in the Gateway (`request_time`), Ticketing (`duration_ms`) and Identity (`/api/v1/internal/auth/introspect`). |
| 5.4 Events stopped | Catalog: 504 in 2.0 s. Stock: 503. Purchase: `503 Service Unavailable`, `"Events unavailable"`. The ticket count was unchanged. |
| 5.4 Events back | Same key: `201` with `idempotent-replayed: false`, then `200` with `idempotent-replayed: true`. One more ticket, not two. |
| 5.5 Only Ticketing recreated | Catalog (Events): 200. Stock and ticket count unchanged. |

## An attempt on `main` failed

The first run was on a branch based on `main`. The build of Events installed `opentelemetry-api` 1.46.0, released earlier the same day, which breaks FastAPI 0.165.1 on every request. Only #110 pins it below 1.46. The run was stopped during the build, and the branch was restacked on #110 (design D7). The guide's troubleshooting table covers that symptom.
