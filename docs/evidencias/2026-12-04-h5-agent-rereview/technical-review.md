# H5 technical re-review (critic) — PR #115 at `7bc4e17`

**Reviewed revision:** `7bc4e17a32a7d4396995f694697ad8c4aaf7958f` (`fix/h5-review-conditions`, draft PR #115). Git tree `215c104`. I reviewed it from a `git archive` snapshot, and all 519 tracked blob hashes matched before and after every run. The H5 diff reviewed is `ddaa1e1..7bc4e17`. The tree also contains #110's head `ddaa1e1`, which is still unmerged.

**H5 decision: ACCEPT BOUNDED H5 WITH CONDITIONS.** The review-result decision is `warn`: two low findings are open and nothing is medium or higher. Production cutover stays **NO-GO**.

## What I ran (real results)

| Check | Result |
|---|---|
| Environment: `uv venv --python 3.12` with `-e services/ticketing[dev]` | Python 3.12.13; **opentelemetry-api 1.45.3** (the `<1.46` pin works) |
| Disposable `postgres:16-alpine` (16.15) on 127.0.0.1:55491; `TEST_POSTGRES_URL` = `DATABASE_URL` | — |
| `ruff check .` / `mypy ticketing_service` / `pytest -q -rs` | exit 0 / exit 0 / **126 passed, 0 skipped** |
| The 3 race tests ×10 on real code, gate mutant and zone mutant (the original `lock-mutants.diff`, one mutant per scratch copy) | See the F-001 table |
| Instrumented probe: which lock the competitor waits on | Always a `transactionid ShareLock`, with `pg_blocking_pids` = the holder |
| Stress: 24 busy loops, plus 4 workers × 10 runs of the 3 race tests on real code | **40/40 runs passed** (120 executions) |
| `repro_f002_f003.py`: real app, middleware and PostgreSQL; only the outbound httpx is mocked | 17/17 PASS |
| 7 regression mutants of the F-002/F-003 code, full suite each | All killed (2, 4, 2, 6, 1, 1, 1 failures) |
| `repro_zone_401.py` | Zone creation returns 401 **without** `WWW-Authenticate` (new finding) |
| `openspec validate --all --strict` (CLI 2.3.0) | 25 passed, 0 failed |
| CI run 47388276636 (merge `5677bfa` = 7bc4e17 into main) | **success, 12/12 jobs** |

### F-001 mutant runs (pass/fail out of 10)

| Test | real | gate mutant | zone mutant |
|---|---|---|---|
| `test_purchase_holds_same_gate_lock_until_commit_before_close` | 10/0 | **0/10** | 10/0 |
| `test_purchase_commits_first_no_sales_close_refuses_and_keeps_gate_open` | 10/0 | **0/10** | 10/0 |
| `test_gate_open_wins_over_zone_creation_without_reset` | 10/0 | 10/0 | **0/10** |

All 30 mutant failures were raised by the probe (`lock_wait.py:66`, "returned without ever waiting"), before the holder was released. My runs agree with the coordinator's 15× record.

**Is the probe sound?** The competitor reports `pg_backend_pid()` from the same session and transaction that then runs the operation, so the PID cannot belong to another connection. Zones and orders have no FK to `sale_gates`, and the close/zone paths take no other conflicting lock. Without the gate `FOR UPDATE`, nothing else can make the competitor wait, so the probe cannot pass vacuously in these scenarios. The final-state assertions are still there: a competitor that waits but has already read stale state would still fail.

Two robustness notes, neither a defect:
- The probe accepts *any* ungranted lock. Checking `pg_blocking_pids(pid)` against the holder would make it stricter.
- The timing budgets interact in theory: the holder waits at most 10 s, while the probe can spend 10 s getting the PID and another 10 s waiting. I never observed this under saturation.

## Per-finding verdicts

| ID | Origin | Sev. | State | Verification |
|---|---|---|---|---|
| F-001 `H5-TKT-RACE-TESTS-NONDISCRIMINATING` | critic | medium | **resolved** | Mutant table above, lock diagnosis, stress run, CI 126 passed |
| F-002 `H5-TKT-AUTH-401-MAPPED-403` | critic | low | **resolved** | Rejected bearer → 401 + `WWW-Authenticate: Bearer` on all 3 endpoints. Non-customer → 403 without the header. Order, ticket and stock counts unchanged. Mutants killed. CI smoke asserts 401 + header after logout. |
| F-003 `H5-TKT-REQUEST-ID-EVENTS-HOP` | critic | low | **resolved** | The sanitized or generated ID reaches Identity and Events on purchase, and Events on inventory and zone creation. Mutants killed. CI `verify_h5_correlation.py` passes for the purchase in gateway, identity, events and ticketing. |
| F-004 `H5-ARCH-HEXAGONAL-PARTIAL` | critic | low | **open** | Unchanged by design (a Non-Goal). Tracked in #114. |
| F-005 `H5-OPENSPEC-CHANGE-INVALID` | critic | low | **resolved** (in the reviewed tree) | Strict validation passes locally and in CI (2.1.1), and CI validates `--all`. The fix comes from #110, which is not merged yet. |
| F-QA-01 | qa | low | **resolved** | Same defect as F-002 |
| F-QA-02 | qa | low | **resolved** | Same defect as F-003 |
| F-QA-03 | qa | low | **resolved** | The smoke promotes a disposable account, checks `/auth/me` and the owner route, then restores it. The Chromium UAT changes the role through the UI form and then confirms `/auth/me` = `event_owner` for the probe. Both PASS lines are in the CI log. |
| **New** `H5-TKT-ZONE-401-NO-CHALLENGE` | this review | low | **open** | `POST /api/v1/events/{id}/zones` returns 401 without `WWW-Authenticate`, both for a missing bearer and for a bearer Events rejects. The new remote-identity SHALL ("Ticketing's public endpoints SHALL answer 401 with a `WWW-Authenticate: Bearer` challenge…") is worded broadly enough to cover it. React keys on the status, so there is no user harm. |

**Spec condition (row 2):** met. The "tested runbook / safe rollback" clause is gone from the H5 delta. The deferral is recorded in H5 `tasks.md` and in a comment on #66. Two scenarios were added: purchase correlation, and an administrator changing a role.

## Conditions

1. **Before merge:** merge #110 first, or merge #115 including #110's commits, and get green CI on `main`. F-005's fix and the otel pin live in #110.
2. **Before archive:** close `H5-TKT-ZONE-401-NO-CHALLENGE` in one of two ways. Either add `WWW-Authenticate: Bearer` to the zone-creation 401s (`zone_configuration_http.py:231` and `:106-107`), or narrow the SHALL to the purchase and ticket-list endpoints. Otherwise the archived spec claims a contract that one public Ticketing route does not meet.
3. **Before archive:** update `docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md` (task 6.4). Row 1 still lists the Ticketing 403 as a known deviation; that is now fixed. The HTML 504 on an Events outage remains a known deviation.
4. **Follow-up, not blocking:** F-004 in #114.

## Scope dispositions (`H5-TECHNICAL-ACCEPTANCE-DECISION.md`)

| Row | View |
|---|---|
| 1. Error/response parity, URL fuzzing | **CONFIRM.** The 403 deviation is fixed. The remaining known deviations are the HTML 504 on an Events outage and the new low zone-creation finding. |
| 2. Cutover/backfill/rollback dry-run | **CONFIRM.** The OpenSpec condition is now met (the clause moved to #66). |
| 3. Restored-cluster equality | **CONFIRM** (unchanged) |
| 4. TCP disconnect / crash at commit | **CONFIRM** (unchanged) |
| 5. Production rollout / live commerce | **CONFIRM:** excluded; NO-GO |

## Limitations

- I did not start the H5 compose stack. The smoke, correlation, UAT, restart, restore and abort results come from CI job 145234415165, not from local runs.
- I did not re-run the Events and Identity suites locally: nothing in that code changed in this diff, and their CI jobs are green.
- My local OpenSpec CLI is 2.3.0, while CI uses 2.1.1. Both report 25 passed.
- The H5 requirement title still says "reversible" while its SHALL now only says "disabled by default". The #99 abort guard and dry run on synthetic data partly support that title, so I note it here rather than as a finding.
- PR #115 targets `main`, not #110's branch as task 6.2 planned, so its diff includes #110's commits.
- I did not review or use the QA re-review.

Artifacts (mutant logs, reproduction scripts, CI logs) are in `/tmp/claude-1000/s/932520922685/scratchpad/rereview-critic/artifacts/`.
