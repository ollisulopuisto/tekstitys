"""An object deleted later must not own, through its callbacks, its own parent.

Qt frees an object's callbacks while it deletes the object. If one of them held the
last reference to the parent, the parent went too, and deleted its child a second
time: the process ended with a segmentation fault. It showed now and then on a Mac,
in whichever test ran next, so each case here runs in a process of its own, with
Python's garbage collector off to have the same order every time."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

PYSIDE = Path(__file__).resolve().parents[1]

START = """
import faulthandler, gc, sys, time, weakref
faulthandler.enable()
gc.disable()
from PySide6.QtCore import QEvent, QVariantAnimation
from PySide6.QtWidgets import QApplication, QWidget
from app import motion
from app.services import frame_rate
app = QApplication([])
motion.reduced = lambda: False

def until(what):
    end = time.monotonic() + 10
    while not what():
        assert time.monotonic() < end, "waited too long"
        app.processEvents()

def probe(*command):
    frame_rate.probe_command = lambda path: (command[0], list(command[1:]))
    out = frame_rate.FrameRateProbe()
    out.start("x")
    return out

def play():
    owner = QWidget()
    return owner, motion.play(owner, "fast", "standard", lambda t: owner.setToolTip(str(t)))
"""

# How the object is used, up to where `owner` is the last name for its parent.
CASES = {
    "frame_rate.py: no such program": """
owner = probe("/no/such/program")
until(lambda: owner._process is None)
""",
    "frame_rate.py: finished": """
owner = probe(sys.executable, "-c", "print('60/1')")
until(lambda: owner._process is None)
""",
    "frame_rate.py: cancelled": """
owner = probe(sys.executable, "-c", "import time; time.sleep(20)")
owner.cancel()
""",
    "frame_rate.py: running": """
owner = probe(sys.executable, "-c", "import time; time.sleep(20)")
""",
    "motion.py: ended early": """
owner, animation = play()
motion.end(animation)
del animation
""",
    "motion.py: finished": """
owner, animation = play()
until(lambda: animation.state() != QVariantAnimation.State.Running)
del animation
""",
}

FINISH = """
gone = weakref.ref(owner)
del owner
for _ in range(20):
    app.processEvents()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    time.sleep(0.01)
assert gone() is None, "a callback still holds the owner"
print("survived")
"""


@pytest.mark.parametrize("case", CASES)
def test_dropping_the_owner_deletes_once(case):
    done = subprocess.run(
        [sys.executable, "-c", START + CASES[case] + FINISH],
        cwd=PYSIDE,
        env={**os.environ, "PYTHONPATH": str(PYSIDE), "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr[:2000]
    assert "survived" in done.stdout


def test_every_file_that_deletes_later_is_tried_here():
    """A new `deleteLater` needs a case above before this passes."""
    uses = {
        path.name
        for path in (PYSIDE / "app").rglob("*.py")
        if re.search(r"\bdeleteLater\b", path.read_text(encoding="utf-8"))
    }
    assert uses == {case.split(":")[0] for case in CASES}
