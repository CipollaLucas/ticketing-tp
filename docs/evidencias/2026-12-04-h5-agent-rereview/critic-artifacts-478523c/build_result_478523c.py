import json, copy, os
D = "/tmp/claude-1000/s/932520922685/scratchpad/rereview-critic/"
A = D + "artifacts-478523c/"
prev = json.load(open(D + "critic.json"))
FU = "critic follow-up 2026-12-04 at 478523c (PR #115)"
common = ("Follow-up 478523c: full Ticketing suite 128 passed, ruff/mypy clean (artifacts-478523c/full-suite.log); "
          "CI run 47390873719 on 478523c (merge 723d2c0 into ca40c92) success 12/12")
add = {
 "H5-TKT-RACE-TESTS-NONDISCRIMINATING": [
   "Follow-up 478523c: race-test code and lock sites unchanged since 7bc4e17 (git diff 7bc4e17..478523c touches only DraftOwnerVerifier and the zone missing-bearer branch); re-run 5x each: real 3/3 passed every run; gate mutant 2 failed/1 passed every run; zone mutant 1 failed/2 passed every run (artifacts-478523c/race-mutants-5x.txt).",
   common + "; ticketing job 145243567011 -> 128 passed."],
 "H5-TKT-AUTH-401-MAPPED-403": [
   "Follow-up 478523c: artifacts/repro_f002_f003.py re-run -> RESULT OK, 17 PASS (artifacts-478523c/repro-f002-f003.log).",
   common + "; h5-gateway-stage-i job 145243566786 -> 'PASS: revoked customer token gets 401 with a *** from Ticketing'."],
 "H5-TKT-REQUEST-ID-EVENTS-HOP": [
   "Follow-up 478523c: repro_f002_f003.py -> purchase, inventory and zone hops still forward the sanitized ID (artifacts-478523c/repro-f002-f003.log).",
   common + "; h5-gateway-stage-i job 145243566786 -> purchase correlation PASS in h5-gateway, h3-identity, h3-events and h4-ticketing."],
 "H5-ARCH-HEXAGONAL-PARTIAL": [
   "Follow-up 478523c: still open by design; insert_zone remains in zone_configuration_http.py and both test_architecture.py module lists are unchanged; #114 open."],
 "H5-OPENSPEC-CHANGE-INVALID": [
   "Follow-up 478523c: openspec 2.3.0 validate --all --strict -> 25 passed, 0 failed (artifacts-478523c/openspec-validate.txt); CI openspec job 145243566477 -> 25 passed (strict) and 22 passed (archived). PR #110 still OPEN, not merged."],
 "F-QA-01": ["Follow-up 478523c: still resolved; see H5-TKT-AUTH-401-MAPPED-403 follow-up evidence."],
 "F-QA-02": ["Follow-up 478523c: still resolved; see H5-TKT-REQUEST-ID-EVENTS-HOP follow-up evidence."],
 "F-QA-03": [common + "; h5-gateway-stage-i job 145243566786 -> 'PASS: administrator role change observed through Identity and Events' and 'PASS: administrator changed a role in the UI and Identity reports the new role'."],
 "H5-TKT-ZONE-401-NO-CHALLENGE": [
   "Follow-up 478523c (commit 3a4d480): zone_configuration_http.py adds UNAUTHENTICATED = {**NO_STORE, WWW-Authenticate: Bearer}; missing bearer (:235) and Events 401 (:108-109) now raise 401 'Invalid or expired credentials' with it; Events 403 (:110-111) stays 403 'Access denied' with NO_STORE.",
   "Follow-up: artifacts/repro_zone_401.py on 478523c -> missing bearer 401 WWW-Authenticate='Bearer'; Events-rejected bearer 401 WWW-Authenticate='Bearer' (artifacts-478523c/repro-zone-401.log).",
   "Follow-up: artifacts-478523c/repro_zone_403_nowrite.py (real PostgreSQL session) -> Events 401 -> 401 with challenge; Events 403 -> 403 without challenge; (zones, sale_gates) counts unchanged (12, 14) -> (12, 14).",
   "Follow-up regression mutants, full Ticketing suite each (artifacts-478523c/zone-challenge-mutants.txt): missing-bearer 401 without challenge -> 1 failed; Events 401 without challenge -> 1 failed; Events 403 with challenge -> 1 failed (tests/test_zone_configuration_http.py).",
   common + "."],
}
findings = []
for f in prev["findings"]:
    g = copy.deepcopy(f)
    g["evidence"] = f["evidence"] + add[f["id"]]
    if FU not in g["origins"]:
        g["origins"] = f["origins"] + [FU]
    if f["id"] == "H5-TKT-ZONE-401-NO-CHALLENGE":
        g["state"] = "resolved"
        g["resolution"] = ("Resolved at 478523c by 3a4d480: POST /api/v1/events/{id}/zones now answers 401 with WWW-Authenticate: Bearer for a missing bearer and for a bearer Events rejects, and keeps 403 without a challenge for an authenticated non-owner; no write on either rejection. Verified by reproduction, three regression mutants killed by the new tests, and green CI run 47390873719. The remote-identity SHALL now holds for every bearer-protected public Ticketing route.")
    elif f["state"] == "resolved":
        g["resolution"] = f["resolution"] + " Re-verified at 478523c (see follow-up evidence)."
    findings.append(g)

