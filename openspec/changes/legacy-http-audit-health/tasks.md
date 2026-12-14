## 1. Delivery

- [x] 1.1 Test default audit output and engine reuse
- [x] 1.2 Configure logging and use the shared engine
- [x] 1.3 Record verification

## Evidence

The audit and shared-engine regressions failed before the fix. After the fix the backend suite reported 181 passed and 18 skipped. Ruff and mypy passed. The subprocess test observes actual stderr using default logging. Docker Compose log collection was not exercised locally.
