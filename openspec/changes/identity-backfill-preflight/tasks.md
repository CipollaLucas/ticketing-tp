- [x] Audit legacy User, Events and Orders UUID references and Identity schema.
- [x] Build an offline, dry-run-by-default importer with source fingerprint and conflict detection.
- [x] Preserve UUIDs and password hashes but never copy AuthSession tokens.
- [x] Add tests for dry-run, apply, changed source, conflict, idempotence, unknown roles and same-DB rejection.
- [x] CI validates new tests and strict OpenSpec. Evidence: [#39](https://github.com/CipollaLucas/ticketing-tp/pull/39): 6/6 checks green, including `identity` and the `openspec` job that validates this change with `--strict`.

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Manual dry-run in Docker against the two local demo databases, without applying. — Descoped 2026-12-04: no manual dry-run was recorded. The dry-run, conflict and changed-source paths are covered by the automated tests of [#39](https://github.com/CipollaLucas/ticketing-tp/pull/39). The real backfill is deferred ([docs/H5-OPENSPEC-ARCHIVE-READINESS.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-OPENSPEC-ARCHIVE-READINESS.md) (Deliberately deferred scope)).
- Separate PR: migrate schema FKs and application authorization after a backup/restore and controlled cutover. — Descoped 2026-12-04: the schema FK decoupling was delivered in [#44](https://github.com/CipollaLucas/ticketing-tp/pull/44), backup/restore verification in [#41](https://github.com/CipollaLucas/ticketing-tp/pull/41), [#97](https://github.com/CipollaLucas/ticketing-tp/pull/97) and remote authorization in [#46](https://github.com/CipollaLucas/ticketing-tp/pull/46), but the controlled cutover of the Legacy runtime was not performed; production cutover is NO-GO ([docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md), [docs/H5-OPENSPEC-ARCHIVE-READINESS.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-OPENSPEC-ARCHIVE-READINESS.md) (Deliberately deferred scope)).
