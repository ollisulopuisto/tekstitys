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


slow_thread = []


def test_leaves_a_thread_that_will_report_to_its_window(qtbot):
    """Deleting a window under a thread that signals it crashes the interpreter
    (seen with the b-roll dialog's thumbnail threads)."""
    import threading

    thread = threading.Thread(target=time.sleep, args=(0.3,), daemon=True)
    slow_thread.append(thread)
    thread.start()


def test_the_previous_tests_thread_has_ended():
    assert not slow_thread[0].is_alive()


def test_windows_are_kept_until_a_slow_thread_has_ended(qtbot, monkeypatch):
    """Better a leftover window than a crash of the whole run, and not only in
    the test that started the thread: later clean-ups must remember it too."""
    import threading

    import pool_guard

    calls = []
    monkeypatch.setattr(pool_guard, "destroy_windows", lambda: calls.append("delete"))
    monkeypatch.setattr(pool_guard, "stop_timers", lambda: calls.append("stop"))
    release = threading.Event()
    before = set(threading.enumerate())
    thread = threading.Thread(target=release.wait, args=(5,), daemon=True)
    thread.start()
    try:
        pool_guard.clean_up(before, timeout_s=0.05)
        assert calls == ["stop"]
        # The next test starts with the thread already running.
        pool_guard.clean_up(set(threading.enumerate()), timeout_s=0.05)
        assert calls == ["stop", "stop"]
    finally:
        release.set()
        thread.join(5)
    pool_guard.clean_up(set(threading.enumerate()), timeout_s=0.05)
    assert calls == ["stop", "stop", "delete"]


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
