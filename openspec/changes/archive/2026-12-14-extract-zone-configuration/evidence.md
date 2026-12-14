# Verification for issue #114

## Application and HTTP behavior

The new writer-fake test initially failed to collect because the use case did not exist. After implementation, the Ticketing suite passed with a disposable PostgreSQL database (168 passed, one dependency deprecation warning). The suite includes SQLite HTTP contract checks, pure use-case tests and a PostgreSQL race that observes the zone writer waiting on the gate lock. The Events suite passed against a second disposable PostgreSQL database (191 passed, three dependency deprecation warnings).

Commands run from each service with DATABASE_URL and TEST_POSTGRES_URL pointing to its database: `python -m pytest -q -rs`, `ruff check .`, and `mypy ticketing_service` or `mypy events_service`. Both Ruff and mypy passed. Local runtime: Python 3.13, PostgreSQL 17.

## Architecture mutants

Applied each hunk from the [reviewer's patch](../../../../docs/evidencias/2026-12-04-h5-agent-review/critic-artifacts/architecture-mutants.diff) to its corresponding file. Ran `python -m pytest -q tests/test_architecture.py` from that service before restoring the original source.

| Mutated module | Failure with mutation | After restoring |
| --- | --- | --- |
| Events publication.py | test_hexagonal_boundaries, 1 failed | 1 passed |
| Ticketing no_sales_close.py | test_domain_and_application_have_no_infrastructure_imports, 1 failed | 1 passed |

## OpenSpec

`npx --yes @fission-ai/openspec@2.1.1 validate --all --strict --no-interactive` passed all 29 items.
