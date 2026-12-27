"""Shows for a moment which rows of a table undo or redo changed (Selkeä, Motion)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QWidget

from app import motion, theme

STRENGTH = 0.45  # how much of the accent lies over the row at first
OUTLINE_MS = 1200


class RowFlash(QWidget):
    """Lies over the table and lets every click through. The rows fade back; with
    reduced motion, or when `still`, they have an outline for a while instead."""

    def __init__(self, table: QTableWidget) -> None:
        super().__init__(table)
        self._table = table
        self._left = 0.0
        self._animation = None
        self.rows: list[int] = []
        self.outlined = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.stop)
        table.verticalScrollBar().valueChanged.connect(self.update)
        self.hide()

    def flash(self, rows: list[int], *, still: bool = False) -> None:
        self.stop()
        if not rows:
            return
        self.rows = list(rows)
        if not still:
            self._table.scrollToItem(
                self._table.item(rows[0], 0),
                QAbstractItemView.ScrollHint.EnsureVisible,
            )
        self.setGeometry(self._table.viewport().geometry())
        self.outlined = still or motion.reduced()
        self._left = 1.0
        self.show()
        self.raise_()
        if self.outlined:
            self.timer.start(OUTLINE_MS)
        else:
            self._animation = motion.play(
                self, "flash", "standard", self._fade, self.stop
            )

    def stop(self) -> None:
        self.timer.stop()
        motion.end(self._animation)
        self._animation = None
        self.rows = []
        self.hide()

    def _fade(self, gone: float) -> None:
        self._left = 1.0 - gone
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        color = QColor(theme.token("accent"))
        for row in self.rows:
            top = self._table.rowViewportPosition(row)
            height = self._table.rowHeight(row)
            if top + height < 0 or top > self.height():
                continue
            if self.outlined:
                painter.setPen(QPen(color, 2))
                painter.drawRect(1, top + 1, self.width() - 2, height - 3)
            else:
                color.setAlphaF(STRENGTH * self._left)
                painter.fillRect(0, top, self.width(), height - 1, color)
