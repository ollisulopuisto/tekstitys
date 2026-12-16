"""A background job started by one test must not run into the next.

The caption panel proofreads on the shared thread pool. A window built by one
test can leave such a job running when that test ends; it then ran inside a
later test that had patched the engine (test_proofreading's
`test_off_never_loads_native_engine` failed on CI and now and then locally).
The two tests below run in order: the first leaves a slow job behind, the
second expects it to be done already.
"""

import time

from PySide6.QtCore import QRunnable, QThreadPool

finished = []


class _SlowJob(QRunnable):
    def run(self) -> None:
        time.sleep(0.3)
        finished.append(True)


def test_leaves_a_slow_job_on_the_shared_thread_pool():
    QThreadPool.globalInstance().start(_SlowJob())


def test_the_previous_tests_job_is_done_before_this_test_starts():
    assert finished == [True]


def test_a_job_that_never_ends_fails_the_drain_instead_of_hanging():
    """The guard must report a stuck job, not stall the whole suite."""
    import threading

    import pytest

    from pool_guard import drain

    release = threading.Event()

    class _Stuck(QRunnable):
        def run(self) -> None:
            release.wait(5)

    QThreadPool.globalInstance().start(_Stuck())
    try:
        with pytest.raises(AssertionError, match="thread pool"):
            drain(timeout_ms=50)
    finally:
        release.set()
        QThreadPool.globalInstance().waitForDone(5000)
