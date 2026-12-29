import bisect
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

from app import theme
from app.models.captions import (
    MIN_SEGMENT_MS,
    CaptionSegment,
    clamped_segment_time,
    set_segment_time,
)

# Caption blocks start below the time ruler.
_TRACK_TOP = 24
# A track at least this tall splits into two lanes; neighbouring captions
# alternate lanes so a tall, full-width timeline shows more of each cue.
_LANE_MIN_H = 40
_LANE_GAP = 4
# A press this close to a block's edge takes hold of that edge, not the body.
_CUE_EDGE_PX = 6
# Less movement than this is a click, not a drag.
_CUE_DRAG_THRESHOLD_PX = 3
# Two captions whose edges are this close (about a frame) share a splice.
_ADJACENT_MS = 40
MAX_ZOOM = 40.0
# Seconds between ruler ticks; the first one that leaves room for a label.
_TICK_STEPS = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600)
_MIN_TICK_PX = 70
_RULER_H = 20
# The needle is 2 px wide with a 12 px head; this strip covers it at any x.
_NEEDLE_STRIP_PX = 17
# A paint wider than this (grab() of a zoomed-in widget) is drawn straight,
# not through the cache: the raster engine stops at 32767 px anyway.
_MAX_CACHE_PX = 16384

# Fonts, colours and pens, made once. A QFont made before the QApplication
# exists measures differently, so the fonts wait for the first widget.
_fonts: tuple[QFont, QFont] | None = None


def _alpha(color: str, alpha: int) -> QColor:
    out = QColor(color)
    out.setAlpha(alpha)
    return out


class _Colors:
    """The timeline's colours, read from the theme each time they are painted."""

    bg = property(lambda self: QColor(theme.token("surface_panel")))
    ruler_bg = property(lambda self: QColor(theme.token("surface_app")))
    ruler_line = property(lambda self: QColor(theme.token("border")))
    ruler_text = property(lambda self: QColor(theme.token("text_secondary")))
    cue_bg = property(lambda self: _alpha(theme.token("surface_raised"), 220))
    cue_bg_selected = property(lambda self: _alpha(theme.token("accent_subtle"), 235))
    cue_border = property(lambda self: QPen(QColor(theme.token("border_strong")), 1.0))
    cue_border_selected = property(
        lambda self: QPen(QColor(theme.token("accent_text")), 1.5)
    )
    cue_text = property(lambda self: QColor(theme.token("text")))
    cue_text_selected = property(lambda self: QColor(theme.token("accent_text")))
    trim_handle = property(lambda self: QColor(theme.token("accent")))
    trim_pen = property(lambda self: QPen(QColor(theme.token("accent")), 3))
    needle = property(lambda self: QColor(theme.token("danger")))  # the playhead
    needle_pen = property(lambda self: QPen(QColor(theme.token("danger")), 2))


_C = _Colors()
_TRIM_DIM = QColor(0, 0, 0, 105)
_CUE_TEXT_FLAGS = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def _timeline_fonts() -> tuple[QFont, QFont]:
    """The ruler's and the cue blocks' fonts."""
    global _fonts
    if _fonts is None:
        _fonts = (
            theme.font(11),
            theme.font(12, QFont.Weight.Medium),
        )
    return _fonts


@dataclass
class _CueDrag:
    seg: CaptionSegment
    mode: str  # "start", "end" or "move"
    press_x: float
    start_ms: int
    end_ms: int
    moved: bool = False
    # The caption sharing the edge being dragged, when rolling; it moves too.
    partner: "CaptionSegment | None" = None


