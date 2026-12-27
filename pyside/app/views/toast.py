"""The app's messages: one line over the foot of the window that says what
happened (Selkeä, Messages). It never stops the person or takes the focus."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QAccessible, QAccessibleEvent, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QWidget,
)

from app import labels, motion, theme
from app.views.tile_buttons import SECONDARY_QSS, set_icon

WIDTH = 480
MARGIN = 16
# An error from a tool can run to pages; the start says what failed, and Copy
# details has the rest.
MAX_TEXT = 280

_FRAME = """
QFrame#toast { background-color: $surface_raised; border: 1px solid $border; border-radius: $radius_md; }
QLabel { color: $text; font-size: 12px; background: transparent; border: none; }
"""
_ERROR = "QFrame#mark { background-color: $danger; border: none; border-radius: $radius_xs; }"
_CLOSE = """
QToolButton { background: transparent; border: none; border-radius: $radius_sm; }
QToolButton:hover { background-color: $surface_hover; }
"""


class _FadingShadow(QGraphicsDropShadowEffect):
    """A widget can have one effect, and the toast needs its shadow as it fades."""

    opacity = 1.0

    def draw(self, painter: QPainter) -> None:
        painter.setOpacity(self.opacity)
        super().draw(painter)


class Toast(QFrame):
    """One message at a time. Errors wait in line until each is closed; any other
    message shows over them at once, and the error comes back after it."""

    def __init__(
        self,
        host: QWidget,
        above: QWidget | None = None,
        still: Callable[[], bool] = lambda: False,
    ) -> None:
        """`above`: a widget at the host's foot (the status bar) to stay clear of.
        `still`: whether nothing may move now (the video plays)."""
        super().__init__(host)
        self._still = still
        self._motion = None
        self._leaving = False
        self._shadow = _FadingShadow(self)
        self.setGraphicsEffect(self._shadow)
        self._above = above
        self._error = False
        self._unread: list[tuple[str, tuple | None]] = []  # errors, oldest first
        self._action: Callable[[], object] | None = None
        self.setObjectName("toast")
        theme.style(self, _FRAME)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 8, 10)
        row.setSpacing(8)
        self.mark = QFrame()
        self.mark.setObjectName("mark")
        self.mark.setFixedWidth(4)
        theme.style(self.mark, _ERROR)
        row.addWidget(self.mark)
        self.label = QLabel()
        # Messages carry file names and other programs' words: never markup.
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.action_button = QPushButton()
        self.action_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        theme.style(self.action_button, SECONDARY_QSS)
        self.action_button.clicked.connect(self._run_action)
        row.addWidget(self.action_button)
        self.close_button = QToolButton()
        self.close_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.close_button.setFixedSize(QSize(24, 24))
        self.close_button.setToolTip("Close")
        self.close_button.setAccessibleName("Close message")
        set_icon(self.close_button, "close")
        theme.style(self.close_button, _CLOSE)
        self.close_button.clicked.connect(self._close)
        row.addWidget(self.close_button)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._close)
        host.installEventFilter(self)
        self.hide()

    def text(self) -> str:
        return self.label.text()

    def opacity(self) -> float:
        return self._shadow.opacity

    def _set_opacity(self, opacity: float) -> None:
        self._shadow.opacity = opacity
        self._shadow.update()

    def is_error(self) -> bool:
        return self._error

    def say(
        self,
        text: str,
        action: tuple[str, Callable[[], object]] | None = None,
        duration_ms: int = 8000,
    ) -> None:
        """Say what happened, or what to do first. Goes away by itself."""
        self._show(text, action, error=False)
        self.timer.start(duration_ms)

    def say_error(
        self, text: str, action: tuple[str, Callable[[], object]] | None = None
    ) -> None:
        """Say what failed. Stays until the person closes it; one that comes while
        another is unread waits its turn."""
        if any(text == waiting for waiting, _ in self._unread):
            return
        self._unread.append((text, action))
        if len(self._unread) == 1:
            self._show(text, action, error=True)

    def _close(self) -> None:
        """Done with the message on show; the oldest unread error is next."""
        self.timer.stop()
        if self._leaving:
            return
        if self._error and self._unread:
            self._unread.pop(0)
        self._error = False
        if self._unread:
            self._show(*self._unread[0], error=True)
        else:
            self._leave()

    def _leave(self) -> None:
        """Ease out. What is on its way out can no longer be clicked."""
        self._leaving = True
        self._action = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        motion.end(self._motion)
        self._motion = motion.play(
            self,
            "base",
            "exit",
            lambda gone: self._set_opacity(1 - gone),
            self.hide,
            still=self._still(),
        )

    def _arrive(self) -> None:
        """Ease in; a message in place of another is there at once."""
        there = self.isVisible()
        motion.end(self._motion)
        self._motion = None
        self._leaving = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._set_opacity(1 if there else 0)
        self.show()
        if not there:
            self._motion = motion.play(
                self, "base", "standard", self._set_opacity, still=self._still()
            )

    def _show(self, text: str, action, *, error: bool) -> None:
        self.timer.stop()
        text = text.strip()
        if len(text) > MAX_TEXT:
            whole = text
            text = text[:MAX_TEXT].rstrip() + "…"
            action = action or (
                "Copy details",
                lambda: QGuiApplication.clipboard().setText(whole),
            )
        self._error = error
        self.mark.setVisible(error)
        self.label.setText(text)
        self._action = action[1] if action else None
        self.action_button.setVisible(action is not None)
        if action:
            self.action_button.setText(labels.label(action[0]))
        self.setAccessibleName(text)
        theme.raise_up(self)
        self._arrive()
        self.raise_()
        self._place()
        QAccessible.updateAccessibility(QAccessibleEvent(self, QAccessible.Event.Alert))

    def _run_action(self) -> None:
        action = self._action
        self._close()
        if action is not None:
            action()

    def _place(self) -> None:
        host = self.parentWidget()
        width = min(WIDTH, host.width() - 2 * MARGIN)
        self.layout().activate()
        height = self.layout().totalHeightForWidth(width)
        foot = host.height()
        if self._above is not None and self._above.isVisible():
            foot = self._above.geometry().top()
        self.setGeometry(
            (host.width() - width) // 2, foot - height - MARGIN, width, height
        )

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False
