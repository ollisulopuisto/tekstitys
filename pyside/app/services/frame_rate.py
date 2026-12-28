"""Non-blocking, replaceable frame-rate probe for frame-step controls."""

import math
import os
import shutil
import weakref
from fractions import Fraction

import shiboken6
from PySide6.QtCore import QObject, QProcess, QTimer, Signal


def parse_frame_rate(text: str) -> float | None:
    try:
        rate = float(Fraction(text.strip()))
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    return rate if math.isfinite(rate) and rate > 0 else None


def probe_command(path: str) -> tuple[str, list[str]]:
    executable = os.environ.get("FFPROBE_PATH") or shutil.which("ffprobe") or "ffprobe"
    return executable, [
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=avg_frame_rate",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
    ]


class FrameRateProbe(QObject):
    ready = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._timer = None

    def cancel(self):
        process, timer = self._process, self._timer
        self._process = self._timer = None
        if timer is not None:
            timer.stop()
        if process is not None:
            process.kill()
            # Keep it parented/alive until Qt reports completion, without a
            # blocking wait in the GUI thread. Old signals cannot apply a rate.

    def start(self, path: str):
        self.cancel()
        process = QProcess(self)
        timer = QTimer(self)
        timer.setSingleShot(True)
        self._process, self._timer = process, timer

        finished = False
        # The callbacks live as long as the process. Were they to hold the probe,
        # they could be the last to: deleting the process would then delete the
        # probe, and that its child, the process, again.
        owner = weakref.ref(self)

        def finish(code, status):
            nonlocal finished
            # Destroyed with its owner while running, the process still says so.
            if finished or not shiboken6.isValid(process):
                return
            finished = True
            probe = owner()
            if probe is not None and probe._process is process:
                probe._process = probe._timer = None
                timer.stop()
                if code == 0 and status == QProcess.ExitStatus.NormalExit:
                    rate = parse_frame_rate(
                        bytes(process.readAllStandardOutput()).decode(
                            "utf-8", errors="replace"
                        )
                    )
                    if rate is not None:
                        probe.ready.emit(rate)
            timer.deleteLater()
            process.deleteLater()

        def error(_error):
            if not shiboken6.isValid(process):
                return
            if process.state() == QProcess.ProcessState.NotRunning:
                finish(-1, QProcess.ExitStatus.CrashExit)

        def give_up():
            probe = owner()
            if probe is not None and probe._process is process:
                probe.cancel()

        process.finished.connect(finish)
        process.errorOccurred.connect(error)
        timer.timeout.connect(give_up)
        executable, args = probe_command(path)
        process.start(executable, args)
        timer.start(5000)
