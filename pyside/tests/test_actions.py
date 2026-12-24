"""What the window's main actions take with them, and how they leave it."""

from concurrent.futures import Future

import pytest
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtWidgets import QFileDialog, QLineEdit

from app.models.captions import CaptionSegment
from app.models.project import VideoMetadata
from app.views.caption_panel import COL_TEXT
from app.views.main_window import MainWindow


class Core(QObject):
    """Answers nothing by itself: a test ends each call as it likes."""

    progress = Signal(str, str, float)
    log = Signal(str, str)
    core_exited = Signal(int)
    proc = None

    def __init__(self):
        super().__init__()
        self.calls = []

    def call(self, method, params, request_id=None):
        future = Future()
        self.calls.append((method, params, future))
        return future

    def close(self):
        pass

    def last(self, method):
        return [(p, f) for m, p, f in self.calls if m == method][-1]


def no_pictures(segments):
    raise ValueError("no search in a test")


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    # No action gets as far as a dialog's answer: what matters is what it took.
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    monkeypatch.setattr(MainWindow, "_portal_or_say", lambda self: None)
    monkeypatch.setattr("app.views.main_window.broll_suggest.proposals", no_pictures)
    monkeypatch.setattr("app.views.main_window.media.has_video", lambda path: True)
    w = MainWindow(core_client=Core())
    qtbot.addWidget(w)
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"x")
    w.player.media_player.source = lambda: QUrl.fromLocalFile(str(video))
    w.project.video = VideoMetadata(path=str(video), duration_sec=2.0)
    w.set_caption_segments([CaptionSegment(0, 2000, "old text")])
    w.show()
    return w


ACTIONS = {
    "save": "_on_save_requested",
    "render": "_on_render_video_requested",
    "export for review": "_on_export_for_review",
    "publish": "_on_publish_to_portal",
    "b-roll": "_on_broll",
}


@pytest.mark.parametrize("action", ACTIONS)
def test_text_still_being_typed_goes_with_the_action(window, action):
    table = window.caption_panel.cue_table
    table.editItem(table.item(0, COL_TEXT))
    editor = table.findChild(QLineEdit)
    assert editor is not None
    editor.setText("new text")
    assert window.project.segments[0].text == "old text"  # not taken over yet

    getattr(window, ACTIONS[action])()

    assert [s.text for s in window.project.segments] == ["new text"]


def finish(future, error):
    if error:
        future.set_exception(RuntimeError("disk full"))
    else:
        future.set_result([{"captionedVideo": "/out/talk.mp4"}])


@pytest.mark.parametrize("error", [False, True])
def test_render_is_ready_again_when_it_ends_well_or_badly(qtbot, window, error):
    window.render_btn.setEnabled(True)
    window._on_render_video_requested()
    params, future = window.core.last("burn")
    assert params["segments"][0]["text"] == "old text"
    assert not window.render_btn.isEnabled()
    assert window.render_btn.text() != "Render"

    finish(future, error)

    qtbot.waitUntil(window.render_btn.isEnabled, timeout=2000)
    assert window.render_btn.text() == "Render"
    assert not window.progress_bar.isVisible()
    said = window.toast.label.text() if error else window.status.currentMessage()
    assert ("disk full" if error else "/out/talk.mp4") in said


def test_choosing_a_caption_selects_it_in_the_table_and_on_the_timeline(window):
    segments = [CaptionSegment(0, 1000, "a"), CaptionSegment(1000, 2000, "b")]
    window.set_caption_segments(segments)
    chosen = window.project.segments[1]
    window._on_segment_selected(chosen)
    assert window.caption_panel.cue_table.currentRow() == 1
    assert window.timeline.selected_segment is chosen


def test_a_late_caption_picture_does_not_release_a_newer_request(qtbot, window):
    """An edit makes the pictures asked for before it stale; one of them coming
    in late must not let the same picture be asked for a third time."""
    cue = {"startMs": 0, "endMs": 2000}
    window._layer_pending.clear()
    window._layer_epoch += 1
    assert window._request_caption_layer(cue)
    _, old = window.core.last("generatePreviewFrame")
    window._layer_epoch += 1
    window._layer_pending.clear()
    assert window._request_caption_layer(cue)
    in_flight = window._layer_in_flight
    old.set_result({"imageData": ""})
    qtbot.waitUntil(lambda: window._layer_in_flight < in_flight)
    assert 0 in window._layer_pending
