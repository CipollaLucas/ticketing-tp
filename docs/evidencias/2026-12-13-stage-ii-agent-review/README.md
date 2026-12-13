# Stage II independent review by AI agents (2026-12-13)

Change: `stage-ii-recommendations-cache`, task 9.3, PR #117. This folder holds the technical and QA reviews of the Stage II pull request (Recommendations service, hybrid ranking and the three-layer cache), and the record of how each finding was handled.

## Who reviewed and how

- **Reviewers:** two AI agents (Claude Opus 5.5), requested by the team. They are not human team members. As on 2026-12-04 ([the H5 review](../2026-12-04-h5-agent-review/README.md)), the team counts AI-agent reviews as independent technical and QA reviews; they do not replace the human reviewers the course may ask for.
- **Roles:** the `critic` role (technical review) and the `qa` role from the orq-lite governed pack. Each agent got its role contract and pointers to the code, the OpenSpec change, CI and documents, not the conclusions of the implementation.
- **Independence:** the agents ran in parallel and did not see each other's work.
- **Reviewed revision:** `4182dd3c9ca1e373adca81cf579d5ea0978b70a6` (`feat/stage-ii-recommendations-cache`, the head of PR #117 at that time; CI was green on it), from a `git archive` snapshot. Both reviewers verified the snapshot against the commit (760 of 760 tracked blobs matched, before and after their runs).
- **Result contract:** each agent wrote a `review-result@2` file (`critic.json`, `qa.json`), and `orq-lite flow check-result` printed `valid` for both.

## Decisions

| Role | Decision | Findings |
| --- | --- | --- |
| Technical (`critic`) | **ACCEPT WITH CONDITIONS.** No defect in the ranking, the list cache, ETag and 304 handling, the Ticketing signal routes, Identity fail-closed or log hygiene; local gates reproduced CI (Recommendations 697, Ticketing 164, Events 191, 0 skipped) and 43 of 45 mutation spot checks were killed. | 3 low |
| QA (`qa`) | **ACCEPT WITH CONDITIONS.** The demo guide reproduces as written; Stage II smoke 48/48 without the model and 50/50 with it, fault script 26/26, five-log correlation, CI browser UAT PASS; 68 of 71 delta-spec scenarios PASS under its own checks (3 unit-level only). | 4 low |

No critical, high or medium finding. Both reviewers keep production cutover NO-GO.

## Findings, consolidated

| ID | Severity | Summary | Status |
| --- | --- | --- | --- |
| `S2-GW-CACHE-HIT-STALE-REQUEST-ID` (critic) | low | A Gateway cache HIT or 304 replays the `X-Request-ID` of the request that filled the entry, not the Gateway's own id for this request. | Fixed in `8002dd8`: the cached locations hide the stored header and set `$request_id`; contract check and tests; isolated nginx probe, [13-review-fixes.md](../2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md) section 1. |
| `S2-REC-OWNED-EVENT-BEYOND-50-PURCHASES` (critic) | low | "SHALL NOT recommend an event the customer holds tickets for" holds only for the 50 most recent purchased events (`PURCHASES_LIMIT`); documented in design D4 and ADR-0016 but not in the spec. | Fixed in `7d611ad` and `692c5d2` by qualifying the spec (the team's ruling: no code change), design D4, tasks.md deferred list, ENTREGA and the evidence README; a test documents the limit. |
| `S2-REC-FINGERPRINT-MODEL-UNTESTED` (critic) | low | The embedding model id in the list fingerprint was not covered by any test (the mutant survived). | Fixed in `d9c02cf`: `test_another_embedding_model_is_a_miss`, checked by removing the model from the fingerprint (the test then fails). |
| F-QA-01 | low | Identity authentication responses (`/auth/me`, register, logout, 401s, admin role) lacked the `Cache-Control: no-store` that the caching-policy spec requires. | Fixed in `13a84fe`: a middleware sets `no-store` on every `/api/v1` response of Identity, errors included; 4 tests. |
| F-QA-02 | low | The recommendations section overflows the page at widths up to 980 px. | Fixed by the frontend work in `61e0ebd`, [12-qa-frontend-fixes.md](../2026-12-12-stage-ii-recommendations-cache/12-qa-frontend-fixes.md) (evidence `97fa5d7`). |
| F-QA-03 | low | A preferences load failure is shown as a failed save. | Fixed in `3d3b404`, same evidence file. |
| F-QA-04 | low | `reindex` shares the 3 s per-request embedding timeout, so on a loaded CPU every batch times out. | Fixed in `1ed1451`: `EMBEDDING_REINDEX_TIMEOUT_SECONDS` (default 60), used only by `reindex`; documented in the demo guide troubleshooting. |

The fixes were verified locally (counts in [13-review-fixes.md](../2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md)) and then by the scoped re-review described below; nothing ran on GitHub for them yet.

Two task reviews of the same branch, made by the controller of the implementation (not part of this record), produced further fixes that are listed in the same evidence file: the 10.1 evaluation wording and design D13, and a 1 s deadline reserve so that a hung Ticketing cannot starve the catalog call (`21faf8e`).

## What this review does and does not cover

- The reviewers reviewed `4182dd3`. The later commits (the 10.1 evaluation, the hardening unit with the warm-up, `/ready` and the request deadline, and the fixes above) are covered by the task reviews of those units and by a scoped re-review, recorded next. Task 9.3 is not ticked here: the controller ticks it after a final confirmation of the one fix that re-review asked for, once the PR and its CI exist.
- **Scoped re-review.** A scoped re-review (an AI agent, 2026-12-13, on the range `4182dd3..a3dc7e5`) verified each fix by reverting the changed lines in a scratch copy, re-ran ruff, mypy and pytest (Recommendations 780 passed with PostgreSQL and Redis), Identity (34 passed), the scripts tests (115), vitest (73), `tsc`, `eslint` and `openspec validate --strict` (valid), and ran the live H5 stack with rebuilt images: Stage II smoke 48/48 without a model, the Stage I smoke, the fault script 26/26, and the correlation check including the five logs. It also saw Identity authentication responses carry `Cache-Control: no-store` through the Gateway, and three cache HITs return three distinct current `X-Request-ID` values, each present in the Gateway log. Its verdict was NEEDS FIXES for one documentation defect only (section 11 of `tasks.md` had been inserted inside the header bullet "Unfinished work"); that defect is fixed in the commit that records this paragraph, and a final confirmation of that one fix is the controller's quick check.
- **QA latency caveat.** The embedding latency figures with the real model in the QA review (`qa-artifacts/embed-latency-cpu-contended.log`, `qa-artifacts/qa-latency-cpu-contended.log`) were taken while another process was loading the CPU, as the QA agent noted. Read them as a worst case, not as the service's speed; the uncontended figures are in `spike-embeddings.md`.
- The demo data is synthetic, and neither agent evaluated real-user recommendation quality.

## Files

- `technical-review.md` and `critic.json`: the technical review and its `review-result@2` result.
- `qa-review.md` and `qa.json`: the QA review and its result.
- `critic-artifacts/`: the Gateway probe (`gateway_probe.sh`, `gateway-stub-upstreams.conf`, `gateway-probe.log`), the 50-purchase reproduction (`repro_purchase_limit.py`, `.log`), and the mutation checks (`mutate.py`, `mutation-results.txt`).
- `qa-artifacts/`: the QA run logs and probes, the browser checks and screenshots, and the scans of the run.

These files are the reviewers' record and were committed unchanged; this README is the only file that was added to the folder by the team.

## Secrets scan of this folder

Run from this folder on 2026-12-13 over every file (the same command as in the [Stage II evidence README](../2026-12-12-stage-ii-recommendations-cache/README.md), with the patterns bracketed so this README does not match itself):

```
grep -rEin 'passw[o]rd=|toke[n]=|secre[t]=|api[_-]?ke[y]|bearer [a-z0-9]|ey[J]|[0-9a-f]{64}' .
```

Real result: 123 matches in the 134 files of the reviewers' record (a rerun with this README included adds one more, this paragraph, which quotes the word for the authentication scheme); every match was read and none is a secret. They are: git commit and tree ids and `sha256` image or model digests (`reviewed_revision`, `lstree`, `step04*` build logs, Ollama model blobs); the word "Bearer" in test names and in `WWW-Authenticate: Bearer` assertions; `token=` as a Python keyword argument in the QA probe scripts (the value is a variable); `openssl rand` calls that generate the throwaway secrets at run time, with no value written; and deliberately fake values (`probe-not-a-token`, `inventado`, `wrong-password-xyz`). A second, targeted scan found no JWT-style value, no `*_TOKEN=`, `*_PASSWORD=` or `*_SECRET=` assignment with a literal value, no private key block and no cloud or GitHub key pattern, and no e-mail address. The QA agent's own scan of its run is `qa-artifacts/secret-scan.log`: the five run secrets appear in 0 files and 0 container log lines.
