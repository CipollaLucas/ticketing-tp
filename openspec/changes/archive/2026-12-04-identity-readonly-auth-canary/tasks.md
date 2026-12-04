- [x] Add an explicit disabled-by-default Identity canary setting.
- [x] Implement a read-only handler using the HTTP Identity port.
- [x] Compare verified principal to local UUID, username and role without writing.
- [x] Add fail-closed tests for missing/revoked token, outage, drift and disabled flag.
- [x] Validate complete CI including PostgreSQL, Identity and cross-container contract. Evidence: [#43](https://github.com/CipollaLucas/ticketing-tp/pull/43): 7/7 checks green, including `backend` (PostgreSQL 16), `identity` and `identity-contract`.

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Verify canary manually in local Docker with a migrated account. — Descoped 2026-12-04: no manual canary check was recorded, and no migrated account exists because the backfill is deferred ([docs/H5-OPENSPEC-ARCHIVE-READINESS.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-OPENSPEC-ARCHIVE-READINESS.md) (Deliberately deferred scope)). The canary's fail-closed behavior is covered by the automated tests of [#43](https://github.com/CipollaLucas/ticketing-tp/pull/43).
- Separate PR: tested runtime authorization cutover and removal of cross-service user FKs. — Descoped 2026-12-04: the cross-service user FKs were removed in [#44](https://github.com/CipollaLucas/ticketing-tp/pull/44) and remote authorization was tested in [#46](https://github.com/CipollaLucas/ticketing-tp/pull/46) and in the H5 gateway runtime ([#84](https://github.com/CipollaLucas/ticketing-tp/pull/84), [#94](https://github.com/CipollaLucas/ticketing-tp/pull/94)), but the controlled cutover of the Legacy runtime was not performed; production cutover is NO-GO ([docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md), [docs/H5-OPENSPEC-ARCHIVE-READINESS.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-OPENSPEC-ARCHIVE-READINESS.md) (Deliberately deferred scope)).
