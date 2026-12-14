## Implementation

- [x] Reproduce the unequal-sales regression and cover text-only and purchase-history inputs.
- [x] Apply lexical precedence to pool admission and MMR selection.
- [x] Verify dense ranking and run the Recommendations checks. Record evidence.

## Delivery

- [x] Open a pull request and link it to issue #120: [PR #124](https://github.com/CipollaLucas/ticketing-tp/pull/124).
- [x] Obtain review and verify required CI before archive: approved by jansaldo; [CI 49241583370](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49241583370) succeeded on final head `461d78a`.

## Local verification

- Before the fix the targeted regression run returned three failures, each placing football first, and one passing dense control.
- After the fix all 81 domain ranking tests passed. The complete Recommendations suite returned 750 passed, 34 skipped and one Starlette deprecation warning on Python 3.13.
- The seeded `demo-jazz` customer received jazz-guitarras, jazz-blues-club and jazz-latino-festival first for “Busco jazz en vivo”. The first five events for the cold-start customer with the same preference were jazz listings.
- A controlled dense signal ranked the saxophone listing ahead of the literal jazz match. A live embedding provider was not measured.
- Ruff lint passed, both edited Python files passed the format check, and the CI mypy command passed across 68 files. A service-wide format check flagged five untouched files.
- Strict OpenSpec validation passed for this change.
