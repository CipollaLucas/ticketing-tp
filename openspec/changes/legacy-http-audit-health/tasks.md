## 1. Delivery

- [x] 1.1 Test default audit output and engine reuse
- [x] 1.2 Configure logging and use the shared engine
- [x] 1.3 Record verification

## Evidence

The audit and shared-engine regressions failed before the fix. After the fix the backend suite reported 181 passed and 18 skipped. Ruff and mypy passed. The subprocess test observes actual stderr using default logging. Docker Compose log collection was not exercised locally.

Review follow-up: the middleware regression for control characters in the request ID and path
failed before escaping and passed afterward (1 passed, 1 dependency deprecation warning). Ruff
passed on `app/main.py` and `tests/test_api.py`. The check used Python 3.12, FastAPI 0.168.0,
Starlette 1.10.0, and SQLAlchemy 2.1.10. The available HTTP test client hung, so the regression
invoked the middleware directly and the backend suite was not rerun for this follow-up.
