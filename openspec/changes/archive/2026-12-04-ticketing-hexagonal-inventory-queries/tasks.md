- [x] Define pure inventory creation and read application contracts.
- [x] Implement SQLAlchemy inventory adapter with event locks and ownership checks.
- [x] Replace inventory router persistence with use case calls.
- [x] Define order/ticket read query port and SQLAlchemy adapter.
- [x] Replace purchase read routes with query use cases.
- [x] Add tests of inventory and query orchestration with fake adapters.
- [x] Run strict OpenSpec, Ruff, mypy, SQLite and PostgreSQL concurrent suites. Evidence: CI 4/4 green on [#36](https://github.com/CipollaLucas/ticketing-tp/pull/36): `openspec` job (this change with `--strict`) and `backend` job (`ruff check`, `mypy app`, `pytest` with the SQLite suites and the PostgreSQL 16 concurrency suites).

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Review and merge after CI verification. — Descoped 2026-12-04: merged in [#36](https://github.com/CipollaLucas/ticketing-tp/pull/36) on 2026-11-24 after green CI; no GitHub review was recorded on the PR (merged by its author); independent acceptance comes from the approval of the stage-i-openspec-closure PR.
