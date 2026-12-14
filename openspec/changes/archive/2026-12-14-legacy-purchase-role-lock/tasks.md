## Implementation

- [x] Recover revocation-first and replay scenarios from #48.
- [x] Exercise rollback of a flushed write and purchase-first ordering.
- [x] Record both authorities in ADR-0014 and update ADR-0011.
- [x] Run PostgreSQL tests, Ruff and OpenSpec validation and record results.

## Local verification

PostgreSQL 17 ran in a disposable cluster. Each test used a fresh schema via the existing fixture.

- `pytest -q tests/test_purchase_authority_contract.py` — 4 passed.
- `pytest -q` in backend — 201 passed with one Starlette TestClient deprecation warning.
- `ruff check --select I --fix tests/test_purchase_authority_contract.py` corrected one import block. `ruff check .` passed.
- `mypy app` — no issues in 27 source files.
- OpenSpec 2.1.1 strict validation of all active changes and specifications — 29 passed.
- Removing the explicit rollback caused the prior-write test to fail because the session still had an open transaction after denial. Removing the customer row lock caused the purchase-first test to fail because the role updater did not wait on the purchase. Both temporary mutations were reverted before the full suite.

## Delivery verification

[PR #125](https://github.com/CipollaLucas/ticketing-tp/pull/125) was approved by jansaldo and merged. [CI 49241680839](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49241680839) succeeded on final head `7c1ada2`.
