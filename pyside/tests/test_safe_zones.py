"""The platforms' safe zones are drawn while a caption is being placed, and the
platforms a person picked are still picked the next time."""

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from app.views.main_window import MainWindow
from app.views.video_canvas import SAFE_PLATFORMS

TABS = ("1 Transcribe", "2 Edit", "3 Style", "4 Position", "5 Thumbnail")


@pytest.fixture
def window(qtbot):
    made = MainWindow()
    qtbot.addWidget(made)
    made.resize(1280, 800)
    return made


def _open_tab(window, title):
    bar = window.caption_panel.tab_bar
    index = next(i for i in range(bar.count()) if bar.tabText(i).startswith(title))
    bar.setCurrentIndex(index)


def _zones_are_drawn(window) -> bool:
    """Read off the picture, not off a flag: a zone's label badge is a solid
    block of its platform's colour."""
    image = window.player.canvas.grab().toImage()
    colours = {p.color for p in SAFE_PLATFORMS.values()}
    return any(
        image.pixelColor(x, y).name() in colours
        for x in range(0, image.width(), 3)
        for y in range(0, image.height(), 3)
    )


def _mouse(canvas, kind, y):
    down = kind != QEvent.Type.MouseButtonRelease
    point = QPointF(canvas.width() / 2, y)
    event = QMouseEvent(
        kind,
        point,
        canvas.mapToGlobal(point),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton if down else Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.event(event)


@pytest.mark.parametrize("title", TABS)
def test_the_zones_show_in_the_position_tab_alone(window, title):
    _open_tab(window, "3 Style" if title != "3 Style" else "2 Edit")
    _open_tab(window, title)
    assert _zones_are_drawn(window) == (title == "4 Position")


def test_the_zones_are_hidden_when_the_app_opens(window):
    assert not _zones_are_drawn(window)


def test_dragging_a_caption_shows_the_zones_until_it_is_dropped(window):
    canvas = window.player.canvas
    canvas.grab()
    rect = canvas._get_canvas_rect()
    y = rect.top() + rect.height() * canvas.anchor_y_pct / 100
    _mouse(canvas, QEvent.Type.MouseButtonPress, y)
    assert canvas.is_dragging
    assert _zones_are_drawn(window)
    _mouse(canvas, QEvent.Type.MouseButtonRelease, y)
    assert not _zones_are_drawn(window)


def test_a_platform_switched_off_is_not_drawn_in_the_position_tab(window):
    _open_tab(window, "4 Position")
    for button in ("btn_safe_tiktok", "btn_safe_reels", "btn_safe_shorts"):
        getattr(window.caption_panel, button).click()
    assert not _zones_are_drawn(window)


@pytest.mark.parametrize(
    "off", [["tiktok"], ["reels", "shorts"], ["tiktok", "reels", "shorts"]]
)
def test_the_chosen_platforms_are_remembered(window, qtbot, off):
    for platform in off:
        getattr(window.caption_panel, f"btn_safe_{platform}").click()
    left = set(SAFE_PLATFORMS) - set(off)

    again = MainWindow()
    qtbot.addWidget(again)
    assert again.caption_panel.active_safe_platforms == left
    assert again.player.canvas.active_safe_platforms == left
    for platform in SAFE_PLATFORMS:
        button = getattr(again.caption_panel, f"btn_safe_{platform}")
        assert button.isChecked() == (platform in left)


def test_all_platforms_are_on_until_someone_chooses(window):
    assert window.caption_panel.active_safe_platforms == set(SAFE_PLATFORMS)
