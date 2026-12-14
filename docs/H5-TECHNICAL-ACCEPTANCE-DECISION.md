# H5 — Technical acceptance decision record

**Current decision (2026-12-14): GO for the TP deployment using synthetic data.** The project user explicitly authorized this scope after the [disposable migration rehearsal](evidencias/2026-12-14-legacy-rehearsal-automated.md). This supersedes the earlier NO-GO for that synthetic TP scope; it does not mean deployment occurred or that real data, payment processing, crash-during-commit or external writer freezes were tested. PR #123 was approved and merged; its [final-head CI](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49363498405) succeeded.

**Status:** ACCEPTED: BOUNDED H5 (project owner 2026-11-25; AI technical and QA re-reviews 2026-12-04). **Original 2026-11-25 decision was not a deployment authorization.**
**Date prepared:** 2026-11-25  
**OpenSpec:** `h5-gateway-stage-i-cutover`  
**Last security change verified:** PR [#105](https://github.com/CipollaLucas/ticketing-tp/pull/105), merged at `ff3c3a49fa01897a0921cbc4d1363698fa52712f`; [CI run 45660017482](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45660017482), all twelve jobs successful.  
**Status update (2026-12-04, stage-i-openspec-closure):** two AI agents (Claude Opus 5.5) reviewed `main` at `ca40c92` in the orq-lite `critic` (technical) and `qa` roles. They are not human team members. The technical review requires more tests: the race tests do not detect removal of the gate-row locks (F-001). The QA review accepts bounded H5 with conditions. Both confirm all five scope dispositions. H5 stays active in OpenSpec until F-001 and the archive conditions in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112) are met. Evidence: [docs/evidencias/2026-12-04-h5-agent-review/](evidencias/2026-12-04-h5-agent-review/README.md).  
**Status update (2026-12-04, h5-review-conditions, PR [#115](https://github.com/CipollaLucas/ticketing-tp/pull/115)):** PR #115 met the #112 conditions. Two fresh AI agents re-reviewed it at `7bc4e17`, in the same roles and independently of each other. **Technical: ACCEPT BOUNDED H5 WITH CONDITIONS. QA: ACCEPT BOUNDED H5.** F-001 is resolved: each race test fails under its lock mutant 10 of 10 times. F-002, F-003 and F-QA-01 to F-QA-03 are also resolved. Evidence: [docs/evidencias/2026-12-04-h5-agent-rereview/](evidencias/2026-12-04-h5-agent-rereview/README.md).

## Recommendation for academic-stage review

**Project-owner decision on 2026-11-25:** ACCEPT BOUNDED H5 as an isolated academic proof of concept, with the limitations recorded here. This is an explicit user instruction from the project owner in the ChatGPT project conversation; it does not attest to an independent technical or QA review, and it does not by itself archive OpenSpec.

### Verified architecture and behavior

- Three independently persisted services: Identity, Events, Ticketing. Distinct disposable PostgreSQL instances; independent schema migrations.
- Opt-in, fail-closed browser Gateway, no fallback to Legacy; internal endpoints inaccessible from the public test interface.
- 12 React public method/path contracts mapped to live microservice OpenAPI; actual owner, customer and administrator HTTP and Chromium journeys.
- Postgres purchase/idempotency and sale-gate concurrency, including the zone/publication race fix in merged PR #101.
- Real H4 purchase versus unpublish tests; committed lost publish/unpublish ACK simulated as one HTTP 503 and successfully replayed in PR #103.
- HTTP access logs and publication request-ID correlation across Gateway/Identity/Events/Ticketing.
- Process restarts, idempotent replay, independent dumps and offline table-count restores; synthetic abort guard with a real disposable ticket.

The exact PR/run ledger is in `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md`; do not cite old PR #82 or #92 as merged. Security expansion: merged PR #105, run 45660017482.

## Scope-disposition register — reviewer action required

| Pending criterion | Actual evidence | Proposed disposition | Reviewer decision |
| --- | --- | --- | --- |
| Full error/response schema parity and URL fuzzing | #100 verifies method/path; #105 checks selected 401/404/503, private routes, fake credential | **Defer** exhaustive contracts/security review beyond the bounded TP prototype; keep explicit limitation | OWNER ACCEPTED DEFERRAL. AI technical and AI QA reviews (2026-12-04): CONFIRM. Known deviation: the Gateway returns an HTML 504 during an Events outage. The 403 that Ticketing returned for a rejected bearer (F-002 / F-QA-01) was fixed in #115, which now returns 401 with a Bearer challenge. |
| Full cutover/backfill/rollback dry-run | #98 runbook; #99 pure decision guard and synthetic Legacy ledger only | **Defer** true traffic switch, real Legacy DB reconciliation and post-write rollback to distinct migration project; do **not** claim operational readiness | OWNER ACCEPTED DEFERRAL. AI technical review (2026-12-04): CONFIRM, on condition that the unmet "tested runbook / safe rollback" SHALL moves to a follow-up change before the archive. AI QA review: CONFIRM. Condition met in #115: the clause moved to the Legacy migration in [#66](https://github.com/CipollaLucas/ticketing-tp/issues/66), and the re-review confirms it. |
| Restored cluster end-to-end correctness and row-level equality | #97 isolated pg_dump/pg_restore SHA/counts | **Defer** operational DR and stronger reconciliation beyond the bounded TP UAT | OWNER ACCEPTED DEFERRAL. AI technical and AI QA reviews (2026-12-04): CONFIRM. |
| TCP disconnect and process crash at commit boundary | #103 returns 503 after commit via proxy, #96 app restart after completed operation | **Defer** additional fault injection; no claim that those failure modes were proven | OWNER ACCEPTED DEFERRAL. AI technical and AI QA reviews (2026-12-04): CONFIRM. |
| Production rollout or live commerce | Explicitly outside H5 proposal, no real payment settlement | **Exclude** from academic-stage architecture acceptance; requires entirely separate authorization | OWNER ACCEPTED DEFERRAL. AI technical and AI QA reviews (2026-12-04): CONFIRM. |

**No item above is auto-approved.** Reviewers may instead require more tests; if any deferred item is required by the assignment's acceptance criteria, do not close H5 until performed.

## Review checklist

- [x] Check the last merged `main` commit and exact CI runs, including PR #105. Done by the AI technical review on 2026-12-04: `main` is `ca40c92` and its run 45674318417 passed 12/12; all 15 rows of the PR/run ledger match GitHub.
- [x] Project owner reviewed the proposed bounded acceptance and explicitly approved this scoped decision in conversation on 2026-11-25.
- [x] Independent technical/QA reviewers confirm or reject the proposed dispositions in the table. The AI technical and QA reviews of 2026-12-04 confirm all five.
- [x] Confirm assignment requirements (microservice independence, purchase concurrency, audit bitacora) are adequately demonstrated. On 2026-12-04 the first review rated purchase concurrency "partly demonstrated" (F-001) and request-ID correlation "partly demonstrated" (F-003 / F-QA-02). After #115, the re-reviews confirm both: each race test fails when its gate-row lock is removed, and the purchase is correlated across the Gateway, Identity, Events and Ticketing logs.
- [x] Project owner recorded explicit `ACCEPT BOUNDED H5` on 2026-11-25; independent reviewer decisions remain pending.
- [x] Only following acceptance: decide whether and how to archive **this architecture change** in OpenSpec, preserving deferred items as follow-up work. Decided on 2026-12-04: `h5-gateway-stage-i-cutover` and `microservices-hexagonal-migration` are archived in #115. Deferred items stay in their "Descoped / deferred" sections and in #66 and #114.
- [x] Record the subsequent decision: the project user authorized GO for the synthetic TP scope on 2026-12-14. The earlier NO-GO is retained as historical context; no real-data readiness is claimed.

## Formal decision

| Role | Name | Date | Decision |
| --- | --- | --- | --- |
| Technical reviewer | AI agent (Claude Opus 5.5) in the orq-lite `critic` role; not a human team member | 2026-12-04 | **ACCEPT BOUNDED H5 WITH CONDITIONS** (re-review of #115 at `7bc4e17`). Conditions: merge #110 before #115; add the Bearer challenge to zone-creation 401s (fixed in `3a4d480`); update this record; F-004 stays a follow-up in #114. [Re-review](evidencias/2026-12-04-h5-agent-rereview/technical-review.md). Earlier the same day, at `ca40c92`: REQUIRE MORE TESTS (F-001). [First review](evidencias/2026-12-04-h5-agent-review/technical-review.md) |
| Test/QA reviewer | AI agent (Claude Opus 5.5) in the orq-lite `qa` role; not a human team member | 2026-12-04 | **ACCEPT BOUNDED H5** (re-review of #115 at `7bc4e17`): F-QA-01 to F-QA-03 resolved, and all 15 CI steps reran locally with exit 0. [Re-review](evidencias/2026-12-04-h5-agent-rereview/qa-review.md). Earlier the same day, at `ca40c92`: ACCEPT BOUNDED H5 WITH CONDITIONS. [First review](evidencias/2026-12-04-h5-agent-review/qa-review.md) |
| Project/team owner (user's explicit approval) | Lucas Cipolla | 2026-11-25 | ACCEPT BOUNDED H5, with documented exclusions; NOT a production approval |

The two reviewer rows were copied from the agents' reports by the session that ran them. On 2026-12-04 the team (jansaldo) decided that these AI-agent reviews count as the independent technical and QA review this record asks for: part of the assignment's goal is to learn to delegate development-lifecycle tasks to agents with good judgment.

**Project-owner scoped architecture acceptance:** APPROVED 2026-11-25. AI technical re-review: ACCEPT BOUNDED H5 WITH CONDITIONS. AI QA re-review: ACCEPT BOUNDED H5 (2026-12-04).  
**OpenSpec H5 archive:** archived in [#115](https://github.com/CipollaLucas/ticketing-tp/pull/115) as `openspec/changes/archive/2026-12-04-h5-gateway-stage-i-cutover/`, together with `microservices-hexagonal-migration`.  
**Production migration/cutover for the synthetic TP:** GO by project-user decision, 2026-12-14. No deployment is asserted.

## Notes on academic delivery

This record lets the team present H5 as a successfully demonstrated architecture while remaining precise about what was **not** proven. It neither installs a runtime rollout switch nor archives OpenSpec. A green CI workflow is necessary evidence, but it does not supply missing reviewer decisions.

## Recorded approval provenance and boundaries (2026-11-25)

The project owner explicitly responded **“SI apruebo.”** to the question: “¿Aprobamos el cierre técnico de H5 con ese alcance y esas limitaciones, para preparar su archivo en OpenSpec?” This authorizes recording **owner acceptance of the bounded academic prototype and preparation of an archive candidate**, not claiming QA or second-reviewer signatures. Deferred requirements remain documented in the scope-disposition table. The user did not authorize real payment handling, Legacy cutover, data migration, or a production restore.

GitHub confirms PR #106 merged at `e837f5d74ab2c3af36a5fe74bd7ead1891905252`; its PR-head workflow [45661156433](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45661156433) completed with `success`. The exact archive commit and independent review approvals remain to be recorded at the time of archival.
