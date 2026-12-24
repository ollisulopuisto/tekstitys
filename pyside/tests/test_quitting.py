"""Quitting never waits for background work.

Python joins every thread that is not a daemon before it exits, and a
ThreadPoolExecutor's threads are not: a slow picture service once held the app
for up to a minute after its window closed."""

import ast
import os
import subprocess
import sys
from pathlib import Path

PYSIDE = Path(__file__).resolve().parents[1]
# A process of its own, started by the Rust core; it has no window to close.
OTHER_PROCESSES = {"orukeet_worker.py"}


def test_every_thread_the_app_starts_is_a_daemon():
    wrong = []
    for path in (PYSIDE / "app").rglob("*.py"):
        if path.name in OTHER_PROCESSES:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            called = ast.unparse(node.func).split(".")[-1]
            daemon = any(
                k.arg == "daemon" and ast.unparse(k.value) == "True"
                for k in node.keywords
            )
            if called == "ThreadPoolExecutor" or (called == "Thread" and not daemon):
                wrong.append(f"{path.relative_to(PYSIDE)}:{node.lineno}")
    assert wrong == []


SEARCH_THAT_NEVER_ANSWERS = """
import threading
from app.services.broll import sources
asked = threading.Event()
def stuck(query, limit):
    asked.set()
    threading.Event().wait()
sources.SEARCHES = {"slow": stuck}
threading.Thread(target=sources.search, args=("q",), daemon=True).start()
assert asked.wait(10)
"""


def test_the_app_quits_while_a_picture_search_waits():
    done = subprocess.run(
        [sys.executable, "-c", SEARCH_THAT_NEVER_ANSWERS], cwd=PYSIDE, timeout=20
    )
    assert done.returncode == 0


PROOFREADING_THAT_TAKES_MINUTES = """
import threading, time
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QCoreApplication, QSettings, QTimer
app = QApplication([])
QCoreApplication.setOrganizationName("TekstitysTests")
QCoreApplication.setApplicationName("TekstitysTests")
from app.services import proofreading, whatsnew
QSettings().setValue(whatsnew.QSETTINGS_KEY, "v99.12.31.1")
started = threading.Event()
def slow(text, style):
    started.set()
    time.sleep(0.05)
    return ()
proofreading._check = slow
from app.models.captions import CaptionSegment
from app.views.main_window import MainWindow
window = MainWindow()
window.show()
window.set_caption_segments(
    [CaptionSegment(i * 1000, i * 1000 + 900, f"caption {i}") for i in range(2400)]
)
poll = QTimer()
poll.timeout.connect(lambda: started.is_set() and app.quit())
poll.start(20)
app.exec()
"""


def test_the_app_quits_while_proofreading_a_long_video(tmp_path):
    """Qt waits for its pool at the end: 23 s for a one-hour English video."""
    done = subprocess.run(
        [sys.executable, "-c", PROOFREADING_THAT_TAKES_MINUTES],
        cwd=PYSIDE,
        env={**os.environ, "XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)},
        timeout=20,
    )
    assert done.returncode == 0
