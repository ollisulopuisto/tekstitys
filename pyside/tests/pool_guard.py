"""Leave nothing running between tests: no windows, no timers, no pool jobs."""

import threading
import time

from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool, QTimer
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


# Threads that outlived the wait after their own test. To the next test they look
# like they were always there, so they are remembered here until they end.
_survivors: set = set()


def join_threads(before: set, timeout_s: float = 5.0) -> list:
    """Wait for the threads a test started; return those still running, with any
    still running from earlier tests (not waited for again).

    A thread that signals its window crashes the interpreter if the window is
    deleted at that moment, so windows are deleted only when none is left."""
    deadline = time.monotonic() + timeout_s
    started = [t for t in threading.enumerate() if t not in before]
    for thread in started:
        thread.join(max(0.0, deadline - time.monotonic()))
    alive = {t for t in _survivors.union(started) if t.is_alive()}
    _survivors.clear()
    _survivors.update(alive)
    return list(alive)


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


def stop_timers() -> None:
    """The fallback when a window must stay: at least nothing in it starts work."""
    if not isinstance(QApplication.instance(), QApplication):
        return
    for widget in QApplication.topLevelWidgets():
        for timer in widget.findChildren(QTimer):
            timer.stop()


def clean_up(before: set, timeout_s: float = 5.0) -> None:
    """After a test: end its threads, delete its windows, empty the pool."""
    if join_threads(before, timeout_s):
        stop_timers()
    else:
        destroy_windows()
    drain()
