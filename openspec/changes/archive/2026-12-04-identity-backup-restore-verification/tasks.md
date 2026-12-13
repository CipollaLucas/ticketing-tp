- [x] Build two independent pg_dump operations using binary-safe output.
- [x] Restore archives in disposable offline PostgreSQL 16 containers.
- [x] Verify critical table counts, archive SHA-256 and local manifest.
- [x] Ensure no destructive operations on source DBs and Git-ignore backup files.
- [x] Run CI smoke on temporary databases and validate OpenSpec. Evidence: [#41](https://github.com/CipollaLucas/ticketing-tp/pull/41): 7/7 checks green, including the `db-backup-restore` job (temporary PostgreSQL databases) and `openspec` (`--strict`); restore diagnostics hardened in [#42](https://github.com/CipollaLucas/ticketing-tp/pull/42).

## Descoped / deferred

Recorded by stage-i-openspec-closure. These items are not done; they are listed with the reason and the evidence that exists.

- Run actual local backup/restore verification and retain evidence. — Descoped 2026-12-04: no backup of a real local database was retained; backup files are git-ignored by design. [#97](https://github.com/CipollaLucas/ticketing-tp/pull/97) later verified isolated dump/restore of the three service databases in CI (SHA-256 and table counts).
- Only after independent manual approval, revisit Identity backfill; no apply in this change. — Descoped 2026-12-04: the backfill was not revisited and no apply happened in this change. The real backfill remains deferred ([docs/H5-OPENSPEC-ARCHIVE-READINESS.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/H5-OPENSPEC-ARCHIVE-READINESS.md) (Deliberately deferred scope)).
