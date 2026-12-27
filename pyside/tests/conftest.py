import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import network_guard
import pytest
from no_skips import fail_if_skipped
from pool_guard import clean_up
from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QMessageBox

from app import motion
from app.services import secret_store, whatsnew

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_VIDEO = REPO_ROOT / "rust" / "bin" / "test_input.mp4"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    fail_if_skipped(report)
    return report


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    report = yield
    fail_if_skipped(report)
    return report


@pytest.fixture(autouse=True)
def isolated_settings(qapp, tmp_path_factory):
    """Each test gets empty QSettings, never the user's own.

    It asks for qapp so that the process's one Qt application can show widgets,
    whichever test runs first; tests/test_app_isolation.py pins this."""
    # Not tmp_path: tests list what is in theirs.
    settings_dir = tmp_path_factory.mktemp("settings")
    QCoreApplication.setOrganizationName("TekstitysTests")
    QCoreApplication.setApplicationName("TekstitysTests")
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(settings_dir)
    )
    # The release notes open over the window at first launch and take the focus;
    # tests/test_whatsnew.py clears this to see them.
    QSettings().setValue(whatsnew.QSETTINGS_KEY, "v99.12.31.1")
    yield
    secrets = [
        key
        for key in QSettings().allKeys()
        if re.search(r"token|passw|secret|api.?key|credential", key, re.IGNORECASE)
    ]
    assert not secrets, f"kept in plain text, not in the Keychain: {secrets}"


@pytest.fixture(autouse=True)
def nothing_moves(monkeypatch):
    """As with reduced motion, whatever the machine is set to: what a test looks at
    is there at once. tests/test_motion.py turns motion on."""
    monkeypatch.setattr(motion, "reduced", lambda: True)


class MemoryStore:
    def __init__(self):
        self.kept = {}

    def read(self, name):
        return self.kept.get(name, "")

    def write(self, name, value):
        self.kept[name] = value


@pytest.fixture(autouse=True)
def isolated_secrets(monkeypatch):
    """Never the user's own Keychain, which would also ask for permission."""
    store = MemoryStore()
    monkeypatch.setattr(secret_store, "_backend", lambda: store)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail a test that reaches past this machine (see network_guard.py).

    The thread fixture below ends before this one, so what a background thread
    tries is counted too."""
    tried = network_guard.block(monkeypatch)
    yield tried
    assert not tried, f"the test used the network: {sorted(set(tried))}"


@pytest.fixture(autouse=True)
def no_leaked_thread_pool_jobs(no_network):
    """Let every background job finish before the next test begins.

    Windows queue work on the shared thread pool (proofreading, thumbnails).
    A job still running when its test ends ran inside a later test, which may
    have patched what the job calls: test_proofreading's
    `test_off_never_loads_native_engine` failed that way, now and then, on CI.
    Windows go first: a live one can still start a job after the wait.
    `tests/test_thread_pool_isolation.py` pins this."""
    before = set(threading.enumerate())
    yield
    clean_up(before)


@pytest.fixture(autouse=True)
def no_modal_message_boxes(monkeypatch):
    """Record message boxes instead of showing them.

    A modal QMessageBox waits for a click that never comes in a test run. The
    window opens one whenever the core reports an error, e.g. when a test loads
    a placeholder file that is not a real video, so the test hung — on whichever
    test happened to be running when the core's answer arrived.
    """
    shown: list[tuple[str, str]] = []

    def record(kind):
        def box(parent, title, text, *args, **kwargs):
            shown.append((kind, str(text)))
            return QMessageBox.StandardButton.Ok

        return staticmethod(box)

    # Existing UI tests close dirty fixture windows during teardown. Dedicated
    # save-guard tests override this and exercise Save/Cancel/Discard explicitly.
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *_args, **_kwargs: QMessageBox.StandardButton.Discard),
    )
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, record(kind))

    def run(box):
        shown.append((box.icon().name.lower(), box.text()))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "exec", run)
    return shown


def _ffmpeg() -> str | None:
    for search_dir in ("bin", "bin-linux", "bin-win"):
        bundled = (
            REPO_ROOT
            / "rust"
            / search_dir
            / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        )
        if bundled.exists():
            return str(bundled)
    return shutil.which("ffmpeg")


@pytest.fixture(scope="session", autouse=True)
def sample_video():
    """The 1080p sample the core and window tests open.

    It is git-ignored, so a fresh checkout (CI included) has none; make a short
    one with ffmpeg when it is missing. Without ffmpeg the tests that need it
    fail on the missing file, as they would anyway.
    """
    ffmpeg = _ffmpeg()
    if SAMPLE_VIDEO.exists() or not ffmpeg:
        return SAMPLE_VIDEO
    SAMPLE_VIDEO.parent.mkdir(parents=True, exist_ok=True)
    # Under its name only when whole: another run may be looking for it.
    part = SAMPLE_VIDEO.with_name(f"test_input.{os.getpid()}.mp4")
    # Not every ffmpeg build has libx264; the bundled macOS one may not.
    for codec in ("libx264", "h264_videotoolbox", "mpeg4"):
        result = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1920x1080:rate=30:duration=5",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=5",
                "-c:v",
                codec,
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(part),
            ],
            capture_output=True,
            timeout=120,
        )
        if result.returncode == 0:
            part.replace(SAMPLE_VIDEO)
            break
        part.unlink(missing_ok=True)
    return SAMPLE_VIDEO


@pytest.fixture
def own_video(sample_video, tmp_path):
    """A copy of the sample for one test. The app writes beside the video, so
    tests sharing one file overwrite each other when two runs overlap."""
    return Path(shutil.copy(sample_video, tmp_path / "sample.mp4"))
