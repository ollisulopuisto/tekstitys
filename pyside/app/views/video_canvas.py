import math
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRegion,
)
from PySide6.QtMultimedia import QVideoFrame, QVideoSink
from PySide6.QtWidgets import QWidget

from app import theme
from app.fonts import init_app_fonts
from app.models.captions import PROGRESS_EDGE_COLOR, CaptionSegment, CaptionStyle


def _accent(alpha: int) -> QColor:
    color = QColor(theme.token("accent"))
    color.setAlpha(alpha)
    return color


@dataclass
class SafeAreaRegion:
    label: str
    top: float
    left: float
    width: float
    height: float


@dataclass
class PlatformSafeArea:
    id: str
    name: str
    color: str
    regions: list[SafeAreaRegion]


SAFE_PLATFORMS: dict[str, PlatformSafeArea] = {
    "tiktok": PlatformSafeArea(
        id="tiktok",
        name="TikTok",
        color="#22d3ee",
        regions=[
            SafeAreaRegion("Tabs", top=0.0, left=0.0, width=100.0, height=8.0),
            SafeAreaRegion("Actions", top=42.0, left=84.0, width=16.0, height=46.0),
            SafeAreaRegion("Caption", top=78.0, left=0.0, width=80.0, height=17.0),
            SafeAreaRegion("Nav", top=95.0, left=0.0, width=100.0, height=5.0),
        ],
    ),
    "reels": PlatformSafeArea(
        id="reels",
        name="Instagram Reels",
        color="#e879f9",
        regions=[
            SafeAreaRegion("Header", top=0.0, left=0.0, width=100.0, height=8.0),
            SafeAreaRegion("Actions", top=45.0, left=84.0, width=16.0, height=40.0),
            SafeAreaRegion("Caption", top=80.0, left=0.0, width=82.0, height=12.0),
            SafeAreaRegion("Nav", top=92.0, left=0.0, width=100.0, height=8.0),
        ],
    ),
    "shorts": PlatformSafeArea(
        id="shorts",
        name="YouTube Shorts",
        color="#fb923c",
        regions=[
            SafeAreaRegion("Search", top=0.0, left=0.0, width=100.0, height=7.0),
            SafeAreaRegion("Actions", top=40.0, left=85.0, width=15.0, height=48.0),
            SafeAreaRegion("Title", top=82.0, left=0.0, width=84.0, height=11.0),
            SafeAreaRegion("Nav", top=93.0, left=0.0, width=100.0, height=7.0),
        ],
    ),
}