class VisualTimelineWidget(QWidget):
    seek_requested = Signal(int)
    segment_selected = Signal(object)
    trim_range_changed = Signal(int, int)
    # A caption block was dragged to a new time; the cue already holds it.
    cue_retimed = Signal(object)
    # Ctrl + wheel: a zoom factor and the x it should keep in place.
    zoom_requested = Signal(float, float)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(84)
        self.setMouseTracking(True)
        theme.signals.changed.connect(self.update)

        self.duration_ms: int = 0
        self.current_position_ms: int = 0
        self.segments: list[CaptionSegment] = []
        self._segments_sorted = True
        self._segments_non_overlapping = True
        self.selected_segment: CaptionSegment | None = None
        self._is_scrubbing: bool = False
        self.trim_start_ms = 0
        self.trim_end_ms = 0
        self._trim_drag_handle: str | None = None
        self._cue_drag: _CueDrag | None = None
        self.edit_mode = "regular"
        self.zoom = 1.0
        self._fit_width = 0
        self._trim_min_gap_ms = 100
        # The background, ruler and cue blocks of the part on screen, drawn
        # once and reused until something in them changes (see _static_key).
        # The trim dimming and the needle are drawn live on top.
        self._static_cache: QPixmap | None = None
        self._cached_key: tuple | None = None
        self._static_rect = QRect()
        # Caption identity -> lane, rebuilt when the list or height changes.
        self._lanes_cache: dict[int, int] = {}
        self._lanes_key: tuple | None = None
        self.setToolTip(
            "Drag the blue trim handles to shorten the beginning or end,\n"
            "or press I / O to set the start / end at the playhead.\n"
            "Drag a caption's edges to retime it, or its body to move it.\n"
            "Ctrl + scroll zooms the timeline"
        )

    def set_edit_mode(self, mode: str) -> None:
        """'regular': an edge changes only its own caption. 'rolling': an edge
        shared with the next or previous caption moves the splice, so one grows
        as the other shrinks."""
        if mode not in ("regular", "rolling"):
            raise ValueError(f"unknown edit mode: {mode}")
        self.edit_mode = mode

    def set_fit_width(self, width: int) -> None:
        """The width that shows the whole video at zoom 1."""
        self._fit_width = max(0, int(width))
        self._apply_width()

    def set_zoom(self, zoom: float) -> None:
        self.zoom = min(MAX_ZOOM, max(1.0, zoom))
        self._apply_width()

    def _apply_width(self) -> None:
        if self._fit_width > 0:
            self.setFixedWidth(max(1, int(self._fit_width * self.zoom)))
        self._invalidate_static()
        self.update()

    def _invalidate_static(self) -> None:
        self._static_cache = None
        self._cached_key = None

    def _tick_step_sec(self) -> int:
        seconds = max(1e-9, self.duration_ms / 1000)
        px_per_sec = self.width() / seconds
        for step in _TICK_STEPS:
            if step * px_per_sec >= _MIN_TICK_PX:
                return step
        return _TICK_STEPS[-1]

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and self.duration_ms:
            factor = 1.25 if event.angleDelta().y() > 0 else 0.8
            self.zoom_requested.emit(factor, event.position().x())
            event.accept()
        else:
            super().wheelEvent(event)

    def set_duration(self, duration_ms: int) -> None:
        old_duration = self.duration_ms
        self.duration_ms = max(0, int(duration_ms))
        if old_duration == 0 or self.trim_end_ms == old_duration:
            self.trim_end_ms = self.duration_ms
        self.trim_start_ms = min(
            self.trim_start_ms, max(0, self.duration_ms - self._trim_min_gap_ms)
        )
        self.trim_end_ms = max(
            self.trim_start_ms + min(self._trim_min_gap_ms, self.duration_ms),
            min(self.trim_end_ms, self.duration_ms),
        )
        self._invalidate_static()
        self.update()

    def set_trim_range(self, start_ms: int, end_ms: int) -> None:
        gap = min(self._trim_min_gap_ms, self.duration_ms)
        start = max(0, min(int(start_ms), max(0, self.duration_ms - gap)))
        end = max(start + gap, min(int(end_ms), self.duration_ms))
        self.trim_start_ms, self.trim_end_ms = start, end
        self.update()

    def set_trim_start_at(self, pos_ms: int) -> None:
        """Start the trim at `pos_ms` (the I key). Past the current end, the end goes back
        to the video's end rather than dragging along."""
        gap = min(self._trim_min_gap_ms, self.duration_ms)
        end = self.trim_end_ms if pos_ms < self.trim_end_ms - gap else self.duration_ms
        self.set_trim_range(pos_ms, end)
        self.trim_range_changed.emit(self.trim_start_ms, self.trim_end_ms)

    def set_trim_end_at(self, pos_ms: int) -> None:
        """End the trim at `pos_ms` (the O key). Before the current start, the start goes
        back to the video's start."""
        gap = min(self._trim_min_gap_ms, self.duration_ms)
        start = self.trim_start_ms if pos_ms > self.trim_start_ms + gap else 0
        self.set_trim_range(start, pos_ms)
        self.trim_range_changed.emit(self.trim_start_ms, self.trim_end_ms)

    def reset_trim_range(self) -> None:
        self.set_trim_range(0, self.duration_ms)

    def set_position(self, position_ms: int) -> None:
        if not self._is_scrubbing:
            self._move_needle_to(max(0, min(self.duration_ms, int(position_ms))))

    def _move_needle_to(self, position_ms: int) -> None:
        """Only the needle moves; repainting every cue block for it is the lag
        during playback, so just its old and new strips are redrawn."""
        old_x = self._ms_to_x(self.current_position_ms)
        self.current_position_ms = position_ms
        new_x = self._ms_to_x(position_ms)
        if int(old_x) == int(new_x):
            return
        for x in (old_x, new_x):
            self.update(int(x) - 8, 0, _NEEDLE_STRIP_PX, self.height())

    def set_segments(self, segments: list[CaptionSegment]) -> None:
        self.segments = list(segments)
        self._refresh_segment_flags()
        self._invalidate_static()
        # New caption objects need new lanes even when times and text match.
        self._lanes_key = None
        self.update()

    def _refresh_segment_flags(self) -> None:
        """Recompute the sorted/non-overlapping flags the bisect paths rely on.

        Called from set_segments and after the timeline's own in-place retime:
        the caption objects are mutable and shared, so a drag can make the
        cached flags stale (Devin finding on #67)."""
        self._segments_sorted = all(
            previous.start_ms <= current.start_ms
            for previous, current in zip(self.segments, self.segments[1:])
        )
        self._segments_non_overlapping = self._segments_sorted and all(
            previous.end_ms <= current.start_ms
            for previous, current in zip(self.segments, self.segments[1:])
        )

    def select_segment(self, segment: CaptionSegment | None) -> None:
        self.selected_segment = segment
        self._invalidate_static()
        self.update()

    def _ms_to_x(self, ms: int) -> float:
        if self.duration_ms <= 0:
            return 0.0
        return (ms / self.duration_ms) * max(0, self.width() - 1)

    def _x_to_ms(self, x: float) -> int:
        if self.width() <= 0 or self.duration_ms <= 0:
            return 0
        pct = max(0.0, min(1.0, x / max(1, self.width() - 1)))
        return int(pct * self.duration_ms)

    def _lane_count(self) -> int:
        """Two lanes when the track is tall enough, one otherwise."""
        track_h = self.height() - _TRACK_TOP - 4
        return 2 if track_h >= 2 * _LANE_MIN_H + _LANE_GAP else 1

    def _lanes(self) -> dict[int, int]:
        """Caption identity -> lane, recomputed only when the list or the
        height changes, so hover and paint stay O(1) per cue.

        Neighbouring captions alternate lanes, but a caption only takes a
        lane whose previous cue has ended: two cues on one lane never
        overlap unless both lanes are busy.
        """
        key = (self._segments_signature(), self._lane_count())
        if key != self._lanes_key:
            lanes: dict[int, int] = {}
            last_end = [-(10**15), -(10**15)]
            previous = 1
            for seg in self.segments:
                lane = 0
                if self._lane_count() == 2:
                    lane = 1 - previous
                    if last_end[lane] > seg.start_ms:
                        # The alternating lane's cue is still running; take
                        # the other lane if free, else accept the overlap.
                        if last_end[previous] <= seg.start_ms:
                            lane = previous
                lanes[id(seg)] = lane
                # A shorter cue overlapping a longer one must not free the
                # lane early, or a later cue lands on top of the long one.
                last_end[lane] = max(last_end[lane], seg.end_ms)
                previous = lane
            self._lanes_cache = lanes
            self._lanes_key = key
        return self._lanes_cache

    def _lane_of(self, seg: CaptionSegment) -> int:
        """The lane of a caption; anything unknown sits on top."""
        return self._lanes().get(id(seg), 0)

    def _lane_span(self, lane: int) -> tuple[float, float]:
        """The (top, height) of one lane of the caption track."""
        track_h = self.height() - _TRACK_TOP - 4
        lanes = self._lane_count()
        lane_h = (track_h - (lanes - 1) * _LANE_GAP) / lanes
        return _TRACK_TOP + lane * (lane_h + _LANE_GAP), lane_h

    def _lane_at(self, y: float) -> int | None:
        """The lane under a y position, or None above the track / in the gap."""
        for lane in range(self._lane_count()):
            top, height = self._lane_span(lane)
            if top <= y <= top + height:
                return lane
        return None

    def _trim_handle_at(self, x: float) -> str | None:
        if self.duration_ms <= 0:
            return None
        distances = {
            "start": abs(x - self._ms_to_x(self.trim_start_ms)),
            "end": abs(x - self._ms_to_x(self.trim_end_ms)),
        }
        handle = min(distances, key=distances.get)
        return handle if distances[handle] <= 10 else None

    def _cue_at(self, x: float, y: float) -> tuple[CaptionSegment, str] | None:
        """The caption block under a point, and which part of it: an edge or the body."""
        if self.duration_ms <= 0 or y < _TRACK_TOP:
            return None
        lane = self._lane_at(y)
        if lane is None:
            return None
        lanes = self._lanes()
        for seg in self.segments:
            if lanes.get(id(seg), 0) != lane:
                continue
            x_start = self._ms_to_x(seg.start_ms)
            x_end = x_start + max(6.0, self._ms_to_x(seg.end_ms) - x_start)
            if abs(x - x_start) <= _CUE_EDGE_PX:
                return seg, "start"
            if abs(x - x_end) <= _CUE_EDGE_PX:
                return seg, "end"
            if x_start <= x <= x_end:
                return seg, "move"
        return None

    def _index_of(self, seg: CaptionSegment) -> int:
        """The index of `seg` in `self.segments`, or -1 if not found.

        Sorted segment lists use bisect for O(log N) lookup. Unsorted sidecars
        keep the original identity scan so lookup remains correct.
        """
        if not self.segments or seg is None:
            return -1
        if not self._segments_sorted:
            return next(
                (i for i, other in enumerate(self.segments) if other is seg), -1
            )
        idx = bisect.bisect_left(self.segments, seg.start_ms, key=lambda s: s.start_ms)
        while idx < len(self.segments) and self.segments[idx].start_ms == seg.start_ms:
            if self.segments[idx] is seg:
                return idx
            idx += 1
        return -1

    def _drag_cue_to(self, x: float) -> None:
        drag = self._cue_drag
        if not drag.moved and abs(x - drag.press_x) < _CUE_DRAG_THRESHOLD_PX:
            return
        drag.moved = True
        idx = self._index_of(drag.seg)
        if idx < 0:
            return
        ms_per_px = self.duration_ms / max(1, self.width() - 1)
        dx = round((x - drag.press_x) * ms_per_px)
        if drag.partner is not None:
            self._roll(drag, dx)
            self.update()
            return
        prev_end = self.segments[idx - 1].end_ms if idx > 0 else 0
        next_start = (
            self.segments[idx + 1].start_ms
            if idx + 1 < len(self.segments)
            else self.duration_ms
        )
        if drag.mode == "move":
            # Moving keeps the length; the neighbours stop it.
            length = drag.end_ms - drag.start_ms
            start = max(prev_end, min(drag.start_ms + dx, next_start - length))
            end = start + length
        elif drag.mode == "start":
            start, end = clamped_segment_time(
                self.segments, idx, drag.start_ms + dx, drag.end_ms
            )
        else:
            start, end = clamped_segment_time(
                self.segments,
                idx,
                drag.start_ms,
                min(drag.end_ms + dx, self.duration_ms),
            )
        set_segment_time(drag.seg, start, end)
        self.update()

    def _roll_partner(self, seg: CaptionSegment, mode: str) -> CaptionSegment | None:
        """The caption on the other side of an edge that is shared with it.

        A shared boundary is a splice in either edit mode: captions cannot
        overlap, so dragging the boundary they touch has no other meaning.
        Without this, a contiguous transcript (what Whisper produces) clamped
        every regular-edit drag to zero movement and nothing could be retimed.
        """
        if mode not in ("start", "end"):
            return None
        idx = self._index_of(seg)
        if mode == "start" and idx > 0:
            prev = self.segments[idx - 1]
            if abs(prev.end_ms - seg.start_ms) <= _ADJACENT_MS:
                return prev
        if mode == "end" and idx + 1 < len(self.segments):
            nxt = self.segments[idx + 1]
            if abs(nxt.start_ms - seg.end_ms) <= _ADJACENT_MS:
                return nxt
        return None

    def _roll(self, drag: _CueDrag, dx: int) -> None:
        """Move the splice: the dragged caption and its partner share the new edge."""
        if drag.mode == "start":
            # The partner comes before the dragged caption and ends at its start.
            lo = drag.partner.start_ms + MIN_SEGMENT_MS
            hi = drag.end_ms - MIN_SEGMENT_MS
            edge = min(hi, max(lo, drag.start_ms + dx))
            set_segment_time(drag.partner, drag.partner.start_ms, edge)
            set_segment_time(drag.seg, edge, drag.end_ms)
        else:
            lo = drag.start_ms + MIN_SEGMENT_MS
            hi = drag.partner.end_ms - MIN_SEGMENT_MS
            edge = min(hi, max(lo, drag.end_ms + dx))
            set_segment_time(drag.seg, drag.start_ms, edge)
            set_segment_time(drag.partner, edge, drag.partner.end_ms)

    def _finish_cue_drag(self) -> None:
        drag = self._cue_drag
        self._cue_drag = None
        if drag and drag.moved:
            # The drag mutated captions in place; the cached flags from
            # set_segments may no longer hold (Devin on #67).
            self._refresh_segment_flags()
            # Back to the cached layer.
            self.update()
            self.cue_retimed.emit(drag.seg)
            if drag.partner is not None:
                self.cue_retimed.emit(drag.partner)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._trim_drag_handle = self._trim_handle_at(event.position().x())
            if self._trim_drag_handle:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                event.accept()
                return
            self._is_scrubbing = True
            target_ms = self._x_to_ms(event.position().x())
            self.current_position_ms = target_ms

            # A click on a caption block selects that block; overlapping
            # captions sit on separate lanes, so the lane-aware hit decides.
            # Scrubbing the ruler or clicking empty track keeps the
            # time-based first match.
            hit = self._cue_at(event.position().x(), event.position().y())
            # Use binary search only when ordering and non-overlap are known;
            # unusual sidecars retain the original first-match behavior.
            clicked_seg = hit[0] if hit else None
            if clicked_seg is None and self._segments_non_overlapping:
                idx = (
                    bisect.bisect_right(
                        self.segments, target_ms, key=lambda s: s.start_ms
                    )
                    - 1
                )
                if idx >= 0:
                    cand = self.segments[idx]
                    if cand.start_ms <= target_ms <= cand.end_ms:
                        clicked_seg = cand
            elif clicked_seg is None:
                clicked_seg = next(
                    (
                        seg
                        for seg in self.segments
                        if seg.start_ms <= target_ms <= seg.end_ms
                    ),
                    None,
                )

            self.selected_segment = clicked_seg
            if clicked_seg:
                self.segment_selected.emit(clicked_seg)

            self.seek_requested.emit(target_ms)
            if hit:
                seg, mode = hit
                self._cue_drag = _CueDrag(
                    seg,
                    mode,
                    event.position().x(),
                    seg.start_ms,
                    seg.end_ms,
                    partner=self._roll_partner(seg, mode),
                )
            self.update()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._trim_drag_handle:
            target_ms = self._x_to_ms(event.position().x())
            gap = min(self._trim_min_gap_ms, self.duration_ms)
            if self._trim_drag_handle == "start":
                self.trim_start_ms = min(target_ms, self.trim_end_ms - gap)
            else:
                self.trim_end_ms = max(target_ms, self.trim_start_ms + gap)
            self.trim_range_changed.emit(self.trim_start_ms, self.trim_end_ms)
            self.update()
            event.accept()
        elif self._cue_drag is not None:
            self._drag_cue_to(event.position().x())
            event.accept()
        elif self._is_scrubbing:
            target_ms = self._x_to_ms(event.position().x())
            self._move_needle_to(target_ms)
            self.seek_requested.emit(target_ms)
            event.accept()
        else:
            x, y = event.position().x(), event.position().y()
            hit = self._cue_at(x, y)
            if self._trim_handle_at(x) or (hit and hit[1] != "move"):
                cursor = Qt.CursorShape.SizeHorCursor
            elif hit:
                cursor = Qt.CursorShape.SizeAllCursor
            else:
                cursor = Qt.CursorShape.ArrowCursor
            self.setCursor(cursor)
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._trim_drag_handle:
            self._trim_drag_handle = None
            self.unsetCursor()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._cue_drag is not None:
            self._finish_cue_drag()
        if event.button() == Qt.MouseButton.LeftButton and self._is_scrubbing:
            self._is_scrubbing = False
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _segments_signature(self) -> tuple:
        """What the cue blocks look like, so that an edit made to a segment in
        place (the panel changes the text; a drag changes the times) is seen
        even when only update() follows."""
        return tuple((seg.start_ms, seg.end_ms, seg.text) for seg in self.segments)

    def _static_key(self, rect: QRect) -> tuple:
        return (
            rect.getRect(),
            self.height(),
            self.devicePixelRatioF(),
            self.duration_ms,
            id(self.selected_segment),
            self._segments_signature(),
        )

    def _cache_rect(self, paint_rect: QRect) -> QRect:
        """The part worth caching: what the scroll area shows, plus whatever
        this paint asks for (all of a hidden widget when it is rendered)."""
        visible = self.visibleRegion().boundingRect()
        rect = paint_rect if visible.isEmpty() else visible.united(paint_rect)
        return rect.intersected(self.rect())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w = self.width()
        h = self.height()
        if w <= 0 or h <= 0:
            return

        rect = self._cache_rect(event.rect())
        dragging = self._cue_drag is not None and self._cue_drag.moved
        if dragging or rect.width() > _MAX_CACHE_PX:
            # The blocks change on every move of a drag, and a huge paint does
            # not fit a pixmap: draw them straight.
            self._invalidate_static()
            self._paint_static(painter, event.rect())
        else:
            key = (self._static_key(rect), theme.scheme(), theme.token("accent"))
            if self._static_cache is None or key != self._cached_key:
                self._static_cache = self._render_static(rect)
                self._cached_key = key
                self._static_rect = rect
            painter.drawPixmap(self._static_rect.topLeft(), self._static_cache)

        # Dim the portions that will be removed, leaving the selected range clear.
        if self.duration_ms > 0:
            start_x = self._ms_to_x(self.trim_start_ms)
            end_x = self._ms_to_x(self.trim_end_ms)
            painter.fillRect(QRectF(0, 0, start_x, h), _TRIM_DIM)
            painter.fillRect(QRectF(end_x, 0, max(0.0, w - end_x), h), _TRIM_DIM)
            painter.setPen(_C.trim_pen)
            painter.drawLine(int(start_x), 0, int(start_x), h)
            painter.drawLine(int(end_x), 0, int(end_x), h)
            painter.setBrush(_C.trim_handle)
            painter.setPen(Qt.PenStyle.NoPen)
            for handle_x in (start_x, end_x):
                painter.drawRoundedRect(QRectF(handle_x - 4, 14, 8, h - 20), 3, 3)

        # Playhead scrubber needle
        if self.duration_ms > 0:
            needle_x = int(self._ms_to_x(self.current_position_ms))

            # Vertical needle line
            painter.setPen(_C.needle_pen)
            painter.drawLine(needle_x, 0, needle_x, h)

            # Triangular scrubber head at the top
            triangle = QPolygonF(
                [
                    QPoint(needle_x - 6, 0),
                    QPoint(needle_x + 6, 0),
                    QPoint(needle_x, 10),
                ]
            )
            painter.setBrush(_C.needle)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(triangle)

    def _render_static(self, rect: QRect) -> QPixmap:
        """The static layer of `rect`, in widget coordinates, as a pixmap."""
        dpr = self.devicePixelRatioF()
        pixmap = QPixmap(round(rect.width() * dpr), round(rect.height() * dpr))
        pixmap.setDevicePixelRatio(dpr)
        # Transparent gives the pixmap an alpha channel like the widget's own
        # backing store, so text is rasterised the same way.
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.translate(-rect.left(), -rect.top())
        self._paint_static(painter, rect)
        painter.end()
        return pixmap

    def _paint_static(self, painter: QPainter, clip: QRect) -> None:
        """Background, ruler and cue blocks; only what reaches into `clip`."""
        ruler_font, cue_font = _timeline_fonts()
        w = self.width()
        h = self.height()
        clip_left = clip.left() - 1
        clip_right = clip.right() + 1

        # Background
        painter.fillRect(0, 0, w, h, _C.bg)

        # Ruler section (top 20px)
        painter.fillRect(0, 0, w, _RULER_H, _C.ruler_bg)
        painter.setPen(_C.ruler_line)
        painter.drawLine(0, _RULER_H, w, _RULER_H)

        # Draw time ruler tick marks
        if self.duration_ms > 0:
            painter.setFont(ruler_font)
            painter.setPen(_C.ruler_text)

            # Intervals: 1s ticks, 5s labels if duration < 60s, else 10s
            step_sec = self._tick_step_sec()
            total_sec = int(self.duration_ms / 1000)
            for sec in range(0, total_sec + 1, step_sec):
                x = self._ms_to_x(sec * 1000)
                if x < clip_left - 44 or x > clip_right:
                    continue
                painter.drawLine(int(x), _RULER_H - 6, int(x), _RULER_H)
                mins = sec // 60
                secs = sec % 60
                label = f"{mins:02d}:{secs:02d}"
                painter.drawText(
                    QRectF(x + 2, 2, 40, 14), Qt.AlignmentFlag.AlignLeft, label
                )

        painter.setFont(cue_font)
        metrics = QFontMetrics(cue_font)
        # Lane assignment is built once per paint, not per cue.
        lanes = self._lanes()
        # Use bisect to quickly skip segments outside the visible clip region
        # when segments are sorted and non-overlapping.
        if self._segments_non_overlapping and self.segments:
            left_ms = self._x_to_ms(max(0.0, clip_left - 6.0))
            idx = max(
                0,
                bisect.bisect_right(self.segments, left_ms, key=lambda s: s.start_ms)
                - 1,
            )
            while idx < len(self.segments):
                seg = self.segments[idx]
                x_start = self._ms_to_x(seg.start_ms)
                if x_start > clip_right:
                    break
                seg_w = max(6.0, self._ms_to_x(seg.end_ms) - x_start)
                if x_start + seg_w >= clip_left:
                    self._paint_cue(painter, seg, metrics, lanes.get(id(seg), 0))
                idx += 1
        else:
            for seg in self.segments:
                x_start = self._ms_to_x(seg.start_ms)
                seg_w = max(6.0, self._ms_to_x(seg.end_ms) - x_start)
                if x_start > clip_right or x_start + seg_w < clip_left:
                    continue
                self._paint_cue(painter, seg, metrics, lanes.get(id(seg), 0))

    def _paint_cue(
        self,
        painter: QPainter,
        seg: CaptionSegment,
        metrics: QFontMetrics,
        lane: int,
    ) -> None:
        """One caption block, in the track below the ruler. The painter's font
        is already the cue font."""
        # Caption track section (from y=24 to y=h-6), split into lanes
        # when the track is tall.
        track_y, track_h = self._lane_span(lane)
        x_start = self._ms_to_x(seg.start_ms)
        x_end = self._ms_to_x(seg.end_ms)
        seg_w = max(6.0, x_end - x_start)

        block_rect = QRectF(x_start, track_y, seg_w, track_h)
        # Square: the edges are edit points, and a rounded block looks like a button.
        is_selected = seg == self.selected_segment
        painter.setBrush(_C.cue_bg_selected if is_selected else _C.cue_bg)
        painter.setPen(_C.cue_border_selected if is_selected else _C.cue_border)
        painter.drawRect(block_rect)

        # Draw text inside block with clipping/elision
        if seg_w > 20:
            text = seg.text.strip()
            elided = metrics.elidedText(
                text, Qt.TextElideMode.ElideRight, int(seg_w - 8)
            )
            painter.setPen(_C.cue_text_selected if is_selected else _C.cue_text)
            text_rect = QRectF(x_start + 4, track_y + (track_h - 16) / 2, seg_w - 8, 16)
            painter.drawText(text_rect, _CUE_TEXT_FLAGS, elided)


