# Proposal: stage-i-openspec-closure

## Why

Stage I is due on 2026-12-04, and the assignment lists "changes archivados con specs, design y tasks" as a deliverable. None of the 24 changes merged into `main` has been archived yet: the 10 Stage I changes and the 14 microservices changes (H1–H5).

- `openspec/specs/` is empty.
- 76 tasks are still unchecked.
- Two deltas cannot be archived because of their format.
- CI validates a fixed list of 14 change names, and archiving those changes would break that job.

The professor also shared a reference `openspec/config.yaml` with artifact rules and an archive flow. The project does not declare either one yet.

## What Changes

**Reconcile every unchecked task** in the 24 changes against evidence that can be verified: merged PRs, CI runs, acceptance records and evidence docs.
- A task with evidence is checked and gets a link to that evidence.
- A task without evidence moves to an explicit "Descoped / deferred" list, with a reason and a link. It is never marked as done.

**Prepare the changes for archiving:**
- Fix the delta format of `h5-gateway-stage-i-cutover` and `ticketing-ruff-format`. The requirements move under `## ADDED Requirements` with `### Requirement:` / `#### Scenario:` headings, and their meaning does not change.
- Mark `project-bootstrap` with `skip_specs: true`, because it has no deltas.

**Archive the 24 changes.** This creates 23 main specs under `openspec/specs/`. Each one gets a written `## Purpose`, because the archive step leaves a placeholder that fails strict validation.

**Enforce traceability in CI.** The `openspec` job replaces the per-name validation with two commands:
- `openspec validate --all --strict`
- `openspec validate --archived`, which rejects archived changes that have unchecked tasks.

The stale `feat/ticket-inventory` pull-request trigger is also removed.

**Adopt the professor's guidance in `openspec/config.yaml`:**
- A fuller `context`: stack, architecture, git workflow and a language policy. OpenSpec artifacts are written in English from now on, and existing Spanish artifacts are not translated.
- `rules` for proposal (rollback plan), specs (Given/When/Then) and design (sequence diagrams for complex flows).
- `operations.archive.guidance`, adapted to `AGENTS.md`.

**Keep the documentation consistent:**
- Point the links to `openspec/changes/<name>/` (in `README.md` and five docs) at the archive paths.
- Update stale ADR status lines where an outcome is recorded.
- Complete `docs/BITACORA.md` from 2026-11-25 to this closure.

**Archive this change in its own PR** as the final commit, after review approval and green CI.

**Out of scope:**
- Product code changes. The Legacy HTTP request log that is never emitted is handled in a separate `fix/` change.
- Rewriting historical artifacts to the new rules, and translating Spanish artifacts.
- Consolidating the 23 capabilities by bounded context. This is planned as the first Stage II change.
- Any production cutover, which remains NO-GO.

## Capabilities

### New Capabilities

- `openspec-governance`: how the repository enforces spec-driven traceability. It covers:
  - CI validation of active changes and main specs;
  - completeness of archived changes, with an explicit descoping convention;
  - written purposes for main specs;
  - the project-level OpenSpec rules and archive flow.

### Modified Capabilities

None. No main spec exists before this change. The 23 specs created by archiving carry the historical changes' own requirements unchanged. Only the headings of two deltas are restructured.

## Impact

- **OpenSpec tree:**
  - `openspec/changes/<name>/` moves to `openspec/changes/archive/2026-12-04-<name>/`, for 25 changes (this one included).
  - `openspec/specs/` gains 24 capabilities.
  - `openspec/config.yaml` changes.
- **CI:** the `openspec` job and the `pull_request` trigger in `.github/workflows/ci.yml`. The other 11 jobs are not changed.
- **Docs:**
  - `README.md`, `docs/ADR-0003.md`, `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md`, `docs/H5-OPENSPEC-ARCHIVE-READINESS.md`, `docs/H5-ZONE-CONFIGURATION-PREVIEW.md` and `docs/evidencias/2026-11-23-issue-13-eventos.md`;
  - ADR status lines and `docs/BITACORA.md`;
  - the H5 decision record, where reviewers enter their own decisions.
- **No change to** backend, frontend, services, gateway, migrations, Docker Compose files or runtime behavior.
- **Human gates:**
  - independent approval of this PR;
  - the H5 technical and QA sign-off required by `docs/H5-OPENSPEC-ARCHIVE-READINESS.md`, entered by the reviewers themselves.

## Rollback plan

- **Before merge:** close the PR and delete `chore/stage-i-openspec-closure`. `main` is untouched.
- **After merge:** the PR is squash-merged into a single commit, so one `git revert` of that commit restores everything:
  - the 24 changes return to `openspec/changes/`;
  - `openspec/specs/` is empty again;
  - the CI job, `config.yaml` and docs return to their previous state.

  No data, migration or service is affected, so nothing else needs to be undone.
- **Partial rollback:** if one change cannot be closed honestly in time (for example, the H5 sign-off is missing), it stays active and the others are archived. `validate --all --strict` keeps validating it. To undo the archive of a single change after merge, move its `archive/` folder back with `git mv` and delete the main spec it created. The CLI has no unarchive command.
