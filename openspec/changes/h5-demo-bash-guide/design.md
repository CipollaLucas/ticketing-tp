# Design

## Context

See proposal.md for the motivation. Constraints that shape the guide:

- The three H5 Compose files require `H3_INTERNAL_TOKEN`, `H4_SALES_TOKEN` and `H3_TEST_PASSWORD` on every `docker compose` call (`${VAR:?...}`), including `stop`, `start` and `down`. The services authenticate each other with the two tokens, so a container recreated with different values breaks the calls between services.
- The Gateway binds `127.0.0.1:8091`, which is fixed in `docker-compose.h5-gateway-preview.yml`. Only one H5 stack can run at a time.
- The H5 databases use `tmpfs`. Restarting or removing a database container erases its data. Restarting an application container keeps the data.
- Vite reads `VITE_API_PROXY_TARGET` (`frontend/vite.config.ts`). The local Legacy stack usually holds port 5173.
- CI's `h5-gateway-stage-i` job runs the same steps on Ubuntu with bash. It is the reference for the build, migration and seed order.
- `main` cannot build the services today. `opentelemetry-api` 1.46.0 (2026-12-04) breaks FastAPI 0.165.1 on every request, and only #110 pins it below 1.46. An attempt to follow the guide on `main` built Events with 1.46.0, so the guide is verified on #110's code.

## Goals / Non-Goals

**Goals:**
- A bash/zsh recipe that a team member can copy block by block and that was run verbatim before merging.
- A demo script whose commands and expected results were observed in a rehearsal, not inferred.

**Non-Goals:**
- Changing Compose files, ports, scripts or CI. For example, making the Gateway port configurable is out of scope.
- Replacing the README's PowerShell recipe.
- Proving behavior that the H5 tests do not already cover.
- Testing on macOS: the commands are POSIX-shell compatible, but only Linux is verified.

## Decisions

**D1. A separate guide, linked from the README.** `docs/H5-DEMO-GUIA.md` holds the recipe and the demo script. The README's H5 section and `docs/ETAPA-I-DEMO-GUIA.md` link to it. *Alternative:* a second code block in the README. That would duplicate the recipe in two places that can drift apart, and the README cannot hold a demo script without growing much longer.

**D2. Secrets in `~/.h5-demo.env`, created once.** The recipe writes the three random values with `umask 077`, only if the file does not exist, and every later block starts with `source ~/.h5-demo.env`. *Alternatives:*
- `export` in the current shell: the values are lost when the terminal closes, so a later `down` or `stop` fails, and regenerating them breaks the services' authentication.
- A file inside the repository: it could be committed by mistake.

**D3. React on port 5174 with `--strictPort`.** The Legacy stack can stay up on 5173, and Vite fails loudly instead of silently picking another port. *Alternative:* stop the Legacy frontend. That disturbs the other modality and requires an extra step.

**D4. One Compose project name, `h5-gateway-uat`.** It is the README's name, so the README's teardown also works. It matches the `h5-[a-z0-9-]+` pattern that the H5 scripts require.

**D5. The demo script maps the five aspects of the challenge as the system supports them, and says where support is missing.**

| Aspect | Shown with |
| --- | --- |
| Service boundaries | `docker compose ps`: three services, three databases and the Gateway |
| Communication | Synchronous HTTP between services, with one `X-Request-ID` per request. The guide states that there is no asynchronous messaging (ADR-0005: proposed, not implemented). |
| Partial failures | Stop Events. Ticketing answers 503 and writes nothing, and the Gateway answers 504 for the catalog (a known deviation). Start Events again. |
| Eventual consistency | The recoverable publication protocol and its CI evidence (lost ACK, replay). Not shown live: forcing a lost ACK needs the H4 fault overlay. |
| Independent deployment | Recreate only Ticketing with `--force-recreate`. Events keeps answering and the data stays. |

*Alternative:* claim asynchronous communication through the publication coordination. That would overstate the implementation.

**D6. Independent deployment uses `--force-recreate`.** `up -d --build` does not recreate a container whose image and configuration did not change, so the step would show nothing. If NGINX keeps a stale upstream address (502), recreating only the Gateway fixes it, as CI does after restarts.

**D7. The branch is stacked on #110 (`chore/stage-i-openspec-closure`), and the PR targets `main`.** Without #110's `opentelemetry-api` pin, the services built from `main` fail every request, so neither the guide's rehearsal nor the PR's CI can pass on `main` alone. The PR targets `main` because CI only runs for PRs to `main`, as in #115; until #110 merges, its diff includes #110's commits. *Alternative:* base on `main` and wait for #110 to merge before verifying. That would leave the guide unverified for today's demo.
- The README hunk (H5 section) does not overlap #110's or #115's hunks.
- `docs/ETAPA-I-DEMO-GUIA.md` gets a line near its top, away from #110's hunk.
- The BITACORA row appends at the end of #110's table, as #115 also does. Whichever of this PR and #115 merges later resolves that one-line conflict.

### Partial-failure step

```mermaid
sequenceDiagram
    participant B as Browser (React :5174)
    participant G as NGINX Gateway :8091
    participant T as Ticketing
    participant E as Events (stopped)
    B->>G: GET /api/v1/events/{id}/inventory
    G->>T: same request, same X-Request-ID
    T-xE: is the event published?
    T-->>G: 503 Events unavailable (no read, no write)
    G-->>B: 503
    B->>G: GET /api/v1/events
    G-xE: upstream unreachable
    G-->>B: 504 (HTML, known deviation)
```

## Risks / Trade-offs

- [The guide drifts from the Compose files or CI] → Each block is copied from CI's `h5-gateway-stage-i` job and run verbatim; the run is recorded as evidence. A later change to the Compose files must update the guide.
- [Docker runs out of disk during the build] → The guide lists the disk space needed and how to check it, and recommends `docker builder prune` rather than pruning volumes.
- [Someone restarts a database container during the demo and loses the data] → The guide warns about `tmpfs` and lists the commands that are safe.
- [`~/.h5-demo.env` holds secrets] → They are disposable values for a loopback-only stack. The file is created with mode 600, and the guide says to delete it after teardown.

## Migration Plan

None: documentation only. Rollback: revert the pull request (see proposal.md).
