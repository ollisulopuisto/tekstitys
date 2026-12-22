from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QWidget

from app.models.captions import CaptionSegment
from app.views.caption_overlay import CaptionOverlayWidget


def test_caption_overlay_initial_state(qtbot):
    parent = QWidget()
    parent.resize(800, 600)
    overlay = CaptionOverlayWidget(parent)
    qtbot.addWidget(parent)

    assert overlay.current_segment is None
    assert overlay.anchor_y_pct == 80.0
    assert overlay.is_dragging is False


def test_caption_overlay_set_segment(qtbot):
    parent = QWidget()
    parent.resize(800, 600)
    overlay = CaptionOverlayWidget(parent)
    qtbot.addWidget(parent)

    seg = CaptionSegment(start_ms=1000, end_ms=2000, text="Hello world")
    overlay.set_segment(seg, anchor_y_pct=70.0)

    assert overlay.current_segment == seg
    assert overlay.anchor_y_pct == 70.0


def test_caption_overlay_mouse_drag(qtbot):
    parent = QWidget()
    parent.resize(800, 600)
    overlay = CaptionOverlayWidget(parent)
    qtbot.addWidget(parent)
    parent.show()

    seg = CaptionSegment(start_ms=1000, end_ms=2000, text="Drag me")
    overlay.set_segment(seg, anchor_y_pct=80.0)

    emitted_anchors = []
    overlay.anchor_changed.connect(emitted_anchors.append)

    # Click near 80% height (y = 480) and drag to 50% height (y = 300)
    start_pos = QPoint(400, 480)
    drag_pos = QPoint(400, 300)

    with qtbot.wait_signals([overlay.anchor_changed]):
        qtbot.mousePress(overlay, Qt.MouseButton.LeftButton, pos=start_pos)
        qtbot.mouseMove(overlay, pos=drag_pos)
        qtbot.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=drag_pos)

    assert len(emitted_anchors) > 0
    # Last emitted anchor should be ~50.0% (300 / 600 * 100)
    final_anchor = emitted_anchors[-1]
    assert 48.0 <= final_anchor <= 52.0


def test_the_anchor_badge_is_a_solid_accent_with_text_on_accent(qtbot, qapp):
    """A yellow accent must not turn the badge's white label unreadable."""
    from PySide6.QtGui import QColor, QPalette

    from app import theme

    original = QPalette(qapp.palette())
    palette = QPalette(original)
    palette.setColor(QPalette.ColorRole.Accent, QColor("#ffc600"))
    qapp.setPalette(palette)
    theme.refresh()
    try:
        parent = QWidget()
        parent.resize(400, 300)
        overlay = CaptionOverlayWidget(parent)
        qtbot.addWidget(parent)
        parent.show()
        overlay.resize(400, 300)
        overlay.is_dragging = True
        overlay.anchor_y_pct = 50.0
        image = overlay.grab().toImage()
        fill = QColor(theme.token("accent_fill")).rgb()
        ink = QColor(theme.token("text_on_accent_fill")).rgb()
        badge = [
            image.pixel(x, y)
            for x in range(16, 68)
            for y in range(150 - 22 + 1, 150 - 22 + 19)
        ]
        assert fill in badge, "the badge fill is not the solid accent"
        assert ink in badge, "the label is not the text-on-accent colour"
        assert (
            theme.contrast(
                theme.token("text_on_accent_fill"), theme.token("accent_fill")
            )
            >= 4.5
        )
    finally:
        qapp.setPalette(original)
        theme.refresh()
