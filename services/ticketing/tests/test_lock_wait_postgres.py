"""The race tests' lock-wait probe fails for a competitor that never waits.

Only disposable TEST_POSTGRES_URL databases are accepted; skipped otherwise.
"""

import os
from concurrent.futures import Future
from queue import Queue
from time import monotonic

import pytest
from lock_wait import report_pid_then_run, reported_pid, wait_until_waiting_on_lock
from sqlalchemy import create_engine, text

URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Disposable PostgreSQL not configured")


def test_probe_raises_for_an_idle_session_that_never_waits():
    assert URL is not None
    engine = create_engine(URL)
    try:
        pids: Queue[int] = Queue()
        # The session stays open (idle in transaction) while the probe runs.
        with engine.connect() as idle:
            pids.put(idle.scalar(text("SELECT pg_backend_pid()")))
            started = monotonic()
            with pytest.raises(AssertionError, match="sale-gate row lock"):
                wait_until_waiting_on_lock(engine, reported_pid(pids), timeout=0.5)
            assert 0.5 <= monotonic() - started < 5
    finally:
        engine.dispose()


def test_probe_raises_as_soon_as_the_competitor_finished_without_waiting():
    assert URL is not None
    engine = create_engine(URL)
    try:
        pids: Queue[int] = Queue()
        finished: Future[int] = Future()
        finished.set_result(report_pid_then_run(engine, pids, lambda db: 1))
        started = monotonic()
        with pytest.raises(AssertionError, match="returned without ever waiting"):
            wait_until_waiting_on_lock(engine, reported_pid(pids), competitor=finished)
        assert monotonic() - started < 5
    finally:
        engine.dispose()