class TimelineScroll(QScrollArea):
    """Scrolls the timeline sideways once zoomed in past the window's width."""

    def __init__(self, timeline: VisualTimelineWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self.timeline = timeline
        self.setWidget(timeline)
        self.setWidgetResizable(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFixedHeight(
            timeline.height() + self.horizontalScrollBar().sizeHint().height()
        )
        timeline.zoom_requested.connect(self.zoom_by)

    def set_track_height(self, height: int) -> None:
        """Resize the timeline, and this scroll area around it, to `height` px."""
        self.timeline.setFixedHeight(height)
        self.setFixedHeight(height + self.horizontalScrollBar().sizeHint().height())

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self.timeline.set_fit_width(self.viewport().width())

    def zoom_by(self, factor: float, anchor_x: float | None = None) -> None:
        """Zoom by `factor`, keeping `anchor_x` (timeline pixels) where it is on screen.
        Without an anchor the middle of the view is kept."""
        bar = self.horizontalScrollBar()
        old_width = max(1, self.timeline.width())
        if anchor_x is None:
            anchor_x = bar.value() + self.viewport().width() / 2
        offset = anchor_x - bar.value()
        self.timeline.set_zoom(self.timeline.zoom * factor)
        ratio = self.timeline.width() / old_width
        bar.setValue(int(anchor_x * ratio - offset))

    def show_range(self, start_ms: int, end_ms: int) -> None:
        """Zoom to a part of the video, with half of the view left around it."""
        line = self.timeline
        if not line.duration_ms or end_ms <= start_ms:
            return
        line.set_zoom(line.duration_ms / (2 * (end_ms - start_ms)))
        middle = line.width() * (start_ms + end_ms) / 2 / line.duration_ms
        self.horizontalScrollBar().setValue(int(middle - self.viewport().width() / 2))

    def fit(self) -> None:
        self.timeline.set_zoom(1.0)
        self.horizontalScrollBar().setValue(0)
