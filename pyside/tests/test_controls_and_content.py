"""Selkeä, "Controls beside the content": a button never looks like a caption
block, and at rest the window says only what differs from the default."""

import re

import pytest
from PySide6.QtWidgets import QAbstractButton, QLabel, QPushButton, QToolButton

from app import theme
from app.models.captions import CaptionSegment
from app.views.main_window import MainWindow
from app.views.tile_buttons import SMALL_QSS, TILE_QSS
from app.views.timeline import VisualTimelineWidget


@pytest.fixture
def window(qtbot):
    made = MainWindow()
    qtbot.addWidget(made)
    return made


def _rule(css: str, selector: str) -> str:
    found = re.search(rf"(?:^|\}})\s*{re.escape(selector)}\s*\{{([^}}]*)\}}", css)
    assert found, f"no rule for {selector}"
    return found[1]


@pytest.mark.parametrize(
    ("css", "selector"),
    [(TILE_QSS, "QToolButton#tile"), (SMALL_QSS, "QPushButton")],
)
def test_a_command_beside_the_content_has_a_fill_and_no_outline(css, selector):
    rest = _rule(css, selector)
    assert "background-color: $surface_active" in rest
    assert "border: 1px solid transparent" in rest
    assert "$text_disabled" in _rule(css, f"{selector}:disabled")
    assert "background-color: $surface_panel" in _rule(css, f"{selector}:disabled")
    assert "$focus_ring" in _rule(css, f"{selector}:focus")


def test_every_button_always_on_screen_is_soft(window):
    """Not only the ones named here: a new button in the window that is left with
    the dialogs' outlined look fails too."""
    outlined = []
    colour_samples = {window.caption_panel.btn_text_color}
    colour_samples.add(window.caption_panel.btn_hi_color)
    colour_samples.add(window.caption_panel.btn_progress_color)
    colour_samples.add(window.caption_panel.btn_track_color)
    for button in window.centralWidget().findChildren(QAbstractButton):
        if not isinstance(button, (QPushButton, QToolButton)):
            continue
        if button in colour_samples or button.objectName().startswith("qt_"):
            continue
        if button.objectName() in ("primary", "segment") or not button.text():
            continue
        # The nearest style sheet that says what a button looks like.
        widget = button
        while widget is not window:
            if "background-color" in widget.styleSheet() and re.search(
                r"Q(Push|Tool)Button", widget.styleSheet()
            ):
                break
            widget = widget.parentWidget()
        if widget is window or "1px solid transparent" not in widget.styleSheet():
            outlined.append(button.text())
    # A safe zone that is on carries its platform's colour as its outline.
    assert set(outlined) <= {"TikTok", "Reels", "Shorts"}


def test_the_controls_and_the_content_are_on_different_levels(window):
    assert (
        f"background-color: {theme.token('surface_raised')}"
        in window.centralWidget().styleSheet()
    )
    table = window.caption_panel.cue_table.styleSheet()
    assert f"background-color: {theme.token('surface_panel')}" in table


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_text_on_a_soft_button_passes_contrast(scheme):
    tokens = theme.build(scheme, None)
    for surface in ("surface_active", "surface_hover"):
        assert theme.contrast(tokens["text"], tokens[surface]) >= 4.5


def test_a_caption_block_has_square_corners(qtbot):
    """Its edges are edit points, and a rounded block looks like a button."""
    timeline = VisualTimelineWidget()
    qtbot.addWidget(timeline)
    timeline.setFixedSize(400, 140)
    timeline.set_duration(1000)
    timeline.set_segments([CaptionSegment(start_ms=250, end_ms=750, text="")])
    timeline.set_position(1000)
    image = timeline.grab().toImage()
    ratio = image.width() / 400
    top, height = timeline._lane_span(timeline._lane_of(timeline.segments[0]))
    left = timeline._ms_to_x(250)

    def at(x, y):
        return image.pixelColor(int(x * ratio), int(y * ratio)).lightness()

    track = at(left - 20, top + height / 2)
    # The outline is as strong at the very corner as along the side.
    side = abs(at(left, top + height / 2) - track)
    assert side > 5
    assert abs(at(left, top) - track) >= side


def test_the_edit_modes_are_one_joined_choice_without_the_accent(window):
    """Regular is the default, and a default that is on stays quiet."""
    buttons = window.edit_group.buttons()
    assert [b.objectName() for b in buttons] == ["segment"] * len(buttons)
    window.resize(1440, 900)
    window.show()
    window.layout().activate()
    for left, right in zip(buttons, buttons[1:]):
        assert right.geometry().left() - left.geometry().right() <= 1
    for button in buttons:
        assert button.width() < 200
        css = button.styleSheet()
        checked = _rule(css, "QToolButton#segment:checked")
        assert theme.token("surface_active") in checked
        assert theme.token("border_strong") in checked
        assert theme.token("accent") not in css


def test_a_toggle_that_is_on_is_neutral():
    for css, selector in (
        (TILE_QSS, "QToolButton#tile:checked"),
        (SMALL_QSS, "QPushButton:checked"),
    ):
        rule = _rule(css, selector)
        assert "$accent" not in rule
        assert "$border_strong" in rule


def test_at_rest_no_default_is_spelled_out(window):
    assert window.output_btn.text() == "Output"
    assert window.caption_panel.tab_bar.tabText(3) == "4 Position"


def test_the_window_does_not_talk_about_seek_times(window):
    """A measurement for the developer, not something a person can act on."""
    window._on_seek_latency(12.3)
    assert "ms" not in window.status.currentMessage()
    shown = [label.text() for label in window.player.findChildren(QLabel)]
    assert not [text for text in shown if "Seek" in text]
