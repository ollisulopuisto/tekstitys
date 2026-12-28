"""The strip holds actions only; every render setting lives behind Output."""

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel

from app.models.project import VideoMetadata
from app.services import render_settings
from app.services.render_settings import BUMPERS
from app.views.main_window import MainWindow


def _strip_widgets(window):
    return [
        window.action_bar.itemAt(i).widget() for i in range(window.action_bar.count())
    ]


def test_strip_is_actions_then_output_then_render(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    widgets = _strip_widgets(window)
    assert widgets == [
        window.open_btn,
        window.save_btn,
        window.review_btn,
        window.broll_btn,
        window.thumb_btn,
        window.output_btn,
        window.render_btn,
    ]
    for setting in (
        window.format_combo,
        window.proof_combo,
        window.crop_combo,
        window.bumpers_btn,
        window.bug_btn,
    ):
        assert setting not in widgets


def test_output_button_opens_a_panel_with_every_render_setting(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    panel = window.output_panel
    for setting in (
        window.format_combo,
        window.proof_combo,
        window.crop_combo,
        window.bumpers_btn,
        window.bug_btn,
    ):
        assert setting.parentWidget() is panel
    assert not panel.isVisible()
    window.output_btn.click()
    assert panel.isVisible()


def test_output_summary_tracks_the_settings(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    # What a new video gets anyway is not listed; the tooltip still says it all.
    assert window.output_btn.text() == "Output"
    assert "+720p" in window.output_btn.toolTip()
    assert "No logo" in window.output_btn.toolTip()

    window.format_combo.setCurrentIndex(window.format_combo.findData("9:16"))
    assert "9:16" in window.output_btn.text()

    window.proof_combo.setCurrentIndex(window.proof_combo.findData(0))
    assert "No proof" in window.output_btn.text()

    QSettings().setValue(BUMPERS["intro"], "/tmp/channel-ident.mov")
    window._update_bumpers_button()
    assert "+ intro" in window.output_btn.text()
    assert "No logo" not in window.output_btn.text()


def test_video_menu_opens_the_output_panel(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    video = next(a.menu() for a in window.menuBar().actions() if a.text() == "Video")
    action = next(a for a in video.actions() if a.objectName() == "output_settings")
    assert not window.output_panel.isVisible()
    action.trigger()
    assert window.output_panel.isVisible()


def _change_logo(window):
    render_settings.set_bug_path("/tmp/logo.png")
    window._show_video_settings()


def _logo_off_here(window):
    window.project.video = VideoMetadata(path="/tmp/has-its-own.mp4")
    _change_logo(window)
    window.bug_here.click()


def _change_bumpers(window):
    QSettings().setValue(BUMPERS["outro"], "/tmp/outro.mov")
    window._update_bumpers_button()


# How to change each control in the panel, and what the tile then says.
CHANGES = {
    "format_combo": (lambda w: _pick(w.format_combo, "1:1"), "1:1"),
    "proof_combo": (lambda w: _pick(w.proof_combo, 540), "+540p"),
    "crop_combo": (lambda w: _pick(w.crop_combo, "end"), "Crop from end"),
    "bumpers_btn": (_change_bumpers, "+ outro"),
    "bug_btn": (_change_logo, "+ logo"),
    "bug_here": (_logo_off_here, "Logo off"),
}


def _pick(combo, value):
    combo.setCurrentIndex(combo.findData(value))


def _wide_video(window):
    frame = QPixmap(1920, 1080)
    frame.fill(Qt.GlobalColor.black)
    window.player.canvas.set_fallback_pixmap(frame)
    window._on_video_size_changed(1920, 1080)


def test_every_control_in_the_panel_is_covered_here(qtbot):
    """A new render setting must be named on the tile too, so it needs a line in
    CHANGES before this passes."""
    window = MainWindow()
    qtbot.addWidget(window)
    names = {
        name
        for name, value in vars(window).items()
        if isinstance(value, (QComboBox, QAbstractButton))
        and value.parentWidget() is window.output_panel
    }
    assert names == set(CHANGES)


@pytest.mark.parametrize("control", CHANGES)
def test_a_changed_setting_is_on_the_tile_and_in_its_tooltip(qtbot, control):
    window = MainWindow()
    qtbot.addWidget(window)
    _pick(window.format_combo, "9:16")
    _wide_video(window)
    change, says = CHANGES[control]
    assert says not in window.output_btn.text()
    change(window)
    assert says in window.output_btn.text()
    assert says in window.output_btn.toolTip()


def test_the_crop_is_named_only_while_the_shapes_differ(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    _wide_video(window)
    _pick(window.crop_combo, "end")
    # The export has the video's own shape: nothing is cropped.
    assert "Crop" not in window.output_btn.toolTip()
    _pick(window.format_combo, "9:16")
    assert "Crop from end" in window.output_btn.text()
    # Fitting the whole frame is the default: in the tooltip, not on the tile.
    _pick(window.crop_combo, "fit")
    assert "black bars" in window.output_btn.toolTip()
    assert "black bars" not in window.output_btn.text()
    # Another video, of the export's own shape, ends the offer.
    _pick(window.crop_combo, "end")
    tall = QPixmap(1080, 1920)
    tall.fill(Qt.GlobalColor.black)
    window.player.canvas.set_fallback_pixmap(tall)
    window._on_video_size_changed(1080, 1920)
    assert "Crop" not in window.output_btn.text()


def test_the_panel_is_on_the_forms_grid(qtbot):
    """Selkeä, Forms: one label column, and every field starts on the same line."""
    window = MainWindow()
    qtbot.addWidget(window)
    _pick(window.format_combo, "9:16")
    _wide_video(window)
    window._show_output_panel()
    fields = [getattr(window, name) for name in CHANGES]
    assert all(field.isVisible() for field in fields)
    assert len({field.x() for field in fields}) == 1
    labels = [x for x in window.output_panel.findChildren(QLabel) if x.isVisible()]
    assert {label.width() for label in labels} == {128}


def test_every_choice_in_the_panel_fits_its_field(qtbot):
    """Also when the crop, whose choices are the longest, is not offered."""
    window = MainWindow()
    qtbot.addWidget(window)
    window._show_output_panel()
    shown = [window.format_combo, window.proof_combo]
    _pick(window.format_combo, "9:16")
    _wide_video(window)
    for combo in (*shown, window.crop_combo):
        widest = max(
            combo.fontMetrics().horizontalAdvance(combo.itemText(i))
            for i in range(combo.count())
        )
        assert combo.width() >= widest + 34, combo.itemText(0)  # padding and arrow


def test_the_check_in_the_panel_looks_like_the_ones_in_settings(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    assert "QCheckBox::indicator:checked" in window.bug_here.styleSheet()
