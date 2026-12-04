- [x] Define real Unit of Work Protocol and persistence-agnostic receipt.
- [x] Implement use case with lock, replay, allocation, commit and rollback.
- [x] Move transaction/locks/SQL into outbound SQLAlchemy adapter.
- [x] Reduce FastAPI purchase router to HTTP translation and adapter wiring.
- [x] Add fake-port unit tests for first purchase, replay, conflict and rollback.
- [x] Validate OpenSpec strict and CI 4/4 including PostgreSQL concurrency tests (run 45440465298; 155 tests).

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Merge after review and run local full PostgreSQL suite. — Descoped 2026-12-04: merged in [#35](https://github.com/CipollaLucas/ticketing-tp/pull/35) on 2026-11-24 with CI 4/4 green; the `backend` job runs the full pytest suite against a PostgreSQL 16 service. no GitHub review was recorded on the PR (merged by its author); independent acceptance comes from the approval of the stage-i-openspec-closure PR, and no local run was retained.
