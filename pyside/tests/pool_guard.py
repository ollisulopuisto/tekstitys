"""Leave nothing running between tests: no windows, no timers, no pool jobs."""

from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid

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


def destroy_windows() -> None:
    """Really delete the windows a test left, and with them their timers.

    pytest-qt closes its widgets and calls deleteLater(), but Qt carries that out
    only from a running event loop, which a test run does not have: the window
    lived on, and its timers fired inside later tests."""
    if not isinstance(QApplication.instance(), QApplication):
        return
    for widget in QApplication.topLevelWidgets():
        if isValid(widget) and widget.parent() is None:
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
