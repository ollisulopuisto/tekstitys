"""Motion follows Selkeä's Motion page: it shows what changed, follows the system's
reduced motion, and stands still while the video plays."""

import ast
from pathlib import Path

import pytest
from PySide6.QtWidgets import QWidget

from app import motion
from app.models.captions import CaptionSegment
from app.views.caption_panel import COL_TEXT, CaptionPanelWidget
from app.views.main_window import MainWindow
from app.views.toast import Toast

APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture
def moving(monkeypatch):
    monkeypatch.setattr(motion, "reduced", lambda: False)


@pytest.fixture
def host(qtbot):
    widget = QWidget()
    widget.resize(900, 600)
    qtbot.addWidget(widget)
    widget.show()
    return widget


@pytest.fixture
def window(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.set_caption_segments(
        [CaptionSegment(i * 1000, i * 1000 + 900, f"line {i}") for i in range(60)]
    )
    window.project.is_dirty = False
    yield window
    window.project.is_dirty = False


def edit(window, row, text):
    window.caption_panel.cue_table.item(row, COL_TEXT).setText(text)


def test_every_animation_goes_through_the_module_that_can_turn_it_off():
    """So no new one can forget reduced motion."""
    kinds = {"QPropertyAnimation", "QVariantAnimation", "QTimeLine", "QEasingCurve"}
    found = {
        f"{path.name}: {name.id}"
        for path in APP.rglob("*.py")
        if path.name != "motion.py"
        for name in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(name, ast.Name) and name.id in kinds
    }
    assert not found


def test_with_reduced_motion_the_end_is_there_at_once(qtbot, host, monkeypatch):
    monkeypatch.setattr(motion, "reduced", lambda: True)
    seen = []
    motion.play(host, "base", "standard", seen.append, lambda: seen.append("done"))
    assert seen == [1.0, "done"]


def test_motion_goes_from_start_to_end_and_ends_once(qtbot, host, moving):
    seen, ends = [], []
    motion.play(host, "base", "standard", seen.append, lambda: ends.append(1))
    assert not ends
    qtbot.waitUntil(lambda: ends == [1])
    assert seen[-1] == 1.0 and seen == sorted(seen)


def test_a_finished_animation_does_not_stay_with_its_owner(qtbot, host, moving):
    """Nothing left holds the owner: not the step, not the end, not a child."""
    ends = []
    motion.play(host, "base", "standard", lambda part: None, lambda: ends.append(1))
    qtbot.waitUntil(lambda: ends == [1])
    qtbot.waitUntil(lambda: not host.findChildren(motion.QVariantAnimation))


def test_the_system_is_asked_about_reduced_motion():
    assert isinstance(motion.system_reduces_motion(), bool)


def test_a_toast_eases_in_and_out(qtbot, host, moving):
    toast = Toast(host)
    toast.say("Open a video first.")
    assert toast.isVisible() and toast.opacity() < 1
    qtbot.waitUntil(lambda: toast.opacity() == 1)
    toast.close_button.click()
    assert toast.isVisible()
    qtbot.waitUntil(lambda: not toast.isVisible())


def test_a_toast_on_its_way_out_does_nothing_more(qtbot, host, moving):
    runs = []
    toast = Toast(host)
    toast.say("Open a video first.", action=("Open video…", lambda: runs.append(1)))
    toast.action_button.click()
    toast.action_button.click()
    assert runs == [1]


def test_a_message_that_comes_as_another_leaves_stays(qtbot, host, moving):
    toast = Toast(host)
    toast.say("One.")
    toast.close_button.click()
    toast.say_error("Two.")
    qtbot.wait(300)
    assert toast.isVisible() and toast.opacity() == 1 and toast.text() == "Two."
    toast.close_button.click()
    qtbot.waitUntil(lambda: not toast.isVisible())


def test_a_toast_does_not_move_while_the_video_plays(host, moving):
    toast = Toast(host, still=lambda: True)
    toast.say("Open a video first.")
    assert toast.opacity() == 1
    toast.close_button.click()
    assert not toast.isVisible()


def test_undo_and_redo_say_what_they_did_and_offer_the_way_back(window):
    edit(window, 2, "changed")
    window._undo_project()
    assert window.toast.text() == "Undid: text change"
    assert window.caption_panel.row_flash.rows == [2]
    window.toast.action_button.click()
    assert window.project.segments[2].text == "changed"
    assert window.toast.text() == "Redid: text change"
    window.toast.action_button.click()
    assert window.project.segments[2].text == "line 2"


def test_undo_with_nothing_to_undo_says_nothing(window):
    for _ in range(5):
        window._undo_project()
    window.toast.close_button.click()
    window._undo_project()
    assert not window.toast.isVisible()


def test_a_changed_row_out_of_sight_is_brought_into_sight(window):
    edit(window, 55, "far away")
    table = window.caption_panel.cue_table
    table.scrollToTop()
    window._undo_project()
    rect = table.visualItemRect(table.item(55, COL_TEXT))
    assert table.viewport().rect().intersects(rect)


def test_the_flash_fades_and_goes(qtbot, window, moving):
    edit(window, 2, "changed")
    window._undo_project()
    flash = window.caption_panel.row_flash
    assert flash.isVisible() and not flash.outlined
    qtbot.waitUntil(lambda: not flash.isVisible())
    assert flash.rows == []


def test_with_reduced_motion_the_rows_have_a_still_outline(window):
    edit(window, 2, "changed")
    window._undo_project()
    flash = window.caption_panel.row_flash
    assert flash.isVisible() and flash.outlined and flash.timer.isActive()
    flash.timer.timeout.emit()
    assert not flash.isVisible()


def test_the_flash_is_drawn_on_its_row_and_nowhere_else(qtbot):
    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    panel.resize(500, 900)
    panel.show()
    panel.set_segments(
        [CaptionSegment(i * 1000, i * 1000 + 900, "a") for i in range(9)]
    )
    table = panel.cue_table

    def rows_that_differ(change):
        before = table.grab().toImage()
        change()
        after = table.grab().toImage()
        offset = table.viewport().geometry().top()
        rows = set()
        for row in range(5):
            top = table.rowViewportPosition(row) + offset
            for y in range(top + 1, top + table.rowHeight(row) - 1):
                if any(
                    before.pixel(x, y) != after.pixel(x, y)
                    for x in range(5, before.width() - 5, 9)
                ):
                    rows.add(row)
        return rows

    assert rows_that_differ(lambda: panel.row_flash.flash([1, 3])) == {1, 3}


def test_a_click_goes_through_the_flash(window):
    from PySide6.QtCore import Qt

    flash = window.caption_panel.row_flash
    assert flash.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_new_captions_end_the_flash(window):
    edit(window, 2, "changed")
    window._undo_project()
    window.set_caption_segments([CaptionSegment(0, 900, "other")])
    assert window.caption_panel.row_flash.rows == []