result = {
 "version": 2, "status": "complete", "decision": "warn", "approved": False,
 "summary": ("Follow-up of PR #115 at 478523c. H5-TKT-ZONE-401-NO-CHALLENGE is resolved: zone creation answers 401 with WWW-Authenticate: Bearer for a missing or Events-rejected bearer, keeps 403 without it, writes nothing, and three regression mutants are killed. Condition 3 is met: the decision record's row 1 now names only the HTML 504 as a known deviation and records the 403 fix, and the formal rows quote the re-review decisions accurately. The copied technical-review.md, critic.json and critic artifacts are byte-identical to the reviewer's files. All earlier resolutions re-verified: 128 Ticketing tests pass, the lock mutants still fail, CI run 47390873719 is 12/12 green. Open: F-004 (low, #114). Remaining conditions: #110 must merge before or with #115, and the OpenSpec archive (task 7.1) must land in #115 before merge, because README and the decision record already describe H5 as archived and the README archive link does not resolve at 478523c. Team-facing decision: ACCEPT BOUNDED H5 WITH CONDITIONS; production cutover NO-GO."),
 "findings": findings,
 "limitations": [
  "README.md (two places) and docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md ('OpenSpec H5 archive: archived in #115 ...', checklist item) already state that h5-gateway-stage-i-cutover and microservices-hexagonal-migration are archived, but at 478523c both changes are still under openspec/changes/ and the README link openspec/changes/archive/2026-12-04-h5-gateway-stage-i-cutover/tasks.md does not resolve. The coordinator says the archive (task 7.1) follows in the same PR; recorded as a pre-merge condition, not as a product defect.",
  "PR #110 is still OPEN (mergedAt null); condition 1 (merge #110 before or with #115, green CI on main) is pending.",
  "Did not start the H5 compose stack; smoke, correlation, Chromium UAT and restart/restore steps for 478523c come from CI job 145243566786.",
  "Events and Identity suites not re-run locally (no change there since 7bc4e17); their CI jobs in run 47390873719 are green.",
  "Did not read or verify the QA re-review files copied into docs/evidencias/2026-12-04-h5-agent-rereview/ (qa.json, qa-review.md, qa-artifacts/) or the README's statements about QA.",
  "The repository copy of critic-artifacts omits the CI job logs and issue bodies (reproducible via gh); every other artifact file is byte-identical.",
  "Lock-probe robustness notes from the 7bc4e17 review (any ungranted lock accepted; theoretical 10 s budgets) still apply unchanged."
 ],
 "reviewed_revision": "478523cc713ba45a19acfd285b6dc598535c5752 (fix/h5-review-conditions, PR #115 head); git tree 4a58ff82f44aae5111a73312fa4180e534a0ce81; git archive snapshot matched 609/609 tracked blob hashes; sha256 of the git ls-tree blob listing = 96336488771a1b083f39c2efecdb7e8a0aabb0e7a4a7f99aa3f3481ede22713e; delta since previous review: 7bc4e17..478523c (3a4d480 code+tests, 478523c docs/evidence/tasks)",
 "evidence": prev["evidence"] + [
  "Follow-up: git archive 478523c | tar -x; git hash-object over 609 tracked files -> 0 mismatches",
  "Follow-up: git diff 7bc4e17..478523c -- services/ -> only zone_configuration_http.py (+UNAUTHENTICATED, 401 challenge on missing bearer and Events 401, Events 403 unchanged) and tests/test_zone_configuration_http.py (+missing-bearer header assertion, +parametrized 401/403 verifier test) (artifacts-478523c/code-diff.txt)",
  "Follow-up: uv venv 3.12 + install -e services/ticketing[dev] -> opentelemetry-api 1.45.3, fastapi 0.165.1; PostgreSQL 16.15 container rerev-critic-pg",
  "Follow-up: ruff check . -> exit 0; mypy ticketing_service -> exit 0; pytest -q -rs -> 128 passed, no skips (artifacts-478523c/full-suite.log)",
  "Follow-up: repro_zone_401.py -> both 401s carry WWW-Authenticate: Bearer; repro_zone_403_nowrite.py -> 401 with challenge, 403 without, no zone/gate rows written; repro_f002_f003.py -> RESULT OK 17 PASS",
  "Follow-up: zone challenge mutants Z-a/Z-b/Z-c -> 1 failed each (artifacts-478523c/zone-challenge-mutants.txt); lock mutants 5x -> gate 2 failed, zone 1 failed every run, real 3 passed every run (artifacts-478523c/race-mutants-5x.txt)",
  "Follow-up: openspec validate --all --strict (2.3.0) -> 25 passed, 0 failed",
  "Follow-up: gh run watch 47390873719 -> success; 12/12 jobs success (frontend, openspec, db-backup-restore, docker, h5-gateway-stage-i, h4-three-service-live, backend, identity, ticketing, h3-identity-events-contract, events, identity-contract); ticketing job 128 passed; h5 job purchase correlation and role-change PASS lines (artifacts-478523c/ci-*.log)",
  "Follow-up: cmp docs/evidencias/2026-12-04-h5-agent-rereview/{technical-review.md,critic.json} vs scratch originals -> identical (sha256 c3f5b91c..., 8f4583b6...); critic-artifacts/: 0 differing files, CI logs and issue bodies not copied",
  "Follow-up: git diff 7bc4e17..478523c -- docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md -> row 1 names only the HTML 504 as known deviation and records the 403 fix; row 2 records the condition met (#66); technical row quotes ACCEPT BOUNDED H5 WITH CONDITIONS and the four conditions accurately; production cutover NO-GO kept",
  "Follow-up: test -e openspec/changes/archive/2026-12-04-h5-gateway-stage-i-cutover/tasks.md at 478523c -> missing (README link broken until task 7.1); gh pr view 110 -> OPEN; gh pr view 115 -> OPEN draft, head 478523c",
  "Follow-up report: /tmp/claude-1000/s/932520922685/scratchpad/rereview-critic/technical-review-478523c.md; artifacts: /tmp/claude-1000/s/932520922685/scratchpad/rereview-critic/artifacts-478523c/"
 ]
}
for f, p in zip(result["findings"], prev["findings"]):
    assert f["evidence"][:len(p["evidence"])] == p["evidence"] and all(o in f["origins"] for o in p["origins"])
assert result["evidence"][:len(prev["evidence"])] == prev["evidence"]
tmp = D + "critic-478523c.json.tmp"
json.dump(result, open(tmp, "w"), indent=2, ensure_ascii=False)
os.replace(tmp, D + "critic-478523c.json")
print("ok", [(f["id"], f["state"]) for f in result["findings"]])
