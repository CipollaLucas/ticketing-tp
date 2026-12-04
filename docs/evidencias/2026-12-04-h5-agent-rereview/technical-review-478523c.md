# H5 technical re-review (critic): follow-up at `478523c`

This file adds to `technical-review.md` (the review at `7bc4e17`) and does not replace it.

## Follow-up at 478523c

**Revision:** `478523cc713ba45a19acfd285b6dc598535c5752`, tree `4a58ff8`. I took a fresh `git archive` snapshot, and all 609 tracked blobs matched. There are two new commits since `7bc4e17`:

- `3a4d480` changes code and tests;
- `478523c` changes docs, evidence and task checkboxes.

**H5 decision: ACCEPT BOUNDED H5 WITH CONDITIONS** (unchanged). The review-result decision is **`warn`**: one finding is still open, F-004 (low, #114). Production cutover stays **NO-GO**.

### What I ran

| Check | Result |
|---|---|
| `ruff check .` / `mypy ticketing_service` / `pytest -q -rs` (PostgreSQL 16.15, opentelemetry-api 1.45.3) | exit 0 / exit 0 / **128 passed**, 0 skipped |
| `repro_zone_401.py` | Missing bearer → 401 with `WWW-Authenticate: Bearer`. Bearer rejected by Events → 401 with `WWW-Authenticate: Bearer`. |
| `repro_zone_403_nowrite.py` (real DB session) | Events 401 → 401 with the challenge; Events 403 → 403 without it. No zone or gate rows written. |
| 3 regression mutants on the new code (full suite each) | All killed: 1 failure each |
| `repro_f002_f003.py` | RESULT OK, 17 PASS |
| The 3 race tests ×5: real code, gate mutant, zone mutant | Real 3/3 passed every run. Gate mutant: 2 failed every run. Zone mutant: 1 failed every run. |
| `openspec validate --all --strict` | 25 passed, 0 failed |
| CI run 47390873719 (merge `723d2c0`) | **success, 12/12 jobs**. 128 tests passed. Purchase correlation and role-change PASS lines present. |

### Verdicts

- **`H5-TKT-ZONE-401-NO-CHALLENGE`: resolved.** `zone_configuration_http.py` now sends `WWW-Authenticate: Bearer` for a missing bearer and for an Events 401, and leaves the Events 403 unchanged. The new tests fail if either header is removed, and also if the 403 gains a challenge. The remote-identity SHALL now holds for every bearer-protected public Ticketing route.
- **Condition 3 (decision record): met.**
  - Row 1 now lists only the HTML 504 as a known deviation and records the 403 fix.
  - Row 2 records that its condition was met through #66.
  - The technical row quotes my decision and all four conditions accurately.
  - NO-GO is preserved.
- **Copied deliverables.** `docs/evidencias/2026-12-04-h5-agent-rereview/technical-review.md` and `critic.json` are byte-identical to my files, and `critic-artifacts/` has no differing file. The CI logs and issue bodies were left out on purpose.
- **Unchanged.** F-001, F-002/F-QA-01, F-003/F-QA-02, F-QA-03 and F-005 stay resolved, re-verified above. F-004 stays open (low, #114).

### Remaining conditions

1. **Merge order.** Merge #110 before #115 or together with it, then get CI green on `main`. #110 is still OPEN.
2. **Archive before merge.** Commit the OpenSpec archive (task 7.1) in #115 before merging. At `478523c`, `README.md` and the decision record already say H5 and the umbrella change are archived, but both changes are still under `openspec/changes/`. The README link `openspec/changes/archive/2026-12-04-h5-gateway-stage-i-cutover/tasks.md` does not resolve yet. If #115 merged without 7.1, those statements would be false.
3. **F-004.** Stays a follow-up in #114.

### Limitations

- I did not run the H5 compose stack; those results come from CI job 145243566786.
- I did not re-run the Events and Identity suites locally. Their code has not changed since `7bc4e17`, and their CI jobs are green.
- I did not read or verify the QA re-review files copied into the repository.
