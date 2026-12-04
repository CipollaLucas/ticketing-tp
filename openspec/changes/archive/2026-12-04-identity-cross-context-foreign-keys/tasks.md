- [x] Identify cross-context users foreign keys.
- [x] Implement reversible Alembic migration and ORM reference update.
- [x] Add upgrade/downgrade PostgreSQL and SQLite tests preserving existing IDs.
- [x] Validate OpenSpec and full CI including PostgreSQL purchase concurrency. Evidence: [#44](https://github.com/CipollaLucas/ticketing-tp/pull/44): 7/7 checks green, including `backend` (pytest with the PostgreSQL 16 purchase concurrency suites) and `openspec`.

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Approve local legacy DDL separately after backup and quiet window. — Descoped 2026-12-04: no separate approval was recorded. Migration `0005_external_identity_refs` is part of `main` and is applied by `alembic upgrade head` on each local Legacy database.
- Separate PR: remote-auth operational cutover and physical service separation. — Descoped 2026-12-04: physical service separation was delivered in the H5 runtime ([#84](https://github.com/CipollaLucas/ticketing-tp/pull/84), [#90](https://github.com/CipollaLucas/ticketing-tp/pull/90)), but the remote-auth operational cutover of Legacy was not performed; production cutover is NO-GO ([docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md)).
