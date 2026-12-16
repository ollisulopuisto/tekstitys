"""Drain the shared thread pool between tests, and say so if a job is stuck."""

from PySide6.QtCore import QThreadPool

# Generous: a proofreading or thumbnail job takes well under a second.
DRAIN_TIMEOUT_MS = 20_000


def drain(timeout_ms: int = DRAIN_TIMEOUT_MS) -> None:
    """Wait for every queued job; fail, naming the leak, if one outlives the wait.

    A bounded wait turns a hung background job into one failed test instead of
    a suite that stalls in teardown until CI kills it."""
    pool = QThreadPool.globalInstance()
    if not pool.waitForDone(timeout_ms):
        raise AssertionError(
            f"a job on the shared thread pool was still running {timeout_ms} ms "
            f"after its test ended ({pool.activeThreadCount()} active thread(s)); "
            "a test started background work and did not wait for it"
        )
