"""Cmd/Ctrl+K palette: row order, search, Enter, Option+2..9, cue jump."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.models.captions import CaptionSegment
from app.views.command_palette import (
    BADGE_ROLE,
    HINT_ROLE,
    LABEL_ROLE,
    ROW_ROLE,
    SECTION_ROLE,
    build_rows,
    option_digit,
)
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


def test_palette_is_a_menu_command_that_opens_it(qtbot):
    window = _window(qtbot)
    action = window.findChild(QAction, "command_palette")
    assert action is not None
    action.trigger()
    assert window._palette.isVisible()


def test_idle_rows_follow_the_sketch_order(qtbot):
    window = _window(qtbot)
    window.show_command_palette()
    rows = window._palette.rows
    assert [r.label for r in rows[:2]] == ["Hello world", "Second line"]
    assert [r.id for r in rows[2:7]] == [
        "transcribe",
        "render_video",
        "add_caption",
        "auto_dodge",
        "fit_timeline",
    ]
    assert len(rows) >= 9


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
    window.findChild(QAction, "fit_timeline").triggered.connect(
        lambda *_: ran.append("fit")
    )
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


def _row_items(palette):
    items = [palette.list.item(i) for i in range(palette.list.count())]
    return [it for it in items if it.data(ROW_ROLE) is not None]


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
    window.findChild(QAction, "fit_timeline").triggered.connect(
        lambda *_: ran.append("fit")
    )
    QTest.keyClick(palette.input, Qt.Key.Key_7, Qt.KeyboardModifier.AltModifier)
    assert ran == ["fit"]
    assert palette.input.text() == ""


def test_row_one_shows_enter_until_the_selection_moves(qtbot, monkeypatch):
    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    assert palette.selected == 0
    badges = [it.data(BADGE_ROLE) for it in _row_items(palette)]
    assert badges[:3] == ["\u21b5", "\u23252", "\u23253"]
    QTest.keyClick(palette.input, Qt.Key.Key_Down)
    assert palette.selected == 1
    badges = [it.data(BADGE_ROLE) for it in _row_items(palette)]
    assert badges[:3] == ["", "\u21b5", "\u23253"]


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
        CaptionSegment(start_ms=i * 1000, end_ms=i * 1000 + 500, text=f"zzq {i}")
        for i in range(15)
    ]
    palette.input.setText("zzq")
    assert len(palette.rows) == 15
    badges = [it.data(BADGE_ROLE) for it in _row_items(palette)]
    assert badges[8] == "\u23259"
    assert badges[9] == ""
    assert badges[14] == ""


def test_rows_carry_label_hint_and_badge_as_separate_fields(qtbot, monkeypatch):
    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    first = _row_items(palette)[0]
    assert first.data(LABEL_ROLE) == "Hello world"
    assert first.data(HINT_ROLE) == "00:01.000"
    assert first.data(BADGE_ROLE) == "\u21b5"
    transcribe = [
        it for it in _row_items(palette) if it.data(LABEL_ROLE) == "Transcribe"
    ]
    assert transcribe[0].data(HINT_ROLE)  # its shortcut, not folded into a string


def test_section_headings_are_not_selectable(qtbot, monkeypatch):
    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    heads = [
        palette.list.item(i)
        for i in range(palette.list.count())
        if palette.list.item(i).data(SECTION_ROLE)
    ]
    assert [h.data(SECTION_ROLE) for h in heads] == ["Cues", "Actions"]
    assert all(not (h.flags() & Qt.ItemFlag.ItemIsSelectable) for h in heads)


def test_palette_is_a_frameless_floating_panel(qtbot, monkeypatch):
    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    assert palette.windowFlags() & Qt.WindowType.Popup
    assert palette.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)


def test_palette_opens_centered_near_the_top_of_the_window(qtbot, monkeypatch):
    window = _window(qtbot)
    window.resize(1000, 700)
    window.show()
    window._palette = None
    window.show_command_palette()
    palette = window._palette
    win_center = window.mapToGlobal(window.rect().center()).x()
    assert abs(palette.geometry().center().x() - win_center) <= 2
    top = window.mapToGlobal(window.rect().topLeft()).y()
    assert top < palette.geometry().top() < top + 0.35 * window.height()


def test_palette_height_follows_the_number_of_results(qtbot, monkeypatch):
    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    idle = palette.height()
    palette.input.setText("second")
    assert palette.height() < idle


def _many_segs(count=15):
    return [
        CaptionSegment(start_ms=i * 1000, end_ms=i * 1000 + 500, text=f"line {i}")
        for i in range(count)
    ]


def test_idle_cues_start_at_the_cue_under_the_playhead():
    rows = build_rows("", _many_segs(), [], lambda s: None, near_ms=7200)
    assert [r.label for r in rows] == ["line 7", "line 8", "line 9"]


def test_idle_cues_before_the_first_cue_start_at_the_first():
    rows = build_rows("", _many_segs(), [], lambda s: None, near_ms=0)
    assert [r.label for r in rows] == ["line 0", "line 1", "line 2"]


def test_search_ignores_the_playhead():
    rows = build_rows("line 1", _many_segs(), [], lambda s: None, near_ms=7200)
    assert rows[0].label == "line 1"


def test_palette_opens_on_the_cue_under_the_playhead(qtbot, monkeypatch):
    window = _window(qtbot)
    monkeypatch.setattr(window.player.media_player, "position", lambda: 65500)
    window._palette = None
    window.show_command_palette()
    assert window._palette.rows[0].label == "Second line"


def test_no_row_is_cut_off_at_the_bottom_of_the_list(qtbot, monkeypatch):
    window, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    window.project.segments = _many_segs()
    palette.input.setText("line")
    palette.show()
    viewport = palette.list.viewport().rect()
    for i in range(palette.list.count()):
        rect = palette.list.visualItemRect(palette.list.item(i))
        # Each item is wholly inside the list or wholly past it.
        assert rect.bottom() <= viewport.bottom() or rect.top() > viewport.bottom()


def test_the_selected_row_is_a_subtle_fill_not_a_solid_accent(qtbot, monkeypatch):
    from PySide6.QtGui import QColor

    from app import theme

    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    palette.show()
    item = palette.list.item(palette._item_of_row[palette.selected])
    rect = palette.list.visualItemRect(item)
    image = palette.list.viewport().grab().toImage()
    pixel = QColor(image.pixel(rect.left() + 11, rect.center().y()))
    subtle = QColor(theme.token("accent_subtle"))
    assert abs(pixel.red() - subtle.red()) <= 3
    assert abs(pixel.green() - subtle.green()) <= 3
    assert abs(pixel.blue() - subtle.blue()) <= 3


def test_the_palette_panel_and_rows_use_the_selkea_radii(qtbot, monkeypatch):
    from app.views import command_palette

    _window_, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    assert "border-radius: 10px" in palette.styleSheet()
    assert command_palette.ROW_RADIUS == 6


def test_action_rows_carry_the_commands_hint_as_a_subtitle(qtbot):
    from app.shortcuts import COMMANDS
    from app.views.command_palette import action_rows

    window = _window(qtbot)
    rows = {r.id: r for r in action_rows(window._menu_actions)}
    assert rows["fit_timeline"].subtitle == COMMANDS["fit_timeline"].hint


def test_the_palette_searches_hints_as_well_as_names(qtbot):
    from app.views.command_palette import action_rows

    window = _window(qtbot)
    found = build_rows("lone words", [], action_rows(window._menu_actions), None)
    assert [r.id for r in found] == ["fix_orphans"]


def test_the_palette_keeps_sentence_case_on_a_mac(qtbot, monkeypatch):
    from app import labels
    from app.views.command_palette import action_rows

    monkeypatch.setattr(labels, "on_mac", lambda: True)
    window = _window(qtbot)
    rows = {r.id: r.label for r in action_rows(window._menu_actions)}
    assert rows["fit_timeline"] == "Fit timeline"
    assert rows["open_video"] == "Open video…"


def test_a_row_with_a_subtitle_is_taller_and_no_row_is_cut(qtbot, monkeypatch):
    window, palette, _jumped = _fresh_palette(qtbot, monkeypatch)
    palette.show()
    viewport = palette.list.viewport().rect()
    heights = {
        palette.list.visualItemRect(palette.list.item(i)).height()
        for i in range(palette.list.count())
    }
    assert len(heights) >= 3  # heading, cue row, action row with subtitle
    for i in range(palette.list.count()):
        rect = palette.list.visualItemRect(palette.list.item(i))
        assert rect.bottom() <= viewport.bottom() or rect.top() > viewport.bottom()


def test_a_command_whose_name_matches_comes_before_one_whose_hint_does(qtbot):
    """Enter runs the first row: "trim" must not run Stop, whose hint says
    "the start of the trim"."""
    from app.views.command_palette import action_rows, matches

    window = _window(qtbot)
    actions = action_rows(window._menu_actions)
    words = {word.strip("…").casefold() for r in actions for word in r.label.split()}
    for word in sorted(words):
        found = [matches(word, r.label) for r in build_rows(word, [], actions, None)]
        assert found == sorted(found, reverse=True), word


def test_no_number_of_matching_captions_hides_a_command(qtbot):
    from app.views.command_palette import MAX_RESULTS, action_rows

    actions = action_rows(_window(qtbot)._menu_actions)
    for action in actions:
        segs = [
            CaptionSegment(start_ms=i * 1000, end_ms=i * 1000 + 500, text=action.label)
            for i in range(MAX_RESULTS + 1)
        ]
        rows = build_rows(action.label, segs, actions, lambda s: None)
        assert action.id in [r.id for r in rows], action.id
        # Captions still come first, and a long video does not fill the list.
        assert rows[0].section == "cues"
        assert len([r for r in rows if r.section == "cues"]) == MAX_RESULTS
