# H5 re-review by AI agents (2026-12-04)

Change: `h5-review-conditions`, PR [#115](https://github.com/CipollaLucas/ticketing-tp/pull/115), task 6.3. The first review, done earlier the same day on `main` at `ca40c92`, is in [`../2026-12-04-h5-agent-review/`](../2026-12-04-h5-agent-review/README.md). Its conditions are tracked in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112).

## Who reviewed and how

- **Reviewers:** two fresh AI agents (Claude Opus 5.5), in the orq-lite `critic` (technical) and `qa` roles ([prompts](https://github.com/collectiveai-team/orquesta-lite/tree/main/examples/governed-pack/pack-v6/prompts)). They did not run the first review. The team decided on 2026-12-04 that AI-agent reviews count as the independent review in `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md`.
- **Independence:** the agents ran in parallel and did not see each other's work. They were told not to accept PR descriptions, task checkboxes or the coordinating session's notes as evidence.
- **Reviewed revision:** `7bc4e17a32a7d4396995f694697ad8c4aaf7958f`, from a `git archive` snapshot. Both reviewers checked that all 519 tracked files matched the commit.
- **Upstream findings:** each reviewer carried forward the findings of the first review, with their original IDs and evidence, and marked each one resolved or open.
- **Result contract:** each agent wrote a `review-result@2` file, and `orq-lite flow check-result` printed `valid` for both.

## Decisions

| Role | H5 decision | review-result@2 | Scope-disposition register |
| --- | --- | --- | --- |
| Technical (`critic`) | **ACCEPT BOUNDED H5 WITH CONDITIONS** | complete, `warn` (two low findings open) | All 5 rows CONFIRM. Row 2's condition is met. |
| QA (`qa`) | **ACCEPT BOUNDED H5** | complete, `approve` | All 5 rows CONFIRM. The HTML 504 on an Events outage stays a known deviation under row 1. |

Both reviewers keep production cutover NO-GO.

## Findings

| ID | Severity | Re-review result |
| --- | --- | --- |
| F-001 (`H5-TKT-RACE-TESTS-NONDISCRIMINATING`) | medium | **Resolved.** Real code: each race test passed 10/10. Each test failed 10/10 under its own lock mutant, and every failure came from the lock-wait check. Under load the real code passed 40/40 runs. |
| F-002 = F-QA-01 | low | **Resolved.** A rejected bearer gets 401 with `WWW-Authenticate: Bearer` on the purchase routes and `/me/tickets`, with no writes. A non-customer gets 403. |
| F-003 = F-QA-02 | low | **Resolved.** The purchase's correlation ID appears with a duration in the Gateway, Identity, Events and Ticketing logs, in CI and in QA's own run. An unsafe incoming ID is replaced, not forwarded. |
| F-QA-03 | low | **Resolved.** The smoke and the Chromium UAT change a role and confirm it through Identity. |
| F-005 | low | Resolved in #110 (strict OpenSpec validation). |
| F-004 (`H5-ARCH-HEXAGONAL-PARTIAL`) | low | Open. Follow-up in [#114](https://github.com/CipollaLucas/ticketing-tp/issues/114). |
| `H5-TKT-ZONE-401-NO-CHALLENGE` (new) | low | Open at `7bc4e17`: `POST /api/v1/events/{id}/zones` answered 401 without `WWW-Authenticate`. Fixed in `3a4d480`; **resolved** in the follow-up at `478523c`. |

## Technical review conditions

1. Merge #110 before #115, or together with it, and get CI green on `main`.
2. Before the archive, add the Bearer challenge to the zone-creation 401s, or narrow the requirement. **Done** in `3a4d480`; the follow-up review confirms it.
3. Update the decision record; its row 1 still listed the Ticketing 403. **Done**; the follow-up review confirms it.
4. F-004 stays a follow-up in #114.

**Follow-up at `478523c`.** The same technical reviewer re-checked conditions 2 and 3 and reran its zone-401 reproduction and the Ticketing suite (128 passed on PostgreSQL 16.15). Results:
- `H5-TKT-ZONE-401-NO-CHALLENGE` is resolved.
- The H5 decision stays ACCEPT BOUNDED H5 WITH CONDITIONS, and the result stays `warn`, because F-004 is still open at low severity.
- The remaining conditions are merging #110 first and committing the OpenSpec archive in #115 before the merge.

Files: `technical-review-478523c.md`, `critic-478523c.json` (`valid`) and `critic-artifacts-478523c/`.

## Files

- `technical-review.md` and `critic.json`: the technical re-review and its result.
- `critic-artifacts/`: mutant patches and their 10-run results, failure logs, a lock diagnostic, the reproduction scripts for F-002, F-003 and the zone 401, the full suite log and the OpenSpec validation output. The downloaded CI job logs and copies of issue bodies were left out.
- `qa-review.md` and `qa.json`: the QA re-review and its result.
- `qa-artifacts/`: logs for the 15 CI steps rerun locally, `boundary-results.json`, `events-outage-results.json`, correlation logs, `script-deviations.diff` and three Chromium screenshots in `h5-browser/`.
- `lock-mutants.diff` and `lock-mutant-runs.txt`: the F-001 mutant runs recorded when the tests were written (task 1.4), 15 runs per mutant.

## Deviations in the QA run

- Vite ran on port 5183, because the local Legacy frontend holds 5173. The browser UAT ran from a copy with only its port changed.
- Three scripts ran from copies with only the Compose project name changed, and the restart step ran from a script copy.
