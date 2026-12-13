# Tasks

- [x] Create isolated branch `chore/ticketing-ruff-format` from main
- [x] Apply `python -m ruff format .` to Ticketing (43 files reformatted)
- [x] Run Ruff lint locally (passed, as reported)
- [x] Run Ruff format check locally (45/45 passed, as reported)
- [x] Run mypy locally (20 source files, no errors, as reported)
- [x] Run local pytest (92 passed, 15 skipped, 1 warning, as reported)
- [x] Commit and push formatting-only paths; keep local `.gitignore` out
- [x] Inspect final changed-file diff for behavior modifications Evidence: on 2026-12-04, running `ruff format` (0.x) on `services/ticketing` at the parent of [#88](https://github.com/CipollaLucas/ticketing-tp/pull/88)'s merge commit `e10d305` reproduced its result exactly (43 files reformatted, 2 unchanged, no residual diff). Outside `openspec/`, the PR changed only `.py` files, so it carries no behavior modification.
- [x] Verify GitHub Actions including PostgreSQL-dependent tests Evidence: [#88](https://github.com/CipollaLucas/ticketing-tp/pull/88): 11/11 checks green, including `ticketing` (PostgreSQL 16 service, `pytest -q -rs`) and `h4-three-service-live`.
- [x] Archive change only after accepted PR and all required evidence Evidence: [#88](https://github.com/CipollaLucas/ticketing-tp/pull/88) was merged without a recorded review (see Descoped / deferred), so acceptance comes from the approval of [#110](https://github.com/CipollaLucas/ticketing-tp/pull/110); archived on 2026-12-04 via stage-i-openspec-closure ([#110](https://github.com/CipollaLucas/ticketing-tp/pull/110)); the archive reaches `main` only when that PR is approved and merged.

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Obtain human review and merge PR — Descoped 2026-12-04: merged in [#88](https://github.com/CipollaLucas/ticketing-tp/pull/88) on 2026-11-25; no GitHub review was recorded on the PR (merged by its author); independent acceptance comes from the approval of the stage-i-openspec-closure PR.
