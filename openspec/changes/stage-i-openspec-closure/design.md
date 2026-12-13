# Design: stage-i-openspec-closure

## Context

See `proposal.md` for the motivation. The facts below were checked on 2026-12-04, using copies of `openspec/` in a scratch directory. The repository was not modified.

**OpenSpec CLI behavior** (local 2.3.0 and the CI's pinned 2.1.1 behave the same):
- `openspec archive` does not block a change with unchecked tasks. In the simulation it archived `events-ticketing-sales-state` with 2/11 tasks done and printed no warning. Task completeness is therefore enforced only by our process and by `openspec validate --archived`, which exits 1 when an archived change has an unchecked task.
- `--archived` counts `- [x]` as done and `- [ ]` and `- [~]` as not done. A plain bullet with no checkbox is not counted.
- 21 of the 24 changes archive without errors and create 21 main specs. No two deltas touch the same capability, so the archive order does not matter.
- `h5-gateway-stage-i-cutover` and `ticketing-ruff-format` fail with `archive_spec_update_failed`. Their specs use `## Requirement:` / `### Scenario:` with no `## ADDED Requirements` header.
- `project-bootstrap` has no deltas and no `.openspec.yaml`, so it needs `skip_specs: true`.
- Every created main spec gets `TBD - created by archiving change …` as its Purpose. `validate --specs --strict` rejects that placeholder: 0 of 21 specs pass. With written purposes, 21 of 21 pass. A `## Purpose` placed in a delta before archiving is copied into the main spec, and both CLI versions accept it.
- `validate --all --strict` exits 0 when there are no active changes and all specs are valid.
- In `config.yaml`, `rules.language` produces `Unknown artifact ID in rules` in both versions; the only valid rule keys are `proposal`, `specs`, `design` and `tasks`. `operations.archive.guidance` is shown as "Operation Guidance (advisory)" in `openspec instructions archive`.

**Repository and process:**
- 87 PRs are merged: 84 by the repository owner's account and 3 by another member.
- Only 2 of those PRs have a recorded GitHub review: #8 (commented) and #23 (approved).
- Stage I has a team acceptance record dated 2026-11-24 in `docs/ENTREGA-ETAPA-I.md` (PR #29).
- H5 has an owner acceptance of the bounded scope dated 2026-11-25 in `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`. That record states that the independent technical and QA sign-off is still pending, and that reviewers must enter their own names.
- Several ADR status lines still read "Proposed" or "pending CI" although the work is merged. For example, ADR-0013 says "propuesto, no implementado", but H4 PRs #56–#81 implemented it.
- Six references to `openspec/changes/<name>/` would break after the archive: `README.md:134`, `docs/ADR-0003.md:23`, `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md:5`, `docs/H5-OPENSPEC-ARCHIVE-READINESS.md:5`, `docs/H5-ZONE-CONFIGURATION-PREVIEW.md:3` and `docs/evidencias/2026-11-23-issue-13-eventos.md:6`.

## Goals / Non-Goals

**Goals:**
- Every checked task can be traced to a link, and every unchecked item is turned into a descoped bullet with a reason.
- `main` ends with no active Stage I or H1–H5 change.
- After merge, both `openspec validate --all --strict` and `openspec validate --archived` pass with the CI's CLI version.
- The new rules become machine-injected and apply from now on. The specs of this change already follow them.

**Non-Goals:**
- Re-running historical CI runs or producing new product evidence, except the cheap manual checks named in tasks.
- Changing any requirement text of the historical deltas. Only headings and a Purpose are added.
- Renaming or merging capabilities (planned for Stage II).
- Upgrading the CLI version pinned in CI.

## Decisions

### D1. Reconcile against evidence and descope explicitly

Each unchecked task gets exactly one disposition:
- **Checked + link.** The work is supported by a merged PR with green CI, a CI run, an acceptance record or an evidence document.
- **Checked + "superseded by" link.** A later change delivered the outcome, for example a "Separate PR: …" task completed by a later H-series PR.
- **Descoped bullet.** No evidence exists, or the task is out of the accepted scope. The bullet goes under `## Descoped / deferred` with a reason and a link to the decision record, follow-up or fact.

Alternatives rejected:
- Checking everything violates `AGENTS.md` ("No inventar estado") and the team's own H5 rule ("do not falsely mark unsupported tests as passed").
- Leaving the changes active misses the deliverable.
- A `[~]` marker is still counted as incomplete by `--archived`.

### D2. Evidence hierarchy and review tasks

Sources, from strongest to weakest:
1. GitHub data: merged PR and its check runs, read with `gh`.
2. Acceptance records: the Stage I record of 2026-11-24 and the H5 decision record.
3. Evidence documents: `docs/evidencias/*`, `docs/H2-*`, `docs/H3-*`, `docs/H4-*` and `docs/H5-*`.

Rules for the remaining kinds of task:
- **"Cross review" tasks** are checked only when a GitHub review or an acceptance record covers them. Otherwise they are descoped with the fact "merged by the repository owner without a recorded GitHub review". The approval of this closure PR is then recorded as the retroactive acceptance of all dispositions.
- **Manual verifications with no retained evidence** are handled in this order:
  1. Link them as superseded by later automated evidence. For example, `#97` restores three PostgreSQL databases in CI.
  2. Re-run them today if the check is cheap and harmless. For example, the visual check of the frontend on desktop and mobile against the local Legacy stack.
  3. Otherwise descope them.

### D3. Reconciliation ledger

This ledger lists the candidate evidence to verify during apply. It is a starting point, not a result.

| Change | Pending | Candidate evidence | Expected handling |
|---|---|---|---|
| project-bootstrap | 2 | #1, #5; `skip_specs` + validate | validate → check; archive → this PR |
| domain-and-service-boundaries | 3 | #8 (owner COMMENTED) | PR/CI → check; review → #8 comment; archive → this PR |
| authentication-and-roles | 1 | #10 → integrated by #12; Stage I record | PR/CI → check; review → record or descope |
| frontend-core-mockups | 3 | #9 → integrated by #11 | contracts review → record or descope; PR/CI → check |
| frontend-react-experience | 3 | #17; CI jobs `frontend`, `docker` | CI → check; visual check → re-run today or descope |
| event-management | 2 | #15 (closed) → #18 | review → record or descope; archive → this PR |
| ticket-inventory | 1 | #23 (APPROVED) | archive → this PR |
| ticket-purchasing | 1 | #24 → integrated by #25 | archive → this PR |
| frontend-live-catalog | 3 | #20 → integrated by #26; #28 | CI/validate → check; visual check → re-run or descope |
| stage-i-functional-web | 1 | #28, #29 | archive → this PR; delivery tag → descope (the assignment does not require one) |
| microservices-hexagonal-migration | 8 | #30, #35–#47, #49–#81, #84–#105 | implementation items → check with PR ranges; archive → this PR |
| ticketing-hexagonal-uow | 1 | #35 | merge/CI → check; "local full PostgreSQL suite" → CI PostgreSQL job or descope |
| ticketing-hexagonal-inventory-queries | 2 | #36 | check with CI run |
| identity-independent-foundation | 2 | #37; later #46, #52, #84 | merge → check; "later PR" → superseded links |
| identity-remote-introspection | 3 | #38; #44, #46, #84 | CI → check; local smoke → superseded by #53/#90 or descope |
| identity-backfill-preflight | 3 | #39 | CI → check; manual dry-run → descope; real backfill → descope (H5 deferred-scope table) |
| identity-cutover-readiness | 3 | #40 | CI → check; manual audit → descope; cutover → descope (NO-GO) |
| identity-backup-restore-verification | 3 | #41, #42; #97 | CI → check; local restore → superseded by #97 |
| identity-readonly-auth-canary | 3 | #43; #46, #52 | CI → check; manual canary → descope; cutover → superseded/NO-GO |
| identity-cross-context-foreign-keys | 3 | #44; #84 | CI → check; local DDL approval → descope; separation → superseded by H5 |
| events-independent-foundation | 9 | #49–#54, #69–#72; `docs/H3-*` | implementation → check per PR; archive after H3 acceptance → owner record |
| events-ticketing-sales-state | 9 | #55–#65, #72–#81, #101, #103; ADR-0013; `docs/H4-*` | implementation and race proofs → check per PR; data migration and rollback → partial descope (H5 deferred-scope table) |
| h5-gateway-stage-i-cutover | 3 | #84–#109; H5 records | rollback/backfill → descope (bounded scope); archive → this PR **after** reviewer sign-off; production cutover → descope (NO-GO) |
| ticketing-ruff-format | 4 | #88 | diff inspection and CI → check; review → descope; archive → this PR |

### D4. Preparing deltas for archive

- **The two malformed deltas** are restructured: `## ADDED Requirements`, then `### Requirement:` and `#### Scenario:` with WHEN/THEN bullets. The requirement wording stays the same. Each requirement must still validate strictly.
- **A `## Purpose`** is added to each of the 23 deltas before archiving. Writing it into the main specs after the archive was the alternative. The chosen order has two advantages: the archive produces valid specs in a single step, and each archived change shows the Purpose it created.
- **`project-bootstrap`** gets `.openspec.yaml` with `schema: spec-driven` and `skip_specs: true`. This is declarative and reviewable, unlike a one-off `--skip-specs` flag.

### D5. Archive mechanics

- Archive with the local CLI: `openspec archive <name> --yes`, for the 24 changes in merge order.
- Verify the result with the CI version: `npx --yes @fission-ai/openspec@2.1.1 validate --all --strict` and `validate --archived`.
- Review the moves and the new specs in the diff before committing.
- The PR is squash-merged, so `main` gets one commit, which matches the professor's "single commit" guidance.

### D6. CI job

The `openspec` job runs two commands:
- `npx --yes @fission-ai/openspec@2.1.1 validate --all --strict`
- `npx --yes @fission-ai/openspec@2.1.1 validate --archived`

The 14 hard-coded `validate <name>` steps are removed, and so is `feat/ticket-inventory` from `pull_request.branches`. The other 11 jobs stay unchanged.

`--archived` runs on every push to this branch. The 24 changes must therefore be fully reconciled before the first push that contains both the archived folders and the new job. Pushes made before that point, such as a draft PR opened for early review, keep the old job or contain no archives.

### D7. `openspec/config.yaml`

**`context`:**
- Stack: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL 16, pytest, Ruff and mypy; React 19, Vite, TypeScript and Vitest; Docker Compose; GitHub Actions.
- Architecture: the Legacy monolith and the H5 microservices (Identity, Events and Ticketing, each with its own database, behind an NGINX gateway); production cutover is NO-GO.
- Git workflow from `AGENTS.md`: branch prefix equals the Conventional Commit type, and no direct commits to `main`.
- Language policy: OpenSpec artifacts, code and commit messages in English from 2026-12-04; earlier artifacts keep their language.

**`rules`:** `proposal` (rollback plan), `specs` (Given/When/Then) and `design` (sequence diagrams for complex flows).

**`operations.archive.guidance`:** the professor's items adapted to `AGENTS.md`:
- archive on the change branch after PR approval and green CI;
- run `openspec validate --all --strict` and `--archived`;
- squash merge;
- never open a second PR for a branch.

There is no `rules.language` key; the language policy lives in `context`.

### D8. This change archives itself in its own PR

The flow keeps `AGENTS.md` ("approve PR, verify CI, complete tasks" before archiving) and avoids a follow-up PR:

```mermaid
sequenceDiagram
    actor A as Closure author
    participant B as chore/stage-i-openspec-closure
    participant CI as GitHub Actions
    actor R as Independent reviewer
    participant M as main

    A->>B: commits: config, delta fixes + Purposes, reconciled tasks, docs, ADRs, journal
    A->>B: openspec archive x24 (local 2.3.0)
    A->>B: CI job: validate --all --strict + --archived
    A->>CI: push, open PR
    CI-->>A: 12 jobs green (openspec job verified with 2.1.1)
    R->>B: review ledger and dispositions
    opt H5 technical/QA sign-off
        R->>B: reviewer enters own name/date in H5 decision record
    end
    R-->>A: approve PR
    A->>B: final commit: openspec archive stage-i-openspec-closure
    A->>CI: push
    CI-->>A: green (approval re-requested if dismissed)
    A->>M: squash merge (single commit)
```

### D9. Documentation updates

- **Links** move to `openspec/changes/archive/2026-12-04-<name>/…`.
- **Statements that were true when written** are not rewritten. For example, "the change stays at …" in the H5 readiness document gets a dated note such as "Archived on 2026-12-04 by stage-i-openspec-closure".
- **ADR status lines** gain a factual outcome, for example "Implemented in #N (merged YYYY-MM-DD); owner-accepted bounded scope 2026-11-25; team review pending". Where no outcome is recorded, the status stays as it is.
- **`docs/BITACORA.md`** gets entries for:
  - 2026-11-24/25: Stage I acceptance and H1–H5, summarised per milestone with PR ranges;
  - 2026-12-04: the closure, the one-time bulk-archive deviation, the adoption of the new rules and the language policy.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| Reconciling 76 tasks does not fit in the deadline day | Use the ledger above. Verify process tasks in batches with `gh`. Open the PR as a draft early so review can start in parallel. Any change that is not ready stays active through the partial rollback in the proposal. |
| No independent reviewer is available today | The PR cannot merge without approval, so ask early. Without the H5 technical/QA sign-off, `h5-gateway-stage-i-cutover` stays active, and the journal and README say so. |
| GitHub dismisses the approval when the self-archive commit is pushed | Re-request approval. The commit only moves this change's folder and adds its spec, which is easy to review. |
| Local CLI 2.3.0 and CI CLI 2.1.1 differ | Run every validation with 2.1.1 through `npx` before pushing. |
| Many honest descopes look like missing work to evaluators | Each descope reuses the team's documented deferred-scope decisions. The journal explains the reconciliation policy. |
| Capability names reflect migration steps (`identity-canary`, `formatting`, …) rather than bounded contexts | Accept them now for historical fidelity and consolidate them by bounded context in Stage II. |
| The new `--archived` check makes future archives strict | This is intended. Descoping as a plain bullet remains the honest exit. |

## Open Questions

- Should the stale draft PR #48 (`test/transactional-purchase-authority`, 2026-11-24) be closed? It does not touch this change.
- What should the bounded-context names be for the Stage II spec consolidation? This is decided in that change.
