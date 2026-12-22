"""A background job started by one test must not run into the next.

The caption panel proofreads on the shared thread pool. A window built by one
test can leave such a job running when that test ends; it then ran inside a
later test that had patched the engine (test_proofreading's
`test_off_never_loads_native_engine` failed on CI and now and then locally).
The tests below run in ordered pairs: the first leaves something behind, the
second expects it to be gone already.

Waiting for queued jobs is not enough: a window that outlives its test still has
running timers, and the proofreader starts its job from one, 200 ms later. That
is how the same test failed again on CI after the first fix.
"""

import time

from PySide6.QtCore import QRunnable, QThreadPool, QTimer
from PySide6.QtWidgets import QApplication, QWidget

finished = []


class _SlowJob(QRunnable):
    def run(self) -> None:
        time.sleep(0.3)
        finished.append(True)


def test_leaves_a_slow_job_on_the_shared_thread_pool():
    QThreadPool.globalInstance().start(_SlowJob())


def test_the_previous_tests_job_is_done_before_this_test_starts():
    assert finished == [True]


late = []


def test_leaves_a_window_whose_timer_is_about_to_start_work(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    timer = QTimer(window)
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: late.append(True))
    timer.start(50)


def test_the_previous_tests_timer_never_fires_in_this_test(qtbot):
    assert QApplication.topLevelWidgets() == []
    qtbot.wait(150)
    assert late == []


def test_leaves_the_real_window_with_proofreading_requested(qtbot):
    from app.views.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.caption_panel._request_proofreading()


def test_the_previous_windows_proofreader_starts_nothing(qtbot, monkeypatch):
    import app.services.proofreading_worker as worker

    started = []
    monkeypatch.setattr(
        worker, "check_snapshot", lambda *args: started.append(args) or ((),)
    )
    qtbot.wait(400)  # past the proofreader's 200 ms delay
    assert started == []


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
