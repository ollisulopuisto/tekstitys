"""One button per job, named for what it does.

Save was in two places, and "I / O" (the video's trim) sat beside "In / Out"
(a caption's times) with nothing to tell them apart."""

from collections import Counter

import pytest
from PySide6.QtWidgets import QAbstractButton

from app.views.main_window import MainWindow


@pytest.fixture
def buttons(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    return [
        b
        for b in window.centralWidget().findChildren(QAbstractButton)
        if b.text() and not b.objectName().startswith("qt_")
    ]


def test_no_two_buttons_in_the_window_have_the_same_name(buttons):
    """Every tab counts: the toolbar stays on screen beside all of them."""
    names = Counter(b.text().strip("◀▶ …").lower() for b in buttons)
    assert [name for name, n in names.items() if n > 1] == []


def test_no_button_is_named_by_its_key_alone(buttons):
    """A letter says which key to press, not what happens. Signs (+, −) are
    known everywhere."""
    assert [b.text() for b in buttons if b.text().isalpha() and len(b.text()) < 3] == []


def test_the_trim_and_the_caption_times_say_which_is_which(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    player, panel = window.player, window.caption_panel
    for button, key in ((player.mark_in_btn, "(I)"), (player.mark_out_btn, "(O)")):
        assert "trim" in button.text().lower()
        assert key in button.toolTip()
    for button in (panel.btn_mark_start, panel.btn_mark_end):
        assert "here" in button.text().lower()
        assert "caption" in button.toolTip().lower()
    # These move a word, not a time.
    for button in (panel.btn_shift_prev, panel.btn_shift_next):
        assert "word" in button.text().lower()
