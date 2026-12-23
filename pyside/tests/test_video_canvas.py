from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from app.models.captions import CaptionSegment, CaptionStyle, WordSpan
from app.views.video_canvas import VideoCanvasWidget


def test_video_canvas_init(qapp):
    canvas = VideoCanvasWidget()
    assert canvas.sink is not None
    assert canvas.anchor_y_pct == 80.0
    assert canvas.is_dragging is False


def test_video_canvas_set_segment(qapp):
    canvas = VideoCanvasWidget()
    seg = CaptionSegment(start_ms=0, end_ms=1000, text="Hello world")
    canvas.set_segment(seg, anchor_y_pct=60.0, current_pos_ms=500)
    assert canvas.current_segment == seg
    assert canvas.anchor_y_pct == 60.0
    assert canvas.current_pos_ms == 500


def test_video_canvas_drag_anchor(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()

    emitted = []
    canvas.anchor_changed.connect(emitted.append)

    # Simulate mouse press at y = 300 (50%)
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
    assert canvas.is_dragging is True
    assert len(emitted) > 0
    assert 45.0 <= emitted[-1] <= 55.0

    # Release
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
    assert canvas.is_dragging is False


def test_video_canvas_paint_with_caption(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(640, 360)

    # Provide fallback pixmap
    img = QImage(640, 360, QImage.Format.Format_ARGB32)
    img.fill(QColor(100, 100, 100))
    canvas.set_fallback_pixmap(QPixmap.fromImage(img))

    seg = CaptionSegment(
        start_ms=0,
        end_ms=2000,
        text="Sample caption",
        words=[
            WordSpan(start_ms=0, end_ms=1000, text="Sample"),
            WordSpan(start_ms=1000, end_ms=2000, text=" caption"),
        ],
    )
    style = CaptionStyle(template_id="karaoke", highlight_color="#00ff00", karaoke=True)
    canvas.set_style(style)
    canvas.set_segment(seg, anchor_y_pct=75.0, current_pos_ms=500)

    canvas.show()
    # Grab should paint without error
    pix = canvas.grab()
    assert not pix.isNull()
    assert pix.width() > 0


def test_video_canvas_portrait_video_caption_fit(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 700)

    # 9:16 portrait video frame (1080x1920 aspect)
    img = QImage(1080, 1920, QImage.Format.Format_ARGB32)
    img.fill(QColor(40, 40, 40))
    canvas.set_fallback_pixmap(QPixmap.fromImage(img))

    long_text = "This is a very long caption text that definitely exceeds the width of a narrow vertical video"
    words = [
        WordSpan(start_ms=i * 300, end_ms=(i + 1) * 300, text=f" {w}" if i > 0 else w)
        for i, w in enumerate(long_text.split())
    ]
    seg = CaptionSegment(start_ms=0, end_ms=5000, text=long_text, words=words)
    canvas.set_segment(seg, anchor_y_pct=80.0, current_pos_ms=1000)

    canvas.show()
    v_rect = canvas._get_video_rect()
    assert v_rect.width() > 0
    # Aspect ratio should be 9:16
    assert abs((v_rect.width() / v_rect.height()) - (1080 / 1920)) < 0.05

    # Test that grab renders cleanly and wrapped lines fit inside video_rect
    pix = canvas.grab()
    assert not pix.isNull()


def test_video_canvas_draws_the_renderers_layout(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 700)

    img = QImage(1080, 1920, QImage.Format.Format_ARGB32)
    img.fill(QColor(40, 40, 40))
    canvas.set_fallback_pixmap(QPixmap.fromImage(img))

    seg = CaptionSegment(
        start_ms=0,
        end_ms=2000,
        text="vähän niinku huonosta miesvalinnasta",
        words=[WordSpan(0, 2000, "vähän niinku huonosta miesvalinnasta")],
    )
    canvas.set_segment(seg, anchor_y_pct=80.0, current_pos_ms=500)

    # A justified cue: two lines, each with its own size, as captions.rs emits.
    canvas.set_layout_cue(
        {
            "lines": [
                {
                    "words": [
                        {"text": "VÄHÄN", "isHighlighted": False},
                        {"text": "NIINKU", "isHighlighted": False},
                    ],
                    "fontSizePx": 114,
                },
                {
                    "words": [
                        {"text": "HUONOSTA", "isHighlighted": False},
                        {"text": "MIESVALINNASTA", "isHighlighted": True},
                    ],
                    "fontSizePx": 57,
                },
            ],
            "yPct": 80.0,
            "anchor": "bottom",
        },
        (1080, 1920),
    )
    canvas.show()

    assert not canvas.grab().isNull()
    assert canvas.layout_cue is not None
    assert canvas.layout_frame_size == (1080, 1920)


def test_video_canvas_safe_platforms(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(360, 640)
    canvas.show()

    assert hasattr(canvas, "set_active_safe_platforms")
    # On by default: all three platforms' safe zones are respected unless
    # explicitly turned off.
    assert canvas.active_safe_platforms == {"tiktok", "reels", "shorts"}

    canvas.set_active_safe_platforms(set())
    assert canvas.active_safe_platforms == set()

    canvas.set_active_safe_platforms({"tiktok", "reels", "shorts"})
    assert canvas.active_safe_platforms == {"tiktok", "reels", "shorts"}

    # Paint event with safe platforms enabled
    canvas.repaint()


def test_canvas_draws_the_renderers_layer_instead_of_its_own_text(qtbot):
    """A layer from the renderer wins over the canvas's own painting.

    The painted version can only approximate libass; whenever the real pixels
    are available they are the preview, so the editor shows what the burn
    produces rather than a lookalike.
    """
    from PySide6.QtGui import QColor, QPixmap

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(360, 640)
    canvas.set_segment(
        CaptionSegment(start_ms=0, end_ms=1000, text="Ja sitten"), anchor_y_pct=80.0
    )
    canvas.set_layout_cue(
        {
            "lines": [
                {"words": [{"text": "JA", "isHighlighted": False}], "fontSizePx": 40}
            ],
            "yPct": 80.0,
            "anchor": "bottom",
        },
        (1080, 1920),
    )

    layer = QPixmap(1080, 1920)
    layer.fill(QColor(0, 255, 0, 255))
    canvas.set_caption_layer(layer)
    assert canvas.caption_layer is layer

    painted = QPixmap(canvas.size())
    canvas.render(painted)
    image = painted.toImage()
    # The layer covers the whole frame, so any pixel inside the video
    # rectangle is the layer's if it was drawn at all.
    center = image.pixelColor(image.width() // 2, image.height() // 2)
    assert (center.red(), center.green(), center.blue()) == (0, 255, 0)

    # A new cue's layer isn't there yet: no caption at all, not a lookalike.
    canvas.set_caption_layer(None)
    blank = QPixmap(canvas.size())
    canvas.render(blank)
    center = blank.toImage().pixelColor(image.width() // 2, image.height() // 2)
    assert (center.red(), center.green(), center.blue()) == (0, 0, 0)


def test_without_a_layer_the_canvas_draws_no_caption(qtbot):
    """What the preview shows is only ever what the render will have."""
    from PySide6.QtGui import QColor, QPixmap

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(360, 640)
    canvas.set_active_safe_platforms(set())
    canvas.set_segment(
        CaptionSegment(start_ms=0, end_ms=1000, text="Ja sitten tuli iso teksti"),
        anchor_y_pct=50.0,
    )
    painted = QPixmap(canvas.size())
    canvas.render(painted)
    image = painted.toImage()
    colors = {
        image.pixelColor(x, y).name()
        for x in range(0, image.width(), 4)
        for y in range(0, image.height(), 4)
    }
    assert colors <= {QColor(0, 0, 0).name(), QColor(10, 10, 12).name()}


def test_a_dragged_caption_is_its_layer_following_the_pointer(qtbot):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QMouseEvent, QPixmap
    from PySide6.QtCore import QEvent

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(360, 640)
    canvas.set_active_safe_platforms(set())
    canvas.set_segment(CaptionSegment(0, 1000, "Ja"), anchor_y_pct=50.0)
    # A layer with one green band where the caption is, at 50 %.
    layer = QPixmap(1080, 1920)
    layer.fill(QColor(0, 0, 0, 0))
    from PySide6.QtGui import QPainter

    p = QPainter(layer)
    p.fillRect(0, 900, 1080, 120, QColor(0, 255, 0))
    p.end()
    canvas.set_caption_layer(layer)
    rect = canvas._get_canvas_rect()

    def press(kind, y_pct):
        y = rect.top() + rect.height() * y_pct / 100.0
        event = QMouseEvent(
            kind,
            QPointF(rect.center().x(), y),
            QPointF(rect.center().x(), y),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        {
            QEvent.Type.MouseButtonPress: canvas.mousePressEvent,
            QEvent.Type.MouseMove: canvas.mouseMoveEvent,
        }[kind](event)

    def green_at(y_pct):
        painted = QPixmap(canvas.size())
        canvas.render(painted)
        y = int(rect.top() + rect.height() * y_pct / 100.0)
        c = painted.toImage().pixelColor(int(rect.center().x()), y)
        return (c.red(), c.green(), c.blue()) == (0, 255, 0)

    assert green_at(49.5) and not green_at(69.5)
    press(QEvent.Type.MouseButtonPress, 50.0)
    # The window drops the stale layer on every move; the ghost stays.
    canvas.set_caption_layer(None)
    press(QEvent.Type.MouseMove, 70.0)
    assert green_at(69.5) and not green_at(49.5)


def test_layer_height_is_quantized(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(360, 640)
    first = canvas.layer_height()
    canvas.resize(362, 643)
    assert canvas.layer_height() == first
    assert first % 120 == 0


def test_export_canvas_pads_the_video_and_carries_the_captions(qtbot):
    """A 9:16 export of a 16:9 source is a taller frame with the video inside.

    The captions are laid out against that taller frame, so the editor has to
    show it — otherwise it previews a frame the render never produces.
    """
    from PySide6.QtGui import QPixmap

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 800)
    # A 16:9 source, via the thumbnail fallback.
    source = QPixmap(1920, 1080)
    source.fill()
    canvas.set_fallback_pixmap(source)

    # No export canvas: the video fills what the canvas draws.
    assert canvas._get_canvas_rect() == canvas._get_video_rect()

    canvas.set_export_canvas((1920, 3414))
    canvas_rect = canvas._get_canvas_rect()
    video_rect = canvas._get_video_rect()
    assert canvas_rect.height() > video_rect.height()
    assert abs(canvas_rect.width() - video_rect.width()) < 1.0
    # Padding above and below, video centred.
    assert video_rect.top() > canvas_rect.top()
    assert video_rect.bottom() < canvas_rect.bottom()
    assert abs(canvas_rect.height() / canvas_rect.width() - 3414 / 1920) < 0.01


def test_anchor_is_read_against_the_export_canvas(qtbot):
    """yPct is a fraction of the exported frame, padding included."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPixmap

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 800)
    source = QPixmap(1920, 1080)
    source.fill()
    canvas.set_fallback_pixmap(source)
    canvas.set_export_canvas((1080, 1920))

    rect = canvas._get_canvas_rect()
    midpoint = QPoint(int(rect.center().x()), int(rect.top() + rect.height() * 0.5))
    canvas._update_anchor_from_pos(midpoint)
    assert abs(canvas.anchor_y_pct - 50.0) < 1.0


def test_the_logo_is_placed_like_the_renderer_places_it(qtbot):
    from PySide6.QtCore import QRectF

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    logo = QPixmap(400, 160)
    canvas.set_watermark(
        logo, {"corner": "top-right", "sizePct": 12.0, "marginPct": 4.0}
    )
    # A 1080x1920 frame: 12 % and 4 % of the short side (captions.rs
    # watermark_geometry gives 130 and 43 px, rounded).
    rect = canvas.watermark_rect(QRectF(0, 0, 1080, 1920))
    assert abs(rect.width() - 129.6) < 0.01 and abs(rect.height() - 51.84) < 0.01
    assert abs(rect.right() - (1080 - 43.2)) < 0.01 and abs(rect.top() - 43.2) < 0.01
    canvas.set_watermark(logo, {"corner": "bottom-left"})
    rect = canvas.watermark_rect(QRectF(0, 0, 1920, 1080))
    assert abs(rect.left() - 43.2) < 0.01 and abs(rect.bottom() - (1080 - 43.2)) < 0.01
    canvas.set_watermark(None)
    assert canvas.watermark is None


def _max_channel_diff(a: QImage, b: QImage) -> int:
    a = a.convertToFormat(QImage.Format.Format_ARGB32)
    b = b.convertToFormat(QImage.Format.Format_ARGB32)
    assert a.size() == b.size()
    return max(abs(x - y) for x, y in zip(bytes(a.constBits()), bytes(b.constBits())))


def test_the_cached_safe_zones_look_like_the_painted_ones(qtbot):
    """The safe zones come from a pixmap painted once; on screen they must be
    what painting them straight onto the frame gives."""
    from PySide6.QtGui import QPainter

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    # An odd size, so the canvas sits at a fractional offset.
    canvas.resize(403, 611)
    frame = QImage(1080, 1920, QImage.Format.Format_RGB32)
    frame.fill(QColor(60, 80, 100))
    canvas.set_fallback_pixmap(QPixmap.fromImage(frame))
    canvas.set_active_safe_platforms({"tiktok", "reels", "shorts"})
    canvas.set_positioning(True)
    shown = canvas.grab().toImage()

    canvas.set_active_safe_platforms(set())
    reference = canvas.grab().toImage()
    painter = QPainter(reference)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    canvas.active_safe_platforms = {"tiktok", "reels", "shorts"}
    canvas._paint_safe_areas(painter, canvas._get_canvas_rect())
    painter.end()

    # Blending through a transparent pixmap rounds a little differently.
    assert _max_channel_diff(shown, reference) <= 3


def test_the_safe_zones_are_painted_once_per_canvas(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 700)
    rect = canvas._get_canvas_rect()
    first = canvas._safe_area_pixmap(rect)[1]
    assert canvas._safe_area_pixmap(rect)[1] is first
    # Other platforms, or another canvas, paint them again.
    canvas.set_active_safe_platforms({"tiktok"})
    second = canvas._safe_area_pixmap(rect)[1]
    assert second is not first
    canvas.resize(500, 700)
    assert canvas._safe_area_pixmap(canvas._get_canvas_rect())[1] is not second


def test_the_caption_layer_is_scaled_once_not_per_frame(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 700)
    layer = QPixmap(1080, 1920)
    layer.fill(QColor(0, 0, 0, 0))
    rect = canvas._get_canvas_rect()
    scaled = canvas._scaled_layer(layer, rect)
    dpr = canvas.devicePixelRatioF()
    assert (scaled.width(), scaled.height()) == (
        round(rect.width() * dpr),
        round(rect.height() * dpr),
    )
    assert canvas._scaled_layer(layer, rect) is scaled
    other = QPixmap(1080, 1920)
    other.fill(QColor(0, 0, 0, 0))
    assert canvas._scaled_layer(other, rect) is not scaled


def test_a_prescaled_caption_layer_lands_where_the_scaled_draw_did(qtbot):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 700)
    canvas.set_active_safe_platforms(set())
    frame = QImage(1080, 1920, QImage.Format.Format_RGB32)
    frame.fill(QColor(60, 80, 100))
    canvas.set_fallback_pixmap(QPixmap.fromImage(frame))
    layer_img = QImage(1080, 1920, QImage.Format.Format_ARGB32_Premultiplied)
    layer_img.fill(QColor(0, 0, 0, 0))
    painter = QPainter(layer_img)
    painter.fillRect(QRectF(200, 1400, 680, 200), QColor(255, 255, 255))
    painter.end()
    layer = QPixmap.fromImage(layer_img)

    reference = canvas.grab().toImage()
    painter = QPainter(reference)
    painter.drawPixmap(canvas._get_canvas_rect(), layer, QRectF(layer.rect()))
    painter.end()

    canvas.set_caption_layer(layer)
    shown = canvas.grab().toImage()
    a = shown.convertToFormat(QImage.Format.Format_RGB32)
    b = reference.convertToFormat(QImage.Format.Format_RGB32)
    differing = sum(
        1
        for y in range(0, a.height())
        for x in range(0, a.width())
        if a.pixel(x, y) != b.pixel(x, y)
    )
    # The same pixels but for an edge row or column nearest-neighbour rounds
    # the other way.
    assert differing <= a.width() + a.height()


def test_the_renderers_answer_drops_the_ghost_even_as_the_same_pixmap(qtbot):
    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    layer = QPixmap(10, 10)
    canvas.set_caption_layer(layer)
    canvas._drag_ghost = (layer, 50.0)
    canvas.set_caption_layer(layer)
    assert canvas._drag_ghost is None
    assert canvas.caption_layer is layer


def test_crop_fills_the_export_canvas_and_the_video_overflows_it(qtbot):
    """Crop mode covers the canvas with the video, centred, and cuts the rest.

    A 16:9 source cropped to 9:16 is as tall as the canvas and wider than it:
    the edges that the render cuts off are drawn past the canvas, so the
    editor shows what is kept, not a letterboxed frame.
    """
    from PySide6.QtGui import QPixmap

    canvas = VideoCanvasWidget()
    qtbot.addWidget(canvas)
    canvas.resize(400, 800)
    source = QPixmap(1920, 1080)
    source.fill()
    canvas.set_fallback_pixmap(source)
    canvas.set_export_canvas((1080, 1920))

    fit_video = canvas._get_video_rect()
    assert fit_video.width() < canvas._get_canvas_rect().width() + 1

    canvas.set_crop_fill(True)
    canvas_rect = canvas._get_canvas_rect()
    video_rect = canvas._get_video_rect()
    assert abs(video_rect.height() - canvas_rect.height()) < 1.0
    assert video_rect.width() > canvas_rect.width()
    assert abs(video_rect.center().x() - canvas_rect.center().x()) < 1.0

    canvas.set_crop_fill(False)
    assert canvas._get_video_rect() == fit_video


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
        canvas = VideoCanvasWidget()
        qtbot.addWidget(canvas)
        canvas.resize(400, 300)
        canvas.is_dragging = True
        canvas.anchor_y_pct = 50.0
        image = canvas.grab().toImage()
        shown = {
            image.pixel(x, y)
            for x in range(image.width())
            for y in range(image.height())
        }
        assert QColor(theme.token("accent_fill")).rgb() in shown
        assert QColor(theme.token("text_on_accent_fill")).rgb() in shown
    finally:
        qapp.setPalette(original)
        theme.refresh()


def test_nothing_is_fitted_into_nothing():
    from PySide6.QtCore import QRectF

    room = QRectF(0, 0, 100, 50)
    assert VideoCanvasWidget._fit(room, 1.0) == QRectF(25, 0, 50, 50)
    for outer, aspect in ((room, 0), (room, -1), (QRectF(0, 0, 0, 50), 1.0)):
        assert VideoCanvasWidget._fit(outer, aspect).isEmpty()
