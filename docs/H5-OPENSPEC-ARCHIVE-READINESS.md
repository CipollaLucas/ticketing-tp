# H5 — OpenSpec archive readiness and deferred follow-up

**Owner decision:** ACCEPT BOUNDED H5 academic architecture, 2026-11-25.  
**Technical/QA independent sign-off:** pending.  
**Archival status:** archived on 2026-12-04 in [#115](https://github.com/CipollaLucas/ticketing-tp/pull/115) as `openspec/changes/archive/2026-12-04-h5-gateway-stage-i-cutover`, after the AI-agent technical and QA re-reviews accepted bounded H5 (`docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`). Until then the change was only an archive candidate.  
**Update 2026-12-04 ([PR #110](https://github.com/CipollaLucas/ticketing-tp/pull/110)):** the other 22 Stage I and H1–H4 changes are archived. This change and the `microservices-hexagonal-migration` umbrella stay active until the technical/QA sign-off. The deferred-scope table below is reused as the reason for the descoped H5 and Identity tasks.  
**Production cutover:** NO-GO.

## Before archiving

1. **Verified 2026-11-25:** `main` contains PR #107 (merge SHA `7c9b7eaf05bae76e05d1ba555451788aa74af09e`), recording the owner's bounded academic acceptance. [CI run 45662216072](https://github.com/CipollaLucas/ticketing-tp/actions/runs/45662216072) completed successfully with all twelve jobs green. Reverify the tip of `main` before a later archive PR.
2. **Pending:** review `docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md` and `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`. Technical and QA reviewers must explicitly approve or reject each deferral; their names and dates must be entered by those reviewers, never inferred from green CI. The owner approval is recorded, but separate technical/QA sign-offs are not.
3. Validate the `gateway-stage-i` OpenSpec delta and verify no requirement contradicts the deferred bounded prototype scope. Preserve the exact requirement and acceptance record.
4. Create an archive-only PR using the project's installed OpenSpec CLI: `npx --yes @fission-ai/openspec@2.1.1 archive h5-gateway-stage-i-cutover` (inspect `--help` and review the resulting diff before committing). If the CLI requires all tasks checked, **do not falsely mark unsupported tests as passed**; first document or adjust the change scope with reviewer approval. Confirm whether the archive operation updates central specs; do not force the operation to make an invalid spec pass.
5. Confirm only H5 OpenSpec files and intended canonical specs change. No changes to Legacy, Compose production, commercial flags, databases, migrations or payment APIs.
6. Run strict OpenSpec validation and normal PR CI, inspect file moves/spec delta and merge only after independent approval. Record archive commit and reviewers in the acceptance document. **If the team accepts only the bounded academic scope, explicitly disposition the remaining operational rollback/backfill task rather than falsely checking it off.**

## Deliberately deferred scope

| Separate follow-up | Why it is not part of bounded H5 acceptance |
| --- | --- |
| Real backfill, single-writer cutover and reverse reconciliation | #98 is a runbook; #99 simulates an abort guard with a synthetic Legacy ledger, not a working traffic switch |
| Production-grade disaster recovery | #97 checks independent PostgreSQL dump/restore/counts, not complete row parity or an app boot against the restored cluster |
| Exhaustive response contract and security assessment | #100 verifies twelve method/path contracts; #105 samples private path denial and HTTP 401/404/503 |
| Actual TCP severance/crash-at-commit fault injection | #103 injects a post-commit HTTP 503, not a killed process |
| Payment settlement and deployment approval | Never implemented or authorized in H5 |

**These are explicit exclusions from the proposed academic scope, not tests marked successful.** If faculty or team acceptance requires any item, return to implementation before archiving.

## Ownership and approval gate

The project owner's explicit “SI apruebo” is recorded as **academic technical scope acceptance**. It is not a signature by other team members. The archive is ready for reviewer action, **not performed** by this document.

## Evidence links

- [Final PR/run inventory](H5-FINAL-ACCEPTANCE-EVIDENCE.md)
- [Owner and independent review decision record](H5-TECHNICAL-ACCEPTANCE-DECISION.md)
- [Rollback safety runbook](H5-CUTOVER-ABORT-ROLLBACK-RUNBOOK.md)
- [Gateway route-security evidence](H5-GATEWAY-ROUTE-SECURITY-EVIDENCE.md)
