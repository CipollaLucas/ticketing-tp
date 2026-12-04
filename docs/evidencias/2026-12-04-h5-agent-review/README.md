# H5 independent review by AI agents (2026-12-04)

Change: `stage-i-openspec-closure`, task 4.9. This folder holds the technical and QA reviews that `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md` asks for.

## Who reviewed and how

- **Reviewers:** two AI agents (Claude Opus 5.5), requested by the team. They are not human team members. On 2026-12-04 the team (jansaldo) decided that these reviews count as the "independent technical/QA reviewers" of the decision record.
- **Roles:** the `critic` role (technical review) and the `qa` role from the orq-lite governed pack ([prompts](https://github.com/collectiveai-team/orquesta-lite/tree/main/examples/governed-pack/pack-v6/prompts)). Each agent got its role contract, the decision record and pointers to code, CI and documents.
- **Independence:** the agents ran in parallel and did not see each other's work. They were told not to use the project owner's acceptance of 2026-11-25 or PR #110 as evidence.
- **Reviewed revision:** `main` at `ca40c925c7ff23d4410396810d5db32f0dd764a2` (PR #109), from a `git archive` snapshot. Both reviewers checked that the snapshot matched the commit.
- **Result contract:** each agent wrote a `review-result@2` file, and `orq-lite flow check-result` printed `valid` for both.

## Decisions

| Role | Decision | Scope-disposition register |
| --- | --- | --- |
| Technical (`critic`) | **REQUIRE MORE TESTS (narrow).** It found no product correctness defect. The decision becomes ACCEPT BOUNDED H5 WITH CONDITIONS once F-001 is fixed. | All 5 rows CONFIRM |
| QA (`qa`) | **ACCEPT BOUNDED H5 WITH CONDITIONS.** All 19 run steps exited 0. | All 5 rows CONFIRM |

Both reviewers keep production cutover NO-GO.

## Findings, consolidated

| ID | Severity | Summary | Status at this commit |
| --- | --- | --- | --- |
| F-001 | medium | The PostgreSQL race tests still pass when either gate-row `FOR UPDATE` is removed: the purchase lock, or the zone-creation lock. | Open, blocks acceptance. Tracked in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112). |
| F-002 = F-QA-01 | low | Ticketing answers 403 instead of 401 when Identity rejects the bearer, on purchase and `/me/tickets`. | Open, [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112) |
| F-003 = F-QA-02 | low | Ticketing does not forward `X-Request-ID` to Events, so the Events hop of a purchase is not correlated. | Open, [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112) |
| F-QA-03 | low | The administrator journey in CI checks a heading and a role change from customer to customer. | Open, [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112) |
| F-004 | low | Zone configuration writes from the HTTP adapter, and the architecture tests miss two core modules. | Open, follow-up in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112) |
| F-005 | low | The H5 OpenSpec change failed `validate --strict`, and CI did not validate it. | Resolved in PR #110: the delta was restructured, and CI runs `validate --all --strict`. |
| (observation) | — | ADR-0005, ADR-0011 and ADR-0013 status lines were stale on `main`. | Resolved in PR #110: dated status lines were added. |

The orchestrating session re-read the code behind F-001, F-002 and F-QA-03 and confirms the locations and the mechanism. It did not re-run the mutants.

## Consequence

The technical review did not accept H5, so `h5-gateway-stage-i-cutover` and `microservices-hexagonal-migration` stay active in OpenSpec. Their archive waits for F-001 and the archive conditions in [#112](https://github.com/CipollaLucas/ticketing-tp/issues/112).

## Files

- `technical-review.md` and `critic.json`: the technical review and its `review-result@2` result.
- `qa-review.md` and `qa.json`: the QA review and its result.
- `qa-artifacts/`: the QA run logs, `boundary-results.json`, `script-deviations.diff` and four Chromium screenshots in `h5-browser/`. Two environment logs were left out: `step02-build.log` (Docker build output) and `pw-install.log` (Playwright download).
- `critic-artifacts/`: the reproduction scripts `repro_locks.py` and `repro_ticketing_http.py`, the lock mutants (`lock-mutants.diff`), the result of 15 test runs per mutant (`lock-mutant-runs.txt`) and the architecture-test mutants (`architecture-mutants.diff`).

The technical review cites scratch paths under `work/`. Their committed equivalents are in `critic-artifacts/`. The full mutant trees and the downloaded CI job logs were not committed.

## Deviations from CI in the QA run

These are recorded in `qa-review.md` and `qa-artifacts/script-deviations.diff`:

- Vite ran on port 5183, because the local Legacy frontend held 5173. The browser UAT ran from a copy with only its port changed.
- Three scripts ran from copies with only the Compose project name changed.
