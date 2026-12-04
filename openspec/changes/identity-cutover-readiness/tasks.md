- [x] Inspect legacy user foreign keys for Events and Orders and separate Identity persistence.
- [x] Implement read-only comparison of user UUIDs and identity attributes.
- [x] Audit referenced owner/customer UUIDs and legacy session count.
- [x] Add tests for missing users, matching data, mismatched identities and orphan references.
- [x] Validate strict OpenSpec and full CI including Identity PostgreSQL. Evidence: [#40](https://github.com/CipollaLucas/ticketing-tp/pull/40): 6/6 checks green, including `identity` (PostgreSQL 16 service, Alembic and pytest) and `openspec` (`--strict`).

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Manually review local audit **before** any user backfill apply or legacy schema change. — Descoped 2026-12-04: no manual review of the local audit was recorded. No user backfill was applied anywhere, and the later Legacy schema change ([#44](https://github.com/CipollaLucas/ticketing-tp/pull/44)) relied on automated upgrade/downgrade tests.
- Separate PR: tested backup/restore and controlled schema/auth cutover with fail-closed role policy. — Descoped 2026-12-04: tested backup/restore was delivered in [#41](https://github.com/CipollaLucas/ticketing-tp/pull/41), [#97](https://github.com/CipollaLucas/ticketing-tp/pull/97), the schema change in [#44](https://github.com/CipollaLucas/ticketing-tp/pull/44) and fail-closed remote authorization in [#46](https://github.com/CipollaLucas/ticketing-tp/pull/46), but the controlled cutover of the Legacy runtime was not performed; production cutover is NO-GO ([docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md), [docs/H5-OPENSPEC-ARCHIVE-READINESS.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-OPENSPEC-ARCHIVE-READINESS.md) (Deliberately deferred scope)).
