"""Cmd/Ctrl+K palette: row order, search, Enter, Option+2..9, cue jump."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app.models.captions import CaptionSegment
from app.views.command_palette import build_rows, option_digit
from app.views.main_window import MainWindow


def _segs():
    return [
        CaptionSegment(start_ms=1000, end_ms=2000, text="Hello world"),
        CaptionSegment(start_ms=65000, end_ms=66000, text="Second line"),
    ]


def _window(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.project.segments = _segs()
    return window


def test_palette_is_in_the_view_menu_with_ctrl_k(qtbot):
    window = _window(qtbot)
    found = [a for a in window._menu_actions if a.text() == "Command Palette…"]
    assert found and found[0].shortcut().toString() == "Ctrl+K"


def test_idle_rows_follow_the_sketch_order(qtbot):
    window = _window(qtbot)
    window.show_command_palette()
    labels = [r.label for r in window._palette.rows]
    assert labels[:2] == ["Hello world", "Second line"]
    assert labels[2:7] == [
        "Transcribe",
        "Render Video…",
        "Add Caption",
        "Auto Dodge",
        "Fit Timeline",
    ]
    assert len(labels) == 9


def test_search_matches_cue_text_and_timestamp():
    rows = build_rows("second", _segs(), [], lambda s: None)
    assert [r.label for r in rows] == ["Second line"]
    rows = build_rows("01:05", _segs(), [], lambda s: None)
    assert [r.hint for r in rows] == ["01:05.000"]
    assert build_rows("zzz", _segs(), [], lambda s: None) == []


def test_enter_jumps_to_first_cue(qtbot, monkeypatch):
    window = _window(qtbot)
    jumped = []
    monkeypatch.setattr(window, "_on_segment_selected", jumped.append)
    window._palette = None
    window.show_command_palette()
    QTest.keyClick(window._palette, Qt.Key.Key_Return)
    assert jumped == [window.project.segments[0]]
    assert not window._palette.isVisible()


def test_alt_digit_runs_the_matching_action(qtbot, monkeypatch):
    window = _window(qtbot)
    window.show_command_palette()
    ran = []
    for action in window._menu_actions:
        if action.text() == "Fit Timeline":
            action.triggered.connect(lambda *_: ran.append("fit"))
    # idle rows: 2 cues, then Transcribe(3) Render(4) Add Caption(5)
    # Auto Dodge(6) Fit Timeline(7)
    QTest.keyClick(window._palette, Qt.Key.Key_7, Qt.KeyboardModifier.AltModifier)
    assert ran == ["fit"]


def test_alt_digit_past_the_rows_does_nothing(qtbot):
    window = _window(qtbot)
    window.show_command_palette()
    window._palette.input.setText("second")  # one row; row 9 does not exist
    QTest.keyClick(window._palette, Qt.Key.Key_9, Qt.KeyboardModifier.AltModifier)
    assert window._palette.isVisible()


def test_option_digit_reads_mac_typed_characters():
    assert option_digit(Qt.Key.Key_5, "") == 5
    assert option_digit(0, "™") == 2
    assert option_digit(0, "ª") == 9
    assert option_digit(Qt.Key.Key_A, "a") is None
