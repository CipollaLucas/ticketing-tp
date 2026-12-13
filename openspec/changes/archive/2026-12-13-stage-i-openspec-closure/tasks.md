# Tasks

Evidence policy: design D1–D2. Candidate evidence per change: design D3. "Reconcile" means the following:
- Check each pending task that has evidence, with a link on its line.
- Check "Separate PR / later" tasks that a later PR delivered, with a "superseded by" link.
- Move everything else to `## Descoped / deferred` as plain bullets, each with a reason and a link.

Unless a task says otherwise, verify with these two checks:
- `grep -cE '^\s*- \[ \]' openspec/changes/<name>/tasks.md` returns `0`.
- `npx --yes @fission-ai/openspec@2.1.1 validate <name> --strict` passes.

Each historical change's own archive task is checked in 5.1, right before archiving. The `grep` check above applies to all of its other tasks.

## 1. Project configuration

- [x] 1.1 Rewrite `openspec/config.yaml` following design D7: `context` covers stack, architecture, git workflow and the English artifact policy; `rules` covers proposal, specs and design; `operations.archive.guidance` is included; there is no `rules.language`. Verify that `openspec instructions proposal --change stage-i-openspec-closure` prints the rollback rule and no "Unknown artifact ID" warning, and that `openspec instructions archive --change stage-i-openspec-closure` prints the archive guidance. Run both with local 2.3.0 and with `npx @fission-ai/openspec@2.1.1`.

## 2. Delta preparation

- [x] 2.1 Restructure `h5-gateway-stage-i-cutover/specs/gateway-stage-i/spec.md` and `ticketing-ruff-format/specs/formatting/spec.md`: put the requirements under `## ADDED Requirements`, use `### Requirement:` and `#### Scenario:` headings, and write each scenario with WHEN/THEN bullets. Verify that `validate <name> --strict` passes with 2.1.1, and that `git diff --word-diff` shows heading and bullet changes only, with no change to requirement wording. Result: h5 diff is heading-only. `ticketing-ruff-format` also needed one scenario for its "Isolated review" requirement, which had none and failed strict validation; the scenario restates the requirement without adding behavior.
- [x] 2.2 Add an English `## Purpose` of at least 50 characters, describing what the capability is for, as the first section of each of the 23 capability deltas (design D4). Verify that `npx --yes @fission-ai/openspec@2.1.1 validate --changes --strict` passes for all active changes. Result 2026-12-04: 25 passed, 0 failed, once 2.3 was done.
- [x] 2.3 Add `openspec/changes/project-bootstrap/.openspec.yaml` with `schema: spec-driven` and `skip_specs: true`. Verify that `validate project-bootstrap --strict` passes with 2.1.1.

## 3. Reconcile Stage I changes