class VideoCanvasWidget(QWidget):
    """
    Unified, hardware-composited video display and interactive subtitle canvas.
    Renders video frames via QVideoSink and paints subtitles directly onto the
    same surface, eliminating native Cocoa/Metal layer occlusion on macOS.
    """

    anchor_changed = Signal(float)
    # The video's true pixel size, the first time it is known and whenever it
    # changes. Everything about caption layout is measured against it, and it
    # is not known until a frame has actually been decoded.
    video_size_changed = Signal(int, int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)

        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._on_video_frame_changed)

        self._current_frame: QVideoFrame | None = None
        self._paint_opts = QVideoFrame.PaintOptions()
        self._fallback_pixmap: QPixmap | None = None
        self._known_video_size: tuple[int, int] | None = None

        self.current_segment: CaptionSegment | None = None
        self.current_pos_ms: int = 0
        self.anchor_y_pct: float = 80.0
        self.is_dragging: bool = False
        self.style: CaptionStyle = CaptionStyle()
        # The renderer's own pixels for the current cue: libass drawing the
        # same ASS document the burn uses, on a transparent canvas the size of
        # the video frame. This is the only caption the preview shows; until it
        # arrives the frame is simply without one, so what is on screen is
        # always what the render will have.
        self.caption_layer: QPixmap | None = None
        # While a caption is dragged, the layer it had when the drag began,
        # moved with the pointer; the renderer's answer for the new position
        # replaces it. (layer, anchor % when the drag began)
        self._drag_ghost: tuple[QPixmap, float] | None = None
        # The logo the render lays over the video, and how (see watermark_rect).
        self.watermark: QPixmap | None = None
        # How far into the clip the playhead is, 0 to 1, for the progress bar.
        self.progress = 0.0
        # What is left of the clip after the playhead, for the end text.
        self.left_ms = 0
        self.watermark_style: dict = {}
        # Layout handed down by the renderer for the current playback position,
        # and the frame size it was computed for.
        self.layout_cue: dict | None = None
        self.layout_frame_size: tuple[int, int] = (1080, 1920)
        # The canvas the export will be burned onto. A format the source does
        # not already have pads it — and the captions are laid out against the
        # padded canvas, not the video — so the editor has to show that canvas
        # or it is previewing a frame the render never produces.
        self.export_canvas_size: tuple[int, int] | None = None
        # Crop mode: the video covers the canvas and the edges past it are cut,
        # as the renderer's "fill" does. Off, the video is fitted whole.
        self.crop_fill = False
        self.active_safe_platforms: set[str] = set(SAFE_PLATFORMS)
        # The zones help to place a caption, and only cover the picture otherwise.
        self.positioning = False
        # The safe zones only change with the canvas or the platforms, but
        # their dashed, antialiased outlines and labels cost more to paint than
        # the video frame itself. Painted once into a pixmap and reused on
        # every frame until either changes. (key, pixmap, where it goes)
        self._safe_area_cache: tuple[tuple, QPixmap, QPoint, QRegion] | None = None
        # The caption layer scaled to the canvas, so playback blits it instead
        # of rescaling a full frame on every video frame. (key, pixmap)
        self._layer_scaled: tuple[tuple, QPixmap] | None = None

        # Initialize fonts database
        init_app_fonts()

        self._badge_font = theme.font(11, QFont.Weight.DemiBold)
        self._safe_label_font = theme.font(11, QFont.Weight.DemiBold)

    def set_positioning(self, on: bool) -> None:
        """Whether captions are being placed now (the Position tab is open)."""
        self.positioning = on
        self.update()

    def set_active_safe_platforms(self, platforms: set[str]) -> None:
        self.active_safe_platforms = set(platforms)
        self.update()

    def set_style(self, style: CaptionStyle) -> None:
        self.style = style
        self.update()

    def set_progress(self, share: float, left_ms: int) -> None:
        """Where the playhead is in the clip."""
        had_end_text = self.shows_end_text()
        self.progress = max(0.0, min(1.0, share))
        self.left_ms = left_ms
        if self.style.progress_bar or had_end_text != self.shows_end_text():
            self.update()

    def shows_end_text(self) -> bool:
        return (
            self.style.end_params() is not None
            and 0 <= self.left_ms <= self.style.end_text_seconds * 1000
        )

    def _paint_end_text(self, painter: QPainter, canvas_rect: QRectF) -> None:
        """The end text where the render has it (end_text_event in captions.rs)."""
        style = self.style
        # libass sizes a font by its whole height, Qt by its em.
        font = QFont(style.font_name)
        font.setPixelSize(1000)
        metrics = QFontMetricsF(font)
        area = canvas_rect.width() * canvas_rect.height()
        high = style.font_size * math.sqrt(area / (608 * 1080))
        font.setPixelSize(
            max(1, round(high * 1000 / (metrics.ascent() + metrics.descent())))
        )
        metrics = QFontMetricsF(font)
        lines: list[str] = []
        for paragraph in style.end_text.strip().splitlines():
            line = ""
            for word in paragraph.split():
                longer = f"{line} {word}".strip()
                if line and metrics.horizontalAdvance(longer) > (
                    canvas_rect.width() * 0.86
                ):
                    lines.append(line)
                    longer = word
                line = longer
            lines.append(line)
        top = canvas_rect.top() + canvas_rect.height() * style.end_text_y_pct / 100
        top -= high * len(lines) / 2
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)  # strokes overlap in some fonts
        for i, line in enumerate(lines):
            path.addText(
                canvas_rect.center().x() - metrics.horizontalAdvance(line) / 2,
                top + high * i + metrics.ascent(),
                font,
                line,
            )
        painter.save()
        painter.setClipRect(canvas_rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if style.background_box:
            pad = high * 0.22
            painter.fillRect(
                path.boundingRect().adjusted(-pad, -pad, pad, pad),
                QColor(style.outline_color),
            )
        elif style.outline_width > 0:
            edge = 2 * style.outline_width * canvas_rect.height() / 1920
            painter.strokePath(
                path,
                QPen(
                    QColor(style.outline_color),
                    edge,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                ),
            )
        painter.fillPath(path, QColor(style.text_color))
        painter.restore()

    def _paint_progress_bar(self, painter: QPainter, canvas_rect: QRectF) -> None:
        """The bar where the render has it (progress_bar_events in captions.rs)."""
        unit = min(canvas_rect.width(), canvas_rect.height()) / 1080
        left = canvas_rect.left() + canvas_rect.width() * 0.07
        long = canvas_rect.width() * 0.86
        middle = canvas_rect.top() + (
            canvas_rect.height() * self.style.progress_y_pct / 100
        )

        def bar(width: float, thick: float) -> QRectF:
            high = max(1.0, thick * unit)
            top = max(canvas_rect.top(), middle - high / 2)
            return QRectF(left, min(top, canvas_rect.bottom() - high), width, high)

        painter.fillRect(bar(long, 8), QColor(self.style.progress_track_color))
        if self.progress > 0:
            edge = 2 * unit
            played = bar(long * self.progress, 16)
            painter.fillRect(
                played.adjusted(-edge, -edge, edge, edge), QColor(PROGRESS_EDGE_COLOR)
            )
            painter.fillRect(played, QColor(self.style.progress_color))

    def set_crop_fill(self, on: bool) -> None:
        """Draw the video cropped to the export canvas instead of fitted whole."""
        self.crop_fill = bool(on)
        self.update()

    def set_export_canvas(self, size: tuple[int, int] | None) -> None:
        """The frame the render will produce, or None for the video's own."""
        if size and size[0] > 0 and size[1] > 0:
            self.export_canvas_size = (int(size[0]), int(size[1]))
        else:
            self.export_canvas_size = None
        self.update()

    def set_watermark(self, pixmap: QPixmap | None, style: dict | None = None) -> None:
        """The logo the render will put in a corner, or None. `style` holds the
        render's own parameters: corner, sizePct, marginPct, opacity."""
        self.watermark = pixmap if pixmap is not None and not pixmap.isNull() else None
        self.watermark_style = dict(style or {})
        self.update()

    def watermark_rect(self, canvas: QRectF) -> QRectF:
        """Where the logo sits in `canvas`, the same way the renderer places it:
        its width and edge distance are percentages of the frame's short side."""
        style = self.watermark_style
        short = min(canvas.width(), canvas.height())
        width = short * float(style.get("sizePct", 12.0)) / 100.0
        margin = short * float(style.get("marginPct", 4.0)) / 100.0
        pixmap = self.watermark
        aspect = pixmap.height() / pixmap.width() if pixmap and pixmap.width() else 1.0
        height = width * aspect
        corner = str(style.get("corner", "top-right"))
        x = (
            canvas.left() + margin
            if corner.endswith("left")
            else canvas.right() - width - margin
        )
        y = (
            canvas.bottom() - height - margin
            if corner.startswith("bottom")
            else canvas.top() + margin
        )
        return QRectF(x, y, width, height)

    def set_caption_layer(self, pixmap: QPixmap | None) -> None:
        """Hand the canvas libass's own rendering of the current cue."""
        # Playback hands the same layer back on every position tick; only a
        # different one, or a ghost to drop, changes anything on screen.
        drop_ghost = (
            pixmap is not None and not self.is_dragging and self._drag_ghost is not None
        )
        if pixmap is self.caption_layer and not drop_ghost:
            return
        self.caption_layer = pixmap
        if drop_ghost:
            self._drag_ghost = None
        self.update()

    def layer_height(self) -> int:
        """Height to ask the renderer for the caption layer in, in pixels.

        The layer only ever gets scaled into the video rectangle, so rendering
        it much larger than that is wasted work — but rounding to a step keeps
        a slow drag of the window edge from invalidating the cache on every
        pixel.
        """
        rect = self._get_canvas_rect()
        px = rect.height() * self.devicePixelRatioF()
        step = 120
        return max(step, int(math.ceil(px / step) * step))

    def set_fallback_pixmap(self, pixmap: QPixmap | None) -> None:
        self._fallback_pixmap = pixmap
        self._announce_video_size()
        self.update()

    def _announce_video_size(self) -> None:
        size = self.get_video_size()
        if size and size != self._known_video_size:
            self._known_video_size = size
            self.video_size_changed.emit(size[0], size[1])

    def get_video_size(self) -> tuple[int, int] | None:
        """The source video's pixel dimensions, if known yet.

        Prefers the live decoded frame. The extracted thumbnail stands in
        while no frame has arrived, but it is scaled to fit 1080 on its long
        edge, so it carries the video's aspect rather than its true size —
        enough for laying captions out, which is proportional to the frame,
        but not a pixel count to trust. Returns None before either arrives.
        """
        if self._current_frame and self._current_frame.isValid():
            sz = self._current_frame.size()
            if sz.width() > 0 and sz.height() > 0:
                return (sz.width(), sz.height())
        if self._fallback_pixmap and not self._fallback_pixmap.isNull():
            sz = self._fallback_pixmap.size()
            if sz.width() > 0 and sz.height() > 0:
                return (sz.width(), sz.height())
        return None

    def set_segment(
        self,
        segment: CaptionSegment | None,
        anchor_y_pct: float = 80.0,
        current_pos_ms: int = 0,
    ) -> None:
        changed = (
            segment is not self.current_segment
            or float(anchor_y_pct) != self.anchor_y_pct
        )
        if segment is not self.current_segment:
            self._drag_ghost = None
        self.current_segment = segment
        self.anchor_y_pct = float(anchor_y_pct)
        self.current_pos_ms = int(current_pos_ms)
        # Called on every position tick with the same cue; the position itself
        # is not drawn, and the frame that goes with it repaints on its own.
        if changed:
            self.update()

    def _on_video_frame_changed(self, frame: QVideoFrame) -> None:
        self._current_frame = frame
        self._announce_video_size()
        self.update()

    def _source_aspect(self) -> float:
        if self._current_frame and self._current_frame.isValid():
            sz = self._current_frame.size()
            if sz.width() > 0 and sz.height() > 0:
                return sz.width() / sz.height()
        if self._fallback_pixmap and not self._fallback_pixmap.isNull():
            sz = self._fallback_pixmap.size()
            if sz.width() > 0 and sz.height() > 0:
                return sz.width() / sz.height()
        return 16.0 / 9.0

    @staticmethod
    def _fit(outer: QRectF, aspect: float) -> QRectF:
        """Largest rectangle of `aspect` centred inside `outer`."""
        if outer.width() <= 0 or outer.height() <= 0 or aspect <= 0:
            return QRectF(0, 0, 0, 0)
        if (outer.width() / outer.height()) > aspect:
            h = outer.height()
            w = h * aspect
        else:
            w = outer.width()
            h = w / aspect
        return QRectF(
            outer.left() + (outer.width() - w) / 2.0,
            outer.top() + (outer.height() - h) / 2.0,
            w,
            h,
        )

    @staticmethod
    def _cover(outer: QRectF, aspect: float) -> QRectF:
        """Smallest rectangle of `aspect` centred over `outer`, overhanging it."""
        if outer.width() <= 0 or outer.height() <= 0 or aspect <= 0:
            return QRectF(0, 0, 0, 0)
        if (outer.width() / outer.height()) > aspect:
            w = outer.width()
            h = w / aspect
        else:
            h = outer.height()
            w = h * aspect
        return QRectF(
            outer.left() + (outer.width() - w) / 2.0,
            outer.top() + (outer.height() - h) / 2.0,
            w,
            h,
        )

    def _get_canvas_rect(self) -> QRectF:
        """Where the exported frame sits on screen."""
        w = float(self.width())
        h = float(self.height())
        if w <= 0 or h <= 0:
            return QRectF(0, 0, 0, 0)

        aspect = self._source_aspect()
        if self.export_canvas_size:
            cw, ch = self.export_canvas_size
            aspect = cw / ch
        return self._fit(QRectF(0, 0, w, h), aspect)

    def _get_video_rect(self) -> QRectF:
        """Where the video itself sits, fitted into the export canvas.

        Mirrors the renderer's "fit" strategy: the source is scaled to fit
        whole and the rest of the canvas is padding. In crop mode it covers
        the canvas instead, and the overhang is cut off when painting.
        """
        canvas = self._get_canvas_rect()
        if self.export_canvas_size is None:
            return canvas
        if self.crop_fill:
            return self._cover(canvas, self._source_aspect())
        return self._fit(canvas, self._source_aspect())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_dragging = True
            layer = self.caption_layer
            if layer is not None and not layer.isNull():
                self._drag_ghost = (layer, self.anchor_y_pct)
            self._update_anchor_from_pos(event.position().toPoint())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.is_dragging:
            self._update_anchor_from_pos(event.position().toPoint())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.is_dragging:
            self.is_dragging = False
            self._update_anchor_from_pos(event.position().toPoint())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _update_anchor_from_pos(self, pos: QPoint) -> None:
        # The renderer's yPct is a fraction of the exported frame, so the
        # pointer has to be read against that frame too, padding included.
        canvas_rect = self._get_canvas_rect()
        if canvas_rect.height() <= 0:
            return
        rel_y = pos.y() - canvas_rect.top()
        pct = (rel_y / canvas_rect.height()) * 100.0
        pct = max(5.0, min(95.0, pct))
        self.anchor_y_pct = round(pct, 1)
        self.anchor_changed.emit(self.anchor_y_pct)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # 1. Background fill for entire widget
        painter.fillRect(self.rect(), QColor(10, 10, 12))

        # Everything about captions — safe zones, the anchor, the layer — is
        # measured against the exported frame. The video is just what happens
        # to be inside it.
        canvas_rect = self._get_canvas_rect()
        video_rect = self._get_video_rect()
        if canvas_rect.width() <= 0 or canvas_rect.height() <= 0:
            return

        # 2. The export canvas: the video, and the padding around it
        painter.fillRect(canvas_rect, QColor(0, 0, 0))
        # A cropped video overhangs the canvas: clip it to the frame that is kept.
        painter.save()
        if self.crop_fill and self.export_canvas_size is not None:
            painter.setClipRect(canvas_rect)
        if self._current_frame and self._current_frame.isValid():
            self._current_frame.paint(painter, video_rect, self._paint_opts)
        elif self._fallback_pixmap and not self._fallback_pixmap.isNull():
            painter.drawPixmap(video_rect.toRect(), self._fallback_pixmap)
        painter.restore()

        # 3. Render Platform UI Safe Areas (TikTok, Reels, Shorts)
        if self.active_safe_platforms and (self.positioning or self.is_dragging):
            origin, safe_areas, zones = self._safe_area_pixmap(canvas_rect)
            painter.save()
            painter.setClipRegion(zones)
            painter.drawPixmap(origin, safe_areas)
            painter.restore()

        # 4. Dragging guidelines
        anchor_y = canvas_rect.top() + (
            canvas_rect.height() * (self.anchor_y_pct / 100.0)
        )
        if self.is_dragging:
            pen = QPen(_accent(230), 1.5, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(
                int(canvas_rect.left()),
                int(anchor_y),
                int(canvas_rect.right()),
                int(anchor_y),
            )

            badge_text = f"{self.anchor_y_pct:.1f}%"
            painter.setFont(self._badge_font)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.token("accent_fill")))
            badge_rect = QRectF(
                canvas_rect.left() + 16,
                max(canvas_rect.top() + 8, anchor_y - 22),
                52,
                20,
            )
            painter.drawRoundedRect(badge_rect, 4, 4)

            painter.setPen(QColor(theme.token("text_on_accent_fill")))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # 5. The caption: the renderer's own pixels, or none yet. A dragged
        # caption is its last layer moved with the pointer until the renderer
        # answers for the new position.
        layer = self.caption_layer
        if layer is not None and not layer.isNull() and not self.is_dragging:
            painter.drawPixmap(
                canvas_rect.topLeft(), self._scaled_layer(layer, canvas_rect)
            )
        elif self._drag_ghost is not None:
            ghost, start_pct = self._drag_ghost
            dy = canvas_rect.height() * (self.anchor_y_pct - start_pct) / 100.0
            painter.save()
            painter.setClipRect(canvas_rect)
            painter.drawPixmap(
                canvas_rect.translated(0, dy).topLeft(),
                self._scaled_layer(ghost, canvas_rect),
            )
            painter.restore()

        if self.style.progress_bar:
            self._paint_progress_bar(painter, canvas_rect)
        if self.shows_end_text():
            self._paint_end_text(painter, canvas_rect)

        # 6. The logo, over the captions as in the render.
        if self.watermark is not None:
            painter.save()
            painter.setOpacity(float(self.watermark_style.get("opacity", 0.85)))
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(
                self.watermark_rect(canvas_rect),
                self.watermark,
                QRectF(self.watermark.rect()),
            )
            painter.restore()

    def _scaled_layer(self, layer: QPixmap, canvas_rect: QRectF) -> QPixmap:
        """`layer` at the canvas's size in device pixels, scaled once.

        The same nearest-pixel scaling drawPixmap did into the rectangle, done
        when the layer or the canvas changes instead of on every video frame.
        """
        dpr = self.devicePixelRatioF()
        w = max(1, round(canvas_rect.width() * dpr))
        h = max(1, round(canvas_rect.height() * dpr))
        key = (layer.cacheKey(), w, h, dpr)
        if self._layer_scaled is not None and self._layer_scaled[0] == key:
            return self._layer_scaled[1]
        if layer.width() == w and layer.height() == h:
            scaled = QPixmap(layer)
        else:
            scaled = layer.scaled(
                w,
                h,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        scaled.setDevicePixelRatio(dpr)
        self._layer_scaled = (key, scaled)
        return scaled

    def _safe_area_pixmap(self, canvas_rect: QRectF) -> tuple[QPoint, QPixmap, QRegion]:
        """The safe zones for `canvas_rect`, painted once and then reused:
        where the pixmap goes, the pixmap, and the part of it worth drawing."""
        dpr = self.devicePixelRatioF()
        platforms = tuple(self.active_safe_platforms)
        key = (
            canvas_rect.left(),
            canvas_rect.top(),
            canvas_rect.width(),
            canvas_rect.height(),
            dpr,
            platforms,
        )
        cached = self._safe_area_cache
        if cached is not None and cached[0] == key:
            return cached[2], cached[1], cached[3]

        # A little past the canvas on every side: the outlines are centred on
        # its edges, so half their width falls outside it.
        margin = 2
        left = math.floor(canvas_rect.left()) - margin
        top = math.floor(canvas_rect.top()) - margin
        width = math.ceil(canvas_rect.right()) + margin - left
        height = math.ceil(canvas_rect.bottom()) + margin - top
        pixmap = QPixmap(max(1, round(width * dpr)), max(1, round(height * dpr)))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.translate(-left, -top)
        self._paint_safe_areas(painter, canvas_rect)
        painter.end()

        # Most of the pixmap is transparent; blending only the zones (and
        # their outlines) skips the rest of the frame on every paint.
        zones = QRegion()
        for plat_id in platforms:
            platform = SAFE_PLATFORMS.get(plat_id)
            if not platform:
                continue
            for region in platform.regions:
                zone = QRectF(
                    canvas_rect.left() + canvas_rect.width() * (region.left / 100.0),
                    canvas_rect.top() + canvas_rect.height() * (region.top / 100.0),
                    canvas_rect.width() * (region.width / 100.0),
                    # The label badge is a fixed height, taller than a thin zone.
                    max(15.0, canvas_rect.height() * (region.height / 100.0)),
                )
                zones += zone.toAlignedRect().adjusted(-margin, -margin, margin, margin)

        origin = QPoint(left, top)
        self._safe_area_cache = (key, pixmap, origin, zones)
        return origin, pixmap, zones

    def _paint_safe_areas(self, painter: QPainter, canvas_rect: QRectF) -> None:
        """Paint the platforms' own interface over the frame that gets exported."""
        painter.save()
        for plat_id in self.active_safe_platforms:
            platform = SAFE_PLATFORMS.get(plat_id)
            if not platform:
                continue

            base_color = QColor(platform.color)
            fill_color = QColor(
                base_color.red(), base_color.green(), base_color.blue(), 35
            )
            pen_color = QColor(
                base_color.red(), base_color.green(), base_color.blue(), 220
            )

            pen = QPen(pen_color, 1.5, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(QBrush(fill_color))

            painter.setFont(self._safe_label_font)

            for region in platform.regions:
                rx = canvas_rect.left() + canvas_rect.width() * (region.left / 100.0)
                ry = canvas_rect.top() + canvas_rect.height() * (region.top / 100.0)
                rw = canvas_rect.width() * (region.width / 100.0)
                rh = canvas_rect.height() * (region.height / 100.0)
                r_rect = QRectF(rx, ry, rw, rh)

                painter.drawRect(r_rect)

                badge_w = min(rw, 56.0)
                badge_h = 15.0
                badge_rect = QRectF(rx, ry, badge_w, badge_h)
                painter.fillRect(badge_rect, base_color)
                painter.setPen(QColor(0, 0, 0))
                painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, region.label)
                painter.setPen(pen)

        painter.restore()

    def set_layout_cue(
        self,
        cue: dict | None,
        frame_size: tuple[int, int] | None = None,
    ) -> None:
        """The renderer's layout (`previewLayout`) for the current position.

        Not drawn: the caption on screen is only ever the renderer's layer, so
        this does not repaint either — it is called on every position tick.
        """
        self.layout_cue = cue
        if frame_size and frame_size[0] > 0 and frame_size[1] > 0:
            self.layout_frame_size = frame_size
