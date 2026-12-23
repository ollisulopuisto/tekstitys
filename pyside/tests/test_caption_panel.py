from PySide6.QtCore import QPoint
from PySide6.QtGui import QFontMetrics

from app.models.captions import CaptionSegment, WordSpan
from app.views.caption_panel import (
    COL_DURATION,
    COL_TEXT,
    CaptionPanelWidget,
    format_timestamp,
)


def test_caption_panel_initial_state(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    assert panel.segments == []
    assert panel.selected_segment is None
    assert panel.active_anchor_pct == 75.0


def test_caption_panel_load_segments(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(start_ms=1000, end_ms=2000, text="First cue")
    seg2 = CaptionSegment(start_ms=2500, end_ms=4000, text="Second cue")
    panel.set_segments([seg1, seg2])

    assert len(panel.segments) == 2
    assert panel.cue_table.rowCount() == 2
    assert panel.cue_table.item(0, COL_TEXT).text() == "First cue"
    assert panel.cue_table.item(1, COL_TEXT).text() == "Second cue"


def test_caption_panel_preset_position_buttons(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg = CaptionSegment(start_ms=1000, end_ms=2000, text="Position test")
    panel.set_segments([seg])
    panel.select_segment(seg, anchor_y_pct=80.0)

    emitted_overrides = []
    panel.position_override_changed.connect(
        lambda s, y: emitted_overrides.append((s, y))
    )

    # Click 'Top' button (15%)
    panel.btn_top.click()
    assert len(emitted_overrides) == 1
    assert emitted_overrides[-1] == (seg, 15.0)
    assert panel.slider_anchor.value() == 15

    # Click 'Middle' button (50%)
    panel.btn_middle.click()
    assert len(emitted_overrides) == 2
    assert emitted_overrides[-1] == (seg, 50.0)
    assert panel.slider_anchor.value() == 50

    # Click 'Bottom' button (80%)
    panel.btn_bottom.click()
    assert len(emitted_overrides) == 3
    assert emitted_overrides[-1] == (seg, 80.0)
    assert panel.slider_anchor.value() == 80


def test_caption_panel_style_selection(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    emitted_styles = []
    panel.style_changed.connect(emitted_styles.append)

    # Change template preset to Karaoke
    idx = panel.combo_template.findData("karaoke")
    assert idx >= 0
    panel.combo_template.setCurrentIndex(idx)

    assert len(emitted_styles) > 0
    current_style = panel.get_current_style()
    assert current_style.karaoke is True
    assert current_style.template_id == "karaoke"


def test_caption_panel_guided_tabs(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    assert panel.tab_bar.count() == 5
    assert panel.tab_bar.tabText(0).startswith("1 Transcribe")
    assert panel.tab_bar.tabText(1).startswith("2 Edit")
    assert panel.tab_bar.tabText(2).startswith("3 Style")
    assert panel.tab_bar.tabText(3).startswith("4 Position")
    assert panel.tab_bar.tabText(4).startswith("5 Thumbnail")
    # Edit is the home tab: a transcript is edited more often than made.
    assert panel.tab_bar.currentIndex() == 1


def test_only_the_current_tab_page_is_visible(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.show()

    panel.tab_bar.setCurrentIndex(1)
    assert panel.cue_table.isVisible()
    assert not panel.style_content.isVisible()

    panel.tab_bar.setCurrentIndex(2)
    assert not panel.cue_table.isVisible()
    assert panel.style_content.isVisible()


def test_strip_shows_the_selected_caption_in_every_tab(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.show()

    assert "No caption selected" in panel.strip_label.text()

    panel.set_segments([CaptionSegment(start_ms=5100, end_ms=8200, text="Moikka")])
    panel.cue_table.selectRow(0)
    assert "Selected: 00:05.100" in panel.strip_label.text()
    assert "00:08.200" in panel.strip_label.text()

    # The strip lives outside the tab pages, so it survives a tab switch.
    panel.tab_bar.setCurrentIndex(2)
    assert "Selected: 00:05.100" in panel.strip_label.text()


def test_strip_counts_proofreading_hits(qtbot):
    from types import SimpleNamespace

    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    panel.proofreader.rows = (
        (SimpleNamespace(category="spelling"),),
        (SimpleNamespace(category="grammar"), SimpleNamespace(category="grammar")),
    )
    panel._update_strip()
    text = panel.strip_label.text()
    assert "1 spelling" in text
    assert "2 grammar" in text


def test_tab_badges_show_current_values(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    # Preset names are long and cut every tab on a Mac, so Style has no badge
    # (tests/test_labels_fit.py pins that the tabs fit).
    assert panel.tab_bar.tabText(2) == "3 Style"
    # 75 % is where captions go anyway, so it is not a mark.
    assert panel.tab_bar.tabText(3) == "4 Position"

    panel.set_anchor_pct(15.0)
    assert "15%" in panel.tab_bar.tabText(3)


def test_caption_panel_edit_cell_syncs_segment(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg = CaptionSegment(
        start_ms=0,
        end_ms=2000,
        text="Initial text",
        words=[
            WordSpan(start_ms=0, end_ms=1000, text="Initial"),
            WordSpan(start_ms=1000, end_ms=2000, text=" text"),
        ],
    )
    panel.set_segments([seg])

    emitted_updates = []
    panel.segment_updated.connect(emitted_updates.append)

    # Edit text in table item
    item = panel.cue_table.item(0, COL_TEXT)
    item.setText("Replaced caption here")

    assert len(emitted_updates) == 1
    assert seg.text == "Replaced caption here"
    assert len(seg.words) == 3
    assert seg.words[0].text == "Replaced"
    assert seg.words[-1].text == " here"

    # Verify commit_active_editor clears selection / finishes editing
    panel.commit_active_editor()
    assert panel.cue_table.currentItem() is None


def test_caption_panel_commit_active_editor_with_open_lineedit(qtbot):
    from PySide6.QtWidgets import QLineEdit

    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.show()

    seg = CaptionSegment(
        start_ms=0,
        end_ms=2000,
        text="Original text",
        words=[
            WordSpan(start_ms=0, end_ms=1000, text="Original"),
            WordSpan(start_ms=1000, end_ms=2000, text=" text"),
        ],
    )
    panel.set_segments([seg])

    item = panel.cue_table.item(0, COL_TEXT)
    panel.cue_table.editItem(item)

    editor = None
    for child in panel.cue_table.viewport().children():
        if isinstance(child, QLineEdit):
            editor = child
            break

    assert editor is not None
    editor.setText("Editor edited text")

    panel.commit_active_editor()
    assert seg.text == "Editor edited text"
    assert panel.cue_table.item(0, COL_TEXT).text() == "Editor edited text"


def test_caption_panel_fix_orphans_button(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(start_ms=0, end_ms=2000, text="Tämä on lause ja")
    seg2 = CaptionSegment(start_ms=2000, end_ms=4000, text="toinen tässä")
    panel.set_segments([seg1, seg2])

    assert hasattr(panel, "btn_fix_orphans")
    panel.btn_fix_orphans.click()

    assert panel.segments[0].text == "Tämä on lause"
    assert panel.segments[1].text == "ja toinen tässä"


def test_caption_panel_hierarchical_font_menu(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    assert hasattr(panel, "btn_font")
    assert hasattr(panel, "font_menu")
    actions = panel.font_menu.actions()
    assert len(actions) > 0

    emitted = []
    panel.style_changed.connect(emitted.append)
    panel.set_font_name("Komika Axis")
    assert panel.current_style.font_name == "Komika Axis"
    assert "Komika Axis" in panel.btn_font.text()
    assert len(emitted) > 0


def test_caption_panel_custom_preset_saving(qtbot, tmp_path, monkeypatch):
    preset_file = tmp_path / "panel_presets.json"
    from PySide6.QtWidgets import QInputDialog
    from app.services.preset_manager import PresetManager

    manager = PresetManager(storage_path=preset_file)

    panel = CaptionPanelWidget(preset_manager=manager)
    qtbot.addWidget(panel)

    panel.set_font_name("Komika Axis")
    panel.slider_font_size.setValue(77)

    monkeypatch.setattr(
        QInputDialog, "getText", lambda *args, **kwargs: ("Podcast Show", True)
    )

    panel.btn_save_preset.click()

    assert "Podcast Show" in manager.list_presets()
    idx = panel.combo_template.findData("Podcast Show")
    assert idx >= 0


def test_caption_panel_combine_syllables_button(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(
        start_ms=0,
        end_ms=1000,
        text="kaup",
        words=[WordSpan(0, 1000, "kaup")],
    )
    seg2 = CaptionSegment(
        start_ms=1000,
        end_ms=2000,
        text="pa kes kus",
        words=[
            WordSpan(1000, 1500, "pa", glue_to_previous=True),
            WordSpan(1500, 2000, "kes kus"),
        ],
    )
    panel.set_segments([seg1, seg2])

    emitted = []
    panel.segments_updated.connect(emitted.append)

    panel.btn_combine_syllables.click()
    assert len(emitted) == 1
    assert len(panel.segments) == 2
    assert panel.segments[0].text == "kauppa"
    assert panel.segments[1].text == "kes kus"


def test_caption_panel_shift_start_and_end(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(
        start_ms=0,
        end_ms=1000,
        text="First",
        words=[WordSpan(0, 1000, "First")],
    )
    seg2 = CaptionSegment(
        start_ms=1000,
        end_ms=2500,
        text="Second Third",
        words=[WordSpan(1000, 1800, "Second"), WordSpan(1800, 2500, "Third")],
    )
    panel.set_segments([seg1, seg2])

    # Select second segment
    panel.cue_table.selectRow(1)

    # Shift first word ("Second") to previous segment
    panel.btn_shift_prev.click()
    assert panel.segments[0].text == "First Second"
    assert panel.segments[1].text == "Third"

    # Shift it back
    panel.cue_table.selectRow(0)
    panel.btn_shift_next.click()
    assert panel.segments[0].text == "First"
    assert panel.segments[1].text == "Second Third"


def test_caption_panel_delete_empty_slot(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(
        start_ms=0,
        end_ms=1000,
        text="First",
        words=[WordSpan(0, 1000, "First")],
    )
    seg2 = CaptionSegment(
        start_ms=1000,
        end_ms=1800,
        text="Second",
        words=[WordSpan(1000, 1800, "Second")],
    )
    panel.set_segments([seg1, seg2])

    # A populated slot cannot be deleted through this button.
    panel.cue_table.selectRow(1)
    assert not panel.btn_delete_empty.isEnabled()

    # Shift the only word of seg2 away, leaving it empty.
    panel.btn_shift_prev.click()
    assert panel.segments[1].text == ""
    assert panel.btn_delete_empty.isEnabled()

    emitted = []
    panel.segments_updated.connect(emitted.append)
    panel.btn_delete_empty.click()

    assert len(emitted) == 1
    assert len(panel.segments) == 1
    assert panel.segments[0].text == "First Second"


def test_caption_panel_safe_area_toggles(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    assert hasattr(panel, "btn_safe_tiktok")
    assert hasattr(panel, "btn_safe_reels")
    assert hasattr(panel, "btn_safe_shorts")

    # All three are on by default, so captions don't overlap platform UI or
    # (via the lower-half auto-dodge floor) faces out of the box.
    assert panel.active_safe_platforms == {"tiktok", "reels", "shorts"}
    assert panel.btn_safe_tiktok.isChecked()
    assert panel.btn_safe_reels.isChecked()
    assert panel.btn_safe_shorts.isChecked()

    emitted = []
    panel.safe_platforms_changed.connect(emitted.append)

    panel.btn_safe_tiktok.click()
    assert "tiktok" not in panel.active_safe_platforms
    assert emitted[-1] == {"reels", "shorts"}

    panel.btn_safe_reels.click()
    assert "reels" not in panel.active_safe_platforms
    assert emitted[-1] == {"shorts"}

    panel.btn_safe_tiktok.click()
    assert "tiktok" in panel.active_safe_platforms
    assert emitted[-1] == {"tiktok", "shorts"}


class _FakeChecker:
    """Stands in for Voikko so the test does not need the native library."""

    available = True

    def __init__(self, bad_words: set[str]):
        self.bad_words = bad_words

    def misspelled_spans(self, segment):
        spans = []
        pos = 0
        for token in segment.text.split(" "):
            if token in self.bad_words:
                spans.append((pos, pos + len(token), token))
            pos += len(token) + 1
        return spans

    def suggest(self, word):
        return ["kauppa", "kaappi"]


def test_caption_panel_spell_spans_and_replacement(qtbot, monkeypatch):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    from app.services.proofreading import Issue
    import app.services.proofreading_worker as worker

    def check(cues, mode):
        return tuple(
            (Issue(8, 15, "Spelling", ("kauppa",), "spelling"),)
            if "kaupppa" in cue.text
            else ()
            for cue in cues
        )

    monkeypatch.setattr(worker, "check_snapshot", check)

    seg = CaptionSegment(
        start_ms=0,
        end_ms=1000,
        text="Tämä on kaupppa",
        words=[
            WordSpan(0, 300, "Tämä"),
            WordSpan(300, 600, "on"),
            WordSpan(600, 1000, "kaupppa"),
        ],
    )
    panel.set_segments([seg])

    qtbot.waitUntil(lambda: bool(panel.proofreading_for_row(0)))
    assert panel.proofreading_for_row(0)[0].start == 8

    emitted = []
    panel.segments_updated.connect(emitted.append)
    panel._replace_word(0, 8, 15, "kauppa")

    assert panel.segments[0].text == "Tämä on kauppa"
    assert len(emitted) == 1
    # The corrected row is re-checked, not served from the stale cache.
    assert panel.proofreading_for_row(0) == ()


def test_caption_panel_spell_check_disabled_without_voikko(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    class _Unavailable:
        available = False

    panel.combo_proofreading.setCurrentIndex(0)
    seg = CaptionSegment(
        start_ms=0, end_ms=1000, text="kaupppa", words=[WordSpan(0, 1000, "kaupppa")]
    )
    panel.set_segments([seg])

    assert panel.proofreading_for_row(0) == ()


def test_caption_panel_edit_timecode_cell(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(
        start_ms=0, end_ms=1000, text="First", words=[WordSpan(0, 1000, "First")]
    )
    seg2 = CaptionSegment(
        start_ms=2000,
        end_ms=3000,
        text="Second",
        words=[WordSpan(2000, 3000, "Second")],
    )
    panel.set_segments([seg1, seg2])

    emitted = []
    panel.segments_updated.connect(emitted.append)

    # Retype the second cue's start as mm:ss.t
    panel.cue_table.item(1, 0).setText("00:01.5")
    assert panel.segments[1].start_ms == 1500
    assert panel.segments[1].words[0].start_ms == 1500
    assert len(emitted) == 1

    # Gibberish is rejected and the cell snaps back to the cue's own time.
    panel.cue_table.item(1, 0).setText("not a time")
    assert panel.segments[1].start_ms == 1500
    assert panel.cue_table.item(1, 0).text() == "00:01.500"

    # A start dragged before the previous cue's end is clamped to it.
    panel.cue_table.item(1, 0).setText("00:00.2")
    assert panel.segments[1].start_ms == 1000


def test_caption_panel_nudge_selected_cue(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg = CaptionSegment(
        start_ms=1000,
        end_ms=2000,
        text="Nudge me",
        words=[WordSpan(1000, 1500, "Nudge"), WordSpan(1500, 2000, "me")],
    )
    panel.set_segments([seg])
    panel.cue_table.selectRow(0)

    panel.nudge_selected_cue(100, "end")
    assert panel.segments[0].end_ms == 2100
    assert panel.segments[0].words[-1].end_ms == 2100

    panel.nudge_selected_cue(-100, "start")
    assert panel.segments[0].start_ms == 900

    panel.nudge_selected_cue(100, "both")
    assert (panel.segments[0].start_ms, panel.segments[0].end_ms) == (1000, 2200)


def test_caption_panel_delete_empty_slot_stretches_previous_cue(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(
        start_ms=0, end_ms=1000, text="First", words=[WordSpan(0, 1000, "First")]
    )
    seg2 = CaptionSegment(
        start_ms=1000,
        end_ms=1800,
        text="Second",
        words=[WordSpan(1000, 1800, "Second")],
    )
    panel.set_segments([seg1, seg2])

    panel.cue_table.selectRow(1)
    panel.btn_shift_prev.click()  # empties the second cue
    panel.btn_delete_empty.click()

    assert len(panel.segments) == 1
    # The freed time goes to the cue that absorbed the words.
    assert panel.segments[0].end_ms == 1800


def test_caption_panel_split_before_word_under_pointer(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg = CaptionSegment(
        start_ms=0,
        end_ms=1500,
        text="Hei moi Joo kiitos",
        words=[
            WordSpan(0, 300, "Hei"),
            WordSpan(300, 600, "moi"),
            WordSpan(600, 900, "Joo"),
            WordSpan(900, 1500, "kiitos"),
        ],
    )
    panel.set_segments([seg])

    # A point just inside the word "Joo", measured the way the table lays it out.
    rect = panel.cue_table.visualItemRect(panel.cue_table.item(0, COL_TEXT)).adjusted(
        4, 0, -4, 0
    )
    metrics = QFontMetrics(panel.cue_table.font())
    pos = QPoint(rect.left() + metrics.horizontalAdvance("Hei moi ") + 1, rect.top())
    assert panel._token_under(0, pos) == 2

    emitted = []
    panel.segments_updated.connect(emitted.append)
    panel._split_cue(0, panel._token_under(0, pos))

    assert [s.text for s in panel.segments] == ["Hei moi", "Joo kiitos"]
    assert panel.segments[0].break_after is True
    assert panel.cue_table.rowCount() == 2
    assert panel.cue_table.currentRow() == 0
    assert len(emitted) == 1


def test_caption_panel_in_and_out_take_the_exact_playback_time(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg1 = CaptionSegment(
        start_ms=0, end_ms=1000, text="First", words=[WordSpan(0, 1000, "First")]
    )
    seg2 = CaptionSegment(
        start_ms=1000,
        end_ms=2000,
        text="Second",
        words=[WordSpan(1000, 2000, "Second")],
    )
    panel.set_segments([seg1, seg2])
    panel.cue_table.selectRow(1)

    assert panel.set_active_start(1234) is True
    assert panel.set_active_end(2567) is True

    cue = panel.segments[1]
    assert (cue.start_ms, cue.end_ms) == (1234, 2567)
    # The table shows the value to the millisecond, not rounded to a tenth.
    assert panel.cue_table.item(1, 0).text() == "00:01.234"
    assert panel.cue_table.item(1, 1).text() == "00:02.567"


def test_caption_panel_in_and_out_need_an_active_cue(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    seg = CaptionSegment(
        start_ms=0, end_ms=1000, text="Only", words=[WordSpan(0, 1000, "Only")]
    )
    panel.set_segments([seg])

    assert panel.cue_table.currentRow() == -1
    assert panel.set_active_start(500) is False
    assert panel.set_active_end(500) is False
    assert (seg.start_ms, seg.end_ms) == (0, 1000)


def test_format_timestamp_keeps_milliseconds():
    assert format_timestamp(61005) == "01:01.005"
    assert format_timestamp(1234) == "00:01.234"


def test_caption_panel_shows_duration_and_flags_cues_that_do_not_fit_their_text(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    fits = CaptionSegment(
        start_ms=0, end_ms=2000, text="Kuinka huolissanne olette", words=[]
    )
    too_fast = CaptionSegment(
        start_ms=2000,
        end_ms=2500,
        text="Eli ei puhuttu pienistä drooneista",
        words=[],
    )
    panel.set_segments([fits, too_fast])

    assert panel.cue_table.item(0, COL_DURATION).text() == "2.00 s"
    assert panel.cue_table.item(1, COL_DURATION).text() == "0.50 s"
    assert "too fast" in panel.cue_table.item(1, COL_DURATION).toolTip()
    assert "too fast" not in panel.cue_table.item(0, COL_DURATION).toolTip()

    # Lengthening the cue clears the flag, and the cell follows the new time.
    panel._retime_segment(1, 2000, 4000)
    assert panel.cue_table.item(1, COL_DURATION).text() == "2.00 s"
    assert "too fast" not in panel.cue_table.item(1, COL_DURATION).toolTip()

    # Editing the text re-checks the cue against its time.
    panel.cue_table.item(0, COL_TEXT).setText("Joo")
    assert "too slow" in panel.cue_table.item(0, COL_DURATION).toolTip()


def test_caption_panel_reuses_its_rows_when_the_list_changes_shape(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.resize(300, 600)
    panel.show()

    first = [
        CaptionSegment(start_ms=i * 1000, end_ms=i * 1000 + 900, text=f"cue {i}")
        for i in range(5)
    ]
    panel.set_segments(first)
    qtbot.wait(20)
    assert panel.cue_table.rowCount() == 5

    # Fewer cues, and a changed one among them: the table shows exactly that.
    long_text = " ".join(["sanoja"] * 30)
    second = [first[0], CaptionSegment(5000, 9000, long_text), first[4]]
    panel.set_segments(second)
    qtbot.wait(20)
    assert panel.cue_table.rowCount() == 3
    assert [panel.cue_table.item(r, COL_TEXT).text() for r in range(3)] == [
        "cue 0",
        long_text,
        "cue 4",
    ]
    assert panel.cue_table.item(1, 0).text() == format_timestamp(5000)
    assert panel.cue_table.item(2, 1).text() == format_timestamp(4900)
    # The row that got the long text is measured again and grows.
    assert panel.cue_table.rowHeight(1) > panel.cue_table.rowHeight(0)

    # More cues again: the new rows get cells of their own.
    panel.set_segments(first + [CaptionSegment(6000, 7000, "cue 5")])
    assert panel.cue_table.rowCount() == 6
    assert panel.cue_table.item(5, COL_TEXT).text() == "cue 5"
    assert panel.cue_table.item(1, COL_TEXT).text() == "cue 1"


def test_caption_panel_finds_the_playhead_cue_by_identity(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    # Two cues that compare equal: the one under the playhead is the object
    # the window passed, not the first that looks like it.
    twin_a = CaptionSegment(start_ms=0, end_ms=1000, text="sama")
    twin_b = CaptionSegment(start_ms=0, end_ms=1000, text="sama")
    other = CaptionSegment(start_ms=2000, end_ms=3000, text="toinen")
    panel.set_segments([twin_a, twin_b, other])

    panel.set_playhead_segment(twin_b)
    assert panel.cue_table.currentRow() == 1
    assert panel.active_row() == 1

    # A copy that is equal but not in the table still selects its twin.
    panel.set_playhead_segment(CaptionSegment(2000, 3000, "toinen"))
    assert panel.cue_table.currentRow() == 2

    # After the list is rebuilt the map follows the new rows.
    panel.set_segments([other, twin_a])
    panel.set_playhead_segment(twin_a)
    assert panel.cue_table.currentRow() == 1
    panel.set_playhead_segment(None)
    assert panel.cue_table.selectionModel().selectedRows() == []


def test_caption_panel_row_for_binary_search(qtbot):
    """Verify O(log N) bisect fallback in _row_for handles equality lookup, boundaries, and missing items."""
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)

    # 1. Empty state
    panel.set_segments([])
    assert panel._row_for(None) == -1
    assert panel._row_for(CaptionSegment(1000, 2000, "hello")) == -1

    # 2. Populated list
    seg0 = CaptionSegment(start_ms=1000, end_ms=2000, text="first")
    seg1_a = CaptionSegment(start_ms=3000, end_ms=4000, text="second_a")
    seg1_b = CaptionSegment(start_ms=3000, end_ms=4500, text="second_b")
    seg2 = CaptionSegment(start_ms=5000, end_ms=6000, text="third")
    panel.set_segments([seg0, seg1_a, seg1_b, seg2])

    # None returns -1
    assert panel._row_for(None) == -1

    # Exact identity matches return immediately from _row_of
    assert panel._row_for(seg0) == 0
    assert panel._row_for(seg1_a) == 1
    assert panel._row_for(seg1_b) == 2
    assert panel._row_for(seg2) == 3

    # Cloned/equivalent objects with different identity hit the bisect path
    assert panel._row_for(CaptionSegment(1000, 2000, "first")) == 0
    assert panel._row_for(CaptionSegment(3000, 4000, "second_a")) == 1
    assert panel._row_for(CaptionSegment(3000, 4500, "second_b")) == 2
    assert panel._row_for(CaptionSegment(5000, 6000, "third")) == 3

    # Segments not present in the table
    # Before all
    assert panel._row_for(CaptionSegment(500, 900, "before")) == -1
    # Same start time as seg0 but different end/text
    assert panel._row_for(CaptionSegment(1000, 2000, "different_text")) == -1
    # In between
    assert panel._row_for(CaptionSegment(2500, 2800, "gap")) == -1
    # After all
    assert panel._row_for(CaptionSegment(7000, 8000, "after")) == -1


def test_stale_proofreading_menu_action_does_not_replace(qtbot):
    from app.services.proofreading import Issue

    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.set_segments([CaptionSegment(0, 1000, "Changed text")])
    panel._apply_proofreading(
        0, Issue(0, 3, "Test", ("new",), "grammar"), "new", "Old text"
    )
    assert panel.segments[0].text == "Changed text"


def test_proofreading_defaults_and_off_clear_results(qtbot):
    from app.services.proofreading import Issue

    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    assert panel.combo_proofreading.currentData() == "errors"
    panel.set_segments([CaptionSegment(0, 1000, "He ei")])
    panel.proofreader.rows = ((Issue(3, 5, "Test", ("eivät",), "grammar"),),)
    panel.combo_proofreading.setCurrentIndex(0)
    assert panel.proofreading_for_row(0) == ()


def test_strip_follows_retiming_of_the_selected_caption(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.set_segments([CaptionSegment(start_ms=5100, end_ms=8200, text="Moikka")])
    panel.cue_table.selectRow(0)
    assert "00:08.200" in panel.strip_label.text()

    # A timecode edit in the table refreshes the strip...
    panel._retime_segment(0, 5100, 9000)
    assert "00:09.000" in panel.strip_label.text()

    # ...and so does a timeline drag landing on the same cue object.
    panel.cue_moved_on_timeline(panel.segments[0])
    panel.segments[0].end_ms = 10000
    panel.cue_moved_on_timeline(panel.segments[0])
    assert "00:10.000" in panel.strip_label.text()


def test_every_action_button_is_reachable_in_a_tab(qtbot):
    """Every control the pre-tabs header had must live on some tab page.

    A button that is created but never placed in a layout is invisible and
    unreachable - this guards the tabs rebuild against orphaning a control.
    """
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.show()

    buttons = [
        panel.btn_transcribe,
        panel.btn_orukeet_settings,
        panel.btn_add_cue,
        panel.btn_autoplace,
        panel.btn_combine_syllables,
        panel.btn_group_words,
        panel.btn_fix_orphans,
        panel.btn_save,
        panel.btn_mark_start,
        panel.btn_mark_end,
        panel.btn_shift_prev,
        panel.btn_shift_next,
        panel.btn_delete_empty,
    ]
    pages = {panel.tab_stack.widget(i) for i in range(panel.tab_stack.count())}
    assert len(pages) == panel.tab_bar.count()
    for button in buttons:
        chain = []
        ancestor = button.parentWidget()
        while ancestor is not None:
            chain.append(ancestor)
            ancestor = ancestor.parentWidget()
        home = next((page for page in pages if page in chain), None)
        assert home is not None, f"{button.text()!r} is on no tab page"
        panel.tab_bar.setCurrentIndex(panel.tab_stack.indexOf(home))
        assert button.isVisible(), f"{button.text()!r} not visible on its tab"