- [x] 3.1 Reconcile `project-bootstrap` (#1, #5). Check its CLI validation task by linking to the validation run in 2.3.
- [x] 3.2 Reconcile `domain-and-service-boundaries` (#8 and its COMMENTED review).
- [x] 3.3 Reconcile `authentication-and-roles`: #10 was integrated through #12, and the Stage I acceptance record is in `docs/ENTREGA-ETAPA-I.md`.
- [x] 3.4 Reconcile `frontend-core-mockups` (#9 was integrated through #11).
- [x] 3.5 Reconcile `frontend-react-experience` (#17; CI `frontend` and `docker` jobs). Re-run the visual check on desktop and mobile widths against the local Legacy stack, and save dated screenshots under `docs/evidencias/2026-12-04-stage-i-visual-check/`. If this cannot be done today, descope the check instead. Result: done; four screenshots and a README with method and limits.
- [x] 3.6 Reconcile `event-management` (#15 was closed and #18 merged).
- [x] 3.7 Reconcile `ticket-inventory` (#23, APPROVED) and `ticket-purchasing` (#24 was integrated through #25).
- [x] 3.8 Reconcile `frontend-live-catalog` (#20 was integrated through #26) and `stage-i-functional-web` (#28, #29). Descope the delivery tag, because the assignment does not require one; cite the "Entregables" section of the assignment. Result: the task only asks for a tag if the course requires one, and the "Entregables" section lists none. The task is therefore satisfied without a tag and is checked in 5.1, so no descope is needed.

## 4. Reconcile microservices changes (H1–H5)

- [x] 4.1 Reconcile `microservices-hexagonal-migration`. Map each implementation task to its PR range: #30, #35–#47, #49–#81 and #84–#105. Result: all seven implementation tasks are checked with evidence. Its archive task ("tras aceptación de arquitectura real") uses the same acceptance gate as H5 in 4.9, so the umbrella and H5 are archived together.
- [x] 4.2 Reconcile `ticketing-hexagonal-uow` (#35) and `ticketing-hexagonal-inventory-queries` (#36). Link the CI runs that include the PostgreSQL suites.
- [x] 4.3 Reconcile `identity-independent-foundation` (#37) and `identity-remote-introspection` (#38). Link later PRs as "superseded by": #44, #46, #52 and #84.
- [x] 4.4 Reconcile `identity-backfill-preflight` (#39) and `identity-cutover-readiness` (#40). Descope the real backfill and cutover with a reference to the deferred-scope table in `docs/H5-OPENSPEC-ARCHIVE-READINESS.md`.
- [x] 4.5 Reconcile `identity-backup-restore-verification` (#41, #42; superseded by #97), `identity-readonly-auth-canary` (#43) and `identity-cross-context-foreign-keys` (#44).
- [x] 4.6 Reconcile `events-independent-foundation` (#49–#54, #69–#72, `docs/H3-*`).
- [x] 4.7 Reconcile `events-ticketing-sales-state` (#55–#65, #72–#81, #101, #103, `docs/H4-*`), and update the ADR-0013 status line with the recorded outcome (design D9). Verify the two standard checks and that the new ADR status line cites PRs. Result: two descoped (team ADR acceptance; data migration/rollback validation) and seven checked.
- [x] 4.8 Reconcile `ticketing-ruff-format` (#88). Inspect `gh pr diff 88` for behavior changes and record what was found on the task line. Result: running `ruff format` on the pre-PR tree reproduces the merged tree exactly.
## 5. Archive

- [x] 5.1 Archive the reconciled changes in merge order with `openspec archive <name> --yes`, in a commit separate from the reconciliation commits. Before archiving, check each change's own archive task with "Archived 2026-12-04 via stage-i-openspec-closure (PR #<n>)". Verify the following with 2.1.1:
  - `openspec list --json` shows no historical change left active (h5 and `microservices-hexagonal-migration` may remain until the 4.9 sign-off);
  - `openspec/specs/` contains one capability per archived delta;
  - `validate --specs --strict` passes;
  - `validate --archived` exits 0.

  Result 2026-12-04: 22 changes archived. The active changes are this one, `h5-gateway-stage-i-cutover` and `microservices-hexagonal-migration`. There are 21 main specs with no TBD purpose. With 2.1.1, `--specs --strict` passed 21/21, `--archived` passed 22/22 and `--all --strict` passed 24/24.

## 6. CI

- [x] 6.1 In `.github/workflows/ci.yml`, replace the 14 `validate <name>` steps of the `openspec` job with `npx --yes @fission-ai/openspec@2.1.1 validate --all --strict` and `npx --yes @fission-ai/openspec@2.1.1 validate --archived`, and remove `feat/ticket-inventory` from `pull_request.branches`. Verify that both commands exit 0 locally and that `git diff` changes only that job and the trigger. Result: both steps also get `--no-interactive`. Locally with 2.1.1, `--all --strict` exits 0 (24/24) and `--archived` exits 0 (22/22). The diff touches only the trigger line and the `openspec` job steps.
- [x] 6.2 Run the negative checks for the `openspec-governance` scenarios in a scratch copy of `openspec/` (not in the repo). Verify these outcomes:
  - an unchecked task in an archived change makes `--archived` exit 1;
  - a placeholder Purpose makes `--specs --strict` fail;
  - a new change that the workflow does not name is validated by `--all --strict`.

  Record the outputs in the PR description.

  Result 2026-12-04, with 2.1.1:
  - an injected `- [ ]` in an archived change makes `--archived` exit 1 (21 passed, 1 failed);
  - an archive placeholder Purpose makes `--specs --strict` exit 1 (20 passed, 1 failed);
  - an unlisted new change with no delta header makes `--all --strict` exit 1, which shows it is discovered without editing the workflow;
  - with no active changes, `--all --strict` exits 0 (checked during exploration).

## 7. Documentation

- [x] 7.1 Update the six links to `openspec/changes/<name>/` listed in design Context so they point to `openspec/changes/archive/2026-12-04-<name>/`. Add dated "archived" notes where the text states that a change is not archived: `README.md:134`, `docs/H5-OPENSPEC-ARCHIVE-READINESS.md`, `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md`, `docs/ENTREGA-ETAPA-I.md` and `docs/ETAPA-I-DEMO-GUIA.md`. Verify that `git grep -nE 'openspec/changes/[a-z]' -- ':!openspec' | grep -v 'changes/archive/'` returns nothing. Result: `docs/ADR-0003.md` and the issue #13 evidence now point to the archive paths, and dated notes were added to `README.md`, `docs/ENTREGA-ETAPA-I.md`, `docs/ETAPA-I-DEMO-GUIA.md` and `docs/H5-OPENSPEC-ARCHIVE-READINESS.md`. The command still lists four references to `openspec/changes/h5-gateway-stage-i-cutover`, which remain valid while H5 stays active. They are updated when H5 is archived (4.9).
- [x] 7.2 Update the stale status lines of ADR-0001 to ADR-0013 with factual outcomes and PR links (design D9). Leave a status unchanged, with a note, when no outcome is recorded. Verify that each changed status line cites a PR or a decision record. Result: twelve ADRs got a dated "Status update" line; there is no ADR-0012 in the repository. ADR-0011 stays "decision pending" because no option was recorded.
- [x] 7.3 Complete `docs/BITACORA.md` with these entries:
  - 2026-11-24: Stage I acceptance, PRs #27–#29;
  - 2026-11-24/25: the microservices H1–H5 milestones, with PR ranges;
  - 2026-12-04: this closure, the one-time bulk-archive deviation, the adoption of the professor's rules and the English artifact policy.

  Verify that the entries exist and that every PR link resolves.

  Result: a "Cierre de Etapa I" section with nine rows, written in Spanish like the rest of the journal. Every cited PR number was checked with `gh pr view`.

## 8. Pull request and review

- [x] 8.1 Push `chore/stage-i-openspec-closure` and open one PR to `main`. A draft is allowed early so review can start. The description must cover the reconciliation summary per change, the descope list and the 6.2 outputs. Verify that all 12 CI jobs are green on the PR head. Result: [PR #110](https://github.com/CipollaLucas/ticketing-tp/pull/110). [Run 47365574373](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47365574373) on head `28dede6` passed 12/12; its `openspec` job reported `--all --strict` 24/24 and `--archived` 22/22.
- [x] 8.2 Obtain approval from a reviewer who did not author this PR. Verify that the approval is recorded on GitHub. Evidence: #110 was squash-merged into `main` on 2026-12-13 (`bea5a03`) by CipollaLucas, who did not author it. Caveat: GitHub records that merge, not a formal approving review; on 2026-12-13 the team decided to archive this change with the merge as the record (follow-up PR `chore/openspec-archive-stage-ii`).

## Descoped / deferred

These items are not done. Each one lists the reason and the evidence that exists.

- 4.9 Reconcile `h5-gateway-stage-i-cutover` (#84–#109): descope its rollback/backfill and production-cutover tasks, obtain the technical and QA sign-off, and archive it together with `microservices-hexagonal-migration`. — Deferred 2026-12-04. The descoping part is done: both tasks are in the H5 change's own "Descoped / deferred" section. The reviews arrived on 2026-12-04 from two AI agents in the orq-lite `critic` and `qa` roles ([evidence](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/evidencias/2026-12-04-h5-agent-review/README.md)). The technical review requires more tests, because the race tests do not detect removal of the gate-row locks (F-001). The QA review accepts with conditions. Both decisions are recorded in `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`. H5 and `microservices-hexagonal-migration` therefore stay active, and their archive moves to the work tracked in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112). The four H5 references from 7.1 stay valid while H5 is active.

## Workflow follow-up

- Deviation (2026-12-13): #110 was merged before the archive commit was added, so this change is archived in the follow-up PR `chore/openspec-archive-stage-ii`, with `validate --all --strict` and `--archived` (2.1.1).
- Stage II, first change: consolidate the main specs by bounded context and rewrite their scenarios as Given/When/Then.
- A separate `fix/` change for the Legacy issues found during exploration, tracked in [#111](https://github.com/CipollaLucas/ticketing-tp/issues/111):
  - the HTTP request log is never emitted, because no logging configuration exists;
  - `/health` creates a database engine on every call.

  The empty `{}` body required by publish and unpublish was also listed here at first. It is the documented contract (`docs/API-ETAPA-I.md:82`), not a defect.
- The H5 review conditions, tracked in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112): fix F-001 first, then archive `h5-gateway-stage-i-cutover` and `microservices-hexagonal-migration` in that change's own PR.
