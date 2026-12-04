"""Prove that a race test's competitor waits on the sale-gate row lock.

The competitor reports its PostgreSQL backend PID from the same session and
transaction that it then uses for the operation under test. The test polls
``pg_locks`` from a separate connection until that PID has an ungranted lock,
and only then releases the lock holder. Timing alone never counts as proof.
"""

from collections.abc import Callable
from concurrent.futures import Future
from queue import Empty, Queue
from time import monotonic, sleep
from typing import Any

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

MISSING_GATE_LOCK = (
    "the sale-gate row lock (SELECT ... FROM sale_gates ... FOR UPDATE) "
    "is missing or is not held across the race"
)


def report_pid_then_run[T](
    engine: Engine,
    pids: Queue[int],
    operation: Callable[[Session], T],
) -> T:
    """Publish this session's backend PID, then run ``operation`` in the same transaction."""
    with Session(engine) as db:
        pid = db.scalar(text("SELECT pg_backend_pid()"))
        assert isinstance(pid, int)
        pids.put(pid)
        return operation(db)


def reported_pid(pids: Queue[int], timeout: float = 10.0) -> int:
    try:
        return pids.get(timeout=timeout)
    except Empty:
        raise AssertionError(
            f"Competitor did not report its PostgreSQL backend PID within {timeout}s"
        ) from None


def wait_until_waiting_on_lock(
    engine: Engine,
    pid: int,
    timeout: float = 10.0,
    interval: float = 0.05,
    competitor: Future[Any] | None = None,
) -> None:
    """Return once backend ``pid`` waits on a lock; raise AssertionError otherwise."""
    deadline = monotonic() + timeout
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        while True:
            waiting = conn.execute(
                text("SELECT 1 FROM pg_locks WHERE pid = :pid AND NOT granted LIMIT 1"),
                {"pid": pid},
            ).first()
            if waiting is not None:
                rows = conn.execute(text(
                    "SELECT l.locktype, l.mode, l.relation::regclass::text, l.granted, "
                    "pg_blocking_pids(:pid) FROM pg_locks l WHERE l.pid = :pid AND NOT l.granted"
                ), {"pid": pid}).all()
                with open("/tmp/claude-1000/s/932520922685/scratchpad/rereview-critic/artifacts/diag-locks.txt", "a") as fh:
                    fh.write(f"{__import__('os').environ.get('PYTEST_CURRENT_TEST')} pid={pid} {rows}\n")
                return
            if competitor is not None and competitor.done():
                failure = competitor.exception()
                outcome = "returned" if failure is None else f"raised {failure!r}"
                raise AssertionError(
                    f"Competitor (backend PID {pid}) {outcome} without ever waiting on a "
                    f"PostgreSQL lock while the holder was paused: {MISSING_GATE_LOCK}"
                )
            if monotonic() >= deadline:
                raise AssertionError(
                    f"Competitor (backend PID {pid}) never waited on a PostgreSQL lock "
                    f"within {timeout}s while the holder was paused: {MISSING_GATE_LOCK}"
                )
            sleep(interval)
