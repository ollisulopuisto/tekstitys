"""Playing the video, or only looking at the captions, never edits the project.

The table told its "a cell was edited" handler about every change to a cell, its
colour too, so moving the playhead re-timed each caption it came to, made the
project unsaved and added to the undo history."""

import copy

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from test_project_safety import _window

from app.models.captions import CaptionSegment

# Overlaps, a gap and an empty caption: what re-timing would "put right".
CAPTIONS = [(0, 1200), (1000, 2000), (1990, 2600), (4000, 4001), (4001, 6001)]


@pytest.fixture
def window(qtbot):
    window = _window(qtbot)
    window.set_caption_segments(
        [CaptionSegment(a, b, f"caption {a}" if b - a > 1 else "") for a, b in CAPTIONS]
    )
    window.project.is_dirty = False
    return window


def state(window):
    history = window._histories[window._history_key()]
    return (
        copy.deepcopy(window.project.segments),
        window.project.is_dirty,
        len(history.nodes),
    )


def test_playing_through_changes_nothing(window):
    before = state(window)
    for _ in range(2):
        for ms in range(0, 7000, 40):
            window._on_position_changed(ms)
    assert state(window) == before


def test_selecting_each_caption_changes_nothing(window):
    before = state(window)
    for segment in window.project.segments:
        window._on_segment_selected(segment)
    assert state(window) == before


def test_the_look_of_a_cell_is_not_an_edit(window):
    panel = window.caption_panel
    edits = []
    panel.segment_updated.connect(edits.append)
    panel.segments_updated.connect(edits.append)
    looks = {
        Qt.ItemDataRole.BackgroundRole: QBrush(QColor("red")),
        Qt.ItemDataRole.ForegroundRole: QBrush(QColor("blue")),
        Qt.ItemDataRole.FontRole: QFont("Lato"),
        Qt.ItemDataRole.ToolTipRole: "note",
        Qt.ItemDataRole.TextAlignmentRole: Qt.AlignmentFlag.AlignRight,
    }
    for row in range(panel.cue_table.rowCount()):
        for column in range(panel.cue_table.columnCount()):
            for role, value in looks.items():
                panel.cue_table.item(row, column).setData(role, value)
    assert edits == []


def test_typing_a_new_time_is_still_an_edit(window):
    panel = window.caption_panel
    panel.cue_table.item(4, 1).setText("00:07.000")
    assert window.project.segments[4].end_ms == 7000
    assert window.project.is_dirty
