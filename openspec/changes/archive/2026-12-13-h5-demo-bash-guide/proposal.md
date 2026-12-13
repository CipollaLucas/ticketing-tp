# Proposal

## Why

The assignment's technical challenge asks for a microservices architecture: service boundaries, communication between services, partial failures, eventual consistency and independent deployment. The repository's default `docker compose up` starts the Legacy monolith. The three microservices (H5) only run through a disposable composition, which the README documents in PowerShell only. Team members on Linux or macOS have no tested recipe to run it, and there is no script that shows each aspect of the challenge live. The Stage I demo is on 2026-12-04.

## What Changes

- Add `docs/H5-DEMO-GUIA.md` (Spanish, like the other team guides). It covers:
  - the bash/zsh recipe to start the H5 composition: disposable secrets, build, databases, migrations, seeds, services and Gateway;
  - React on port 5174 against the Gateway, so the Legacy stack on 5173 can keep running;
  - the seeded accounts;
  - a demo script that maps each aspect of the challenge to a command or a screen, with the result observed in a rehearsal;
  - known gaps, stated plainly: no asynchronous messaging, and the HTML 504 from the Gateway during an Events outage;
  - teardown and troubleshooting.
- Link the guide from the README's "Ejecutar H5 como UAT descartable" section and from `docs/ETAPA-I-DEMO-GUIA.md`.
- Add a row for this change to `docs/BITACORA.md`.
- Record the evidence of following the guide verbatim under `docs/evidencias/2026-12-04-h5-demo-bash-guide/`.

No code, Compose file, CI job or runtime behavior changes.

## Capabilities

### New Capabilities

None. This change documents how to run and present existing behavior. It does not change what the system does, so it has no spec delta and sets `skip_specs: true`.

### Modified Capabilities

None.

## Impact

- Documentation only: a new guide, two links and a BITACORA row.
- Operators use the existing Compose files (`docker-compose.h3-contract.yml`, `docker-compose.h4-live.yml`, `docker-compose.h5-gateway-preview.yml`) and Vite's existing `VITE_API_PROXY_TARGET`.
- The guide keeps production cutover NO-GO and does not add flags, ports or services.

## Rollback plan

Revert the pull request. Nothing else depends on the guide: no code, configuration or CI job reads it. A running H5 stack started from the guide is stopped with the guide's teardown command, which removes only the disposable `h5-gateway-uat` project and its in-memory databases.
