"""Cmd/Ctrl+K palette: row order, search, Enter, Option+2..9, cue jump."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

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
    assert len(labels) >= 9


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


def _fresh_palette(qtbot, monkeypatch):
    window = _window(qtbot)
    jumped = []
    monkeypatch.setattr(window, "_on_segment_selected", jumped.append)
    window._palette = None
    window.show_command_palette()
    return window, window._palette, jumped


def test_option_chord_is_consumed_before_the_search_field(qtbot, monkeypatch):
    # macOS reports Option+2 as the typed character "tm" with the Alt modifier.
    # The event goes to the focused search field first; it must not type it.
    window, palette, jumped = _fresh_palette(qtbot, monkeypatch)
    event = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier, "\u2122"
    )
    QApplication.sendEvent(palette.input, event)
    assert palette.input.text() == ""
    assert jumped == [window.project.segments[1]]


def test_alt_digit_in_the_search_field_runs_the_action(qtbot, monkeypatch):
    window, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    ran = []
    for action in window._menu_actions:
        if action.text() == "Fit Timeline":
            action.triggered.connect(lambda *_: ran.append("fit"))
    QTest.keyClick(palette.input, Qt.Key.Key_7, Qt.KeyboardModifier.AltModifier)
    assert ran == ["fit"]
    assert palette.input.text() == ""


def test_row_one_shows_enter_until_the_selection_moves(qtbot, monkeypatch):
    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    assert palette.selected == 0
    badges = [palette.list.item(i).text().split()[0] for i in range(1, 4)]
    assert badges[0] == "\u21b5"  # row 1: Enter
    QTest.keyClick(palette.input, Qt.Key.Key_Down)
    assert palette.selected == 1
    texts = [palette.list.item(i).text() for i in range(1, 4)]
    assert texts[1].lstrip().startswith("\u21b5")  # Enter moved to row 2
    assert not texts[0].lstrip().startswith("\u21b5")


def test_enter_runs_the_selected_row(qtbot, monkeypatch):
    window, palette, jumped = _fresh_palette(qtbot, monkeypatch)
    QTest.keyClick(palette.input, Qt.Key.Key_Down)
    QTest.keyClick(palette.input, Qt.Key.Key_Return)
    assert jumped == [window.project.segments[1]]
    QTest.keyClick(palette.input, Qt.Key.Key_Up)  # closed; must not raise


def test_selection_stays_inside_the_rows(qtbot, monkeypatch):
    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    QTest.keyClick(palette.input, Qt.Key.Key_Up)
    assert palette.selected == 0
    for _ in range(len(palette.rows) + 5):
        QTest.keyClick(palette.input, Qt.Key.Key_Down)
    assert palette.selected == len(palette.rows) - 1


def test_more_than_nine_matches_are_all_reachable():
    segs = [
        CaptionSegment(start_ms=i * 1000, end_ms=i * 1000 + 500, text=f"line {i}")
        for i in range(15)
    ]
    rows = build_rows("line", segs, [], lambda s: None)
    assert len(rows) == 15


def test_only_the_first_nine_rows_have_option_badges(qtbot, monkeypatch):
    window, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    window.project.segments = [
        CaptionSegment(start_ms=i * 1000, end_ms=i * 1000 + 500, text=f"line {i}")
        for i in range(15)
    ]
    palette.input.setText("line")
    assert len(palette.rows) == 15
    texts = [
        palette.list.item(i).text()
        for i in range(palette.list.count())
        if palette.list.item(i).data(Qt.ItemDataRole.UserRole) is not None
    ]
    assert texts[8].lstrip().startswith("\u23259")
    assert "\u2325" not in texts[9]
