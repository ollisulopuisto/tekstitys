"""UI label texts must fit where they are shown, on any window size we allow.

The tab bar once put the preset's name in the Style tab ("3 Style · Justified
(Two Flush Lines)"). The five tabs then needed more room than the sidebar has,
and a Mac, which elides instead of scrolling, cut every label: "1 Trans…",
"2 …". These tests fail for any label that outgrows its place, whatever its
text becomes.
"""

import pytest
from PySide6.QtWidgets import QAbstractButton

from app.views.main_window import MainWindow

SIZES = [(1060, 760), (720, 640), (1440, 900)]  # default, minimum, wide
LONGEST_PRESET = "Justified (Two Flush Lines)"


def _window(qtbot, size):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.resize(*size)
    qtbot.wait(50)
    return window


@pytest.mark.parametrize("size", SIZES)
def test_every_tab_label_has_the_room_it_needs(qtbot, size):
    window = _window(qtbot, size)
    panel = window.caption_panel
    combo = panel.combo_template
    combo.addItem("A custom preset with an unreasonably long name indeed", "custom")
    for index in (combo.findText(LONGEST_PRESET), combo.count() - 1):
        combo.setCurrentIndex(index)
        qtbot.wait(20)
        bar = panel.tab_bar
        assert bar.sizeHint().width() <= bar.width(), (
            size,
            [bar.tabText(i) for i in range(bar.count())],
        )


@pytest.mark.parametrize("size", SIZES)
def test_no_button_text_is_wider_than_its_button(qtbot, size):
    window = _window(qtbot, size)
    clipped = [
        (button.text(), button.width())
        for button in window.findChildren(QAbstractButton)
        if button.isVisible()
        and button.text()
        and button.fontMetrics().horizontalAdvance(button.text()) > button.width() - 6
    ]
    assert not clipped, clipped
