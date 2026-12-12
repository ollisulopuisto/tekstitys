"""Cmd/Ctrl+K command palette: jump to a caption or run a menu action.

Enter runs the selected row (row 1 until Up/Down moves the selection),
Option/Alt+2..9 run rows 2..9. The rows are CUES (captions
matched by text or timestamp) then ACTIONS (the menu actions, with their
shortcuts). The palette runs the menu's own QAction, so an action's enabled
state and behavior stay the same as in the menu.
"""

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
)

from app import theme
from app.models.captions import CaptionSegment
from app.shortcuts import COMMANDS
from app.views.caption_panel import format_timestamp

# Rows with an Option+N chord (Enter takes row 1 until the selection moves).
MAX_ROWS = 9
# Rows listed at all; the ones past MAX_ROWS are reached with Up/Down.
MAX_RESULTS = 50
# Cues shown before anything is typed, so the actions stay in view.
IDLE_CUES = 3
# US-layout characters macOS types for Option+2..9, in case Qt reports the
# typed character rather than the key.
_MAC_OPTION_CHARS = {"™": 2, "£": 3, "¢": 4, "∞": 5, "§": 6, "¶": 7, "•": 8, "ª": 9}

# Item data: the row's index, then the parts the list paints separately.
ROW_ROLE = Qt.ItemDataRole.UserRole
LABEL_ROLE = Qt.ItemDataRole.UserRole + 1
HINT_ROLE = Qt.ItemDataRole.UserRole + 2
BADGE_ROLE = Qt.ItemDataRole.UserRole + 3
SECTION_ROLE = Qt.ItemDataRole.UserRole + 4
ID_ROLE = Qt.ItemDataRole.UserRole + 5
SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 6

# Menu commands (by id, see app/shortcuts.py) that are not worth searching.
EXCLUDED = {
    "cut",
    "copy",
    "paste",
    "select_all",
    "quit",
    "close_window",
    "minimize",
    "zoom_window",
    "command_palette",
}
# Sketch order first; any other menu command follows in menu order.
PRIORITY = [
    "transcribe",
    "render_video",
    "add_caption",
    "auto_dodge",
    "fit_timeline",
    "save_project",
    "fix_orphans",
]


@dataclass
class Row:
    section: str  # "cues" or "actions"
    label: str
    hint: str  # timestamp for a cue, shortcut for an action
    run: Callable[[], None]
    id: str = ""  # the menu command's id; empty for a cue
    subtitle: str = ""  # the command's one-sentence hint


def action_rows(actions) -> list[Row]:
    """Menu QActions as rows, sketch order first. Duplicate ids count once."""
    seen: dict[str, object] = {}
    for action in actions:
        command_id = action.objectName()
        if command_id and command_id not in EXCLUDED and command_id not in seen:
            seen[command_id] = action
    ids = [i for i in PRIORITY if i in seen] + [i for i in seen if i not in PRIORITY]
    return [
        Row(
            "actions",
            COMMANDS[i].text,  # sentence case; the menu's text follows the platform
            seen[i].shortcut().toString(QKeySequence.SequenceFormat.NativeText),
            lambda a=seen[i]: a.trigger(),
            i,
            COMMANDS[i].hint,
        )
        for i in ids
    ]


def matches(query: str, text: str) -> bool:
    """Every word of the query appears in the text, any case."""
    haystack = text.casefold()
    return all(word in haystack for word in query.casefold().split())


def build_rows(
    query: str,
    segments: list[CaptionSegment],
    actions: list[Row],
    jump: Callable[[CaptionSegment], None],
    near_ms: int = 0,
) -> list[Row]:
    """Rows for the query. With no query the cues start at the one under (or
    last before) `near_ms`, so the palette opens where the playhead is."""
    query = query.strip()
    if not query:
        started = [i for i, seg in enumerate(segments) if seg.start_ms <= near_ms]
        segments = segments[started[-1] :] if started else segments
    cues = []
    for seg in segments:
        stamp = format_timestamp(seg.start_ms)
        if not query or matches(query, f"{seg.text} {stamp}"):
            cues.append(
                Row("cues", seg.text.strip() or "(empty)", stamp, lambda s=seg: jump(s))
            )
    cues = cues[: IDLE_CUES if not query else MAX_RESULTS]
    acts = [
        r for r in actions if not query or matches(query, f"{r.label} {r.subtitle}")
    ]
    return (cues + acts)[:MAX_RESULTS]


def option_digit(key: int, text: str) -> int | None:
    """2..9 for Option+digit, by key or by the character macOS types."""
    if Qt.Key.Key_2 <= key <= Qt.Key.Key_9:
        return key - Qt.Key.Key_0
    return _MAC_OPTION_CHARS.get(text)


ROW_HEIGHT = 34
SUBTITLE_ROW_HEIGHT = 44
HEADING_HEIGHT = 30
PANEL_WIDTH = 580
SHADOW_MARGIN = 28
BADGE_WIDTH = 34  # fixed, so every row's shortcut hint lines up
ROW_RADIUS = theme.RADIUS["md"]
KEYCAP_RADIUS = theme.RADIUS["xs"]

_TEXT = QColor("#f4f4f5")
_SECONDARY = QColor("#a1a1aa")


class _RowDelegate(QStyledItemDelegate):
    """Paints a row like a macOS menu or Spotlight result: a rounded accent
    highlight, the label left, the shortcut hint in a quieter colour, and the
    chord in a small outlined keycap at the right."""

    def sizeHint(self, option, index) -> QSize:
        if index.data(SECTION_ROLE):
            height = HEADING_HEIGHT
        elif index.data(SUBTITLE_ROLE):
            height = SUBTITLE_ROW_HEIGHT
        else:
            height = ROW_HEIGHT
        return QSize(option.rect.width(), height)

    def paint(self, painter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect
        section = index.data(SECTION_ROLE)
        if section:
            font = QFont(option.font)
            font.setBold(True)
            font.setPointSizeF(font.pointSizeF() * 0.85)
            painter.setFont(font)
            painter.setPen(_SECONDARY)
            painter.drawText(
                rect.adjusted(18, 8, -18, 0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                section,
            )
            painter.restore()
            return

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        inner = rect.adjusted(8, 1, -8, -1)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.token("accent_subtle")))
            painter.drawRoundedRect(QRectF(inner), ROW_RADIUS, ROW_RADIUS)
        quiet = QColor(theme.token("text_secondary") if selected else _SECONDARY)

        right = inner.right() - 10
        cap = QRectF(right - BADGE_WIDTH + 1, 0, BADGE_WIDTH, 19)
        cap.moveCenter(QRectF(inner).center())
        cap.moveRight(right)
        badge = index.data(BADGE_ROLE)
        if badge:
            outline = QColor(quiet)
            outline.setAlphaF(0.6)
            painter.setPen(outline)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                cap.adjusted(0.5, 0.5, -0.5, -0.5), KEYCAP_RADIUS, KEYCAP_RADIUS
            )
            font = QFont(option.font)
            font.setPointSizeF(font.pointSizeF() * 0.85)
            painter.setFont(font)
            painter.setPen(quiet)
            painter.drawText(cap, int(Qt.AlignmentFlag.AlignCenter), badge)
        right = int(cap.left()) - 12

        painter.setFont(option.font)
        hint = index.data(HINT_ROLE) or ""
        if hint:
            hint_width = painter.fontMetrics().horizontalAdvance(hint)
            hint_rect = inner.adjusted(0, 0, 0, 0)
            hint_rect.setRight(right)
            hint_rect.setLeft(right - hint_width)
            painter.setPen(quiet)
            painter.drawText(
                hint_rect,
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                hint,
            )
            right -= hint_width + 14
        label_rect = inner.adjusted(12, 0, 0, 0)
        label_rect.setRight(right)
        subtitle = index.data(SUBTITLE_ROLE) or ""
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if subtitle:
            half = label_rect.height() // 2
            small = QFont(option.font)
            small.setPointSizeF(small.pointSizeF() * 0.85)
            top = label_rect.adjusted(0, 3, 0, -half + 3)
            bottom = label_rect.adjusted(0, half - 3, 0, -3)
            painter.setFont(small)
            painter.setPen(quiet)
            painter.drawText(
                bottom,
                int(align),
                painter.fontMetrics().elidedText(
                    subtitle, Qt.TextElideMode.ElideRight, bottom.width()
                ),
            )
            painter.setFont(option.font)
            label_rect = top
        text = painter.fontMetrics().elidedText(
            index.data(LABEL_ROLE) or "",
            Qt.TextElideMode.ElideRight,
            label_rect.width(),
        )
        painter.setPen(QColor(theme.token("accent_text")) if selected else _TEXT)
        painter.drawText(label_rect, int(align), text)
        painter.restore()


_STYLE = """
QFrame#panel {
    background-color: #1f1f23;
    border: 1px solid $border;
    border-radius: $radius_lg;
}
QLineEdit {
    background: transparent;
    border: none;
    color: #f4f4f5;
    font-size: 18px;
    padding: 16px 18px;
    selection-background-color: palette(highlight);
}
QFrame#rule { background-color: rgba(255, 255, 255, 0.08); border: none; }
QListWidget { background: transparent; border: none; outline: 0; }
QListWidget::item { border: none; }
QLabel#empty { color: #a1a1aa; padding: 22px 18px; font-size: 14px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 6px 2px; }
QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.22); border-radius: $radius_xs; min-height: 28px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
"""


class CommandPalette(QDialog):
    """A floating panel near the top of the window, closed by Esc or a click
    outside it (Qt's popup behaviour)."""

    def __init__(self, parent, get_segments, get_actions, jump, get_position=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setWindowTitle("Command Palette")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._get_segments = get_segments
        self._get_actions = get_actions
        self._jump = jump
        self._get_position = get_position or (lambda: 0)
        self.rows: list[Row] = []
        self.selected = 0  # 0-based row that Enter runs
        self._item_of_row: list[int] = []  # list index of each row's item

        self.panel = QFrame(self)
        self.panel.setObjectName("panel")
        self.panel.setFixedWidth(PANEL_WIDTH)
        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 115))
        self.panel.setGraphicsEffect(shadow)

        self.input = QLineEdit(self.panel)
        self.input.setPlaceholderText("Jump to a caption or run an action")
        self.input.setAccessibleName("Search captions and actions")
        self.rule = QFrame(self.panel)
        self.rule.setObjectName("rule")
        self.rule.setFixedHeight(1)
        self.list = QListWidget(self.panel)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setItemDelegate(_RowDelegate(self.list))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerItem)
        self.list.setAccessibleName("Results")
        self.empty = QLabel("No results", self.panel)
        self.empty.setObjectName("empty")

        inner = QVBoxLayout(self.panel)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(0)
        for widget in (self.input, self.rule, self.list, self.empty):
            inner.addWidget(widget)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*(SHADOW_MARGIN,) * 4)
        outer.addWidget(self.panel)
        theme.style(self, _STYLE)
        theme.signals.changed.connect(self.list.viewport().update)

        self.input.textChanged.connect(self.refresh)
        # The focused search field sees every key first and would type the
        # character an Option chord produces; take the chords before it.
        self.input.installEventFilter(self)
        self.list.itemClicked.connect(self._clicked)
        self.refresh()

    def open_palette(self) -> None:
        self.input.clear()
        self.refresh()
        parent = self.parentWidget()
        if parent is not None:
            origin = parent.mapToGlobal(QPoint(0, 0))
            self.move(
                origin.x() + (parent.width() - self.width()) // 2,
                origin.y() + int(parent.height() * 0.12) - SHADOW_MARGIN,
            )
        self.show()
        self.input.setFocus()

    def refresh(self, *_args) -> None:
        self.rows = build_rows(
            self.input.text(),
            self._get_segments(),
            self._get_actions(),
            self._jump,
            self._get_position(),
        )
        self.selected = 0
        self._render()

    def _render(self) -> None:
        self.list.clear()
        self._item_of_row = []
        last = None
        height = 0  # of the first MAX_ROWS rows and their headings
        for i, row in enumerate(self.rows):
            if row.section != last:
                title = "Cues" if row.section == "cues" else "Actions"
                head = QListWidgetItem(title)
                head.setData(SECTION_ROLE, title)
                head.setFlags(Qt.ItemFlag.ItemIsEnabled)
                head.setSizeHint(QSize(0, HEADING_HEIGHT))
                self.list.addItem(head)
                if i < MAX_ROWS:
                    height += HEADING_HEIGHT
                last = row.section
            item = QListWidgetItem(row.label)
            item.setData(ROW_ROLE, i)
            item.setData(LABEL_ROLE, row.label)
            item.setData(HINT_ROLE, row.hint)
            item.setData(BADGE_ROLE, self._badge(i))
            item.setData(ID_ROLE, row.id)
            item.setData(SUBTITLE_ROLE, row.subtitle)
            row_height = SUBTITLE_ROW_HEIGHT if row.subtitle else ROW_HEIGHT
            item.setSizeHint(QSize(0, row_height))
            self.list.addItem(item)
            if i < MAX_ROWS:
                height += row_height
            self._item_of_row.append(self.list.count() - 1)
        has_rows = bool(self.rows)
        self.list.setVisible(has_rows)
        self.rule.setVisible(has_rows or bool(self.input.text()))
        self.empty.setVisible(not has_rows and bool(self.input.text()))
        # Whole rows only: the cut falls between rows, never through one.
        self.list.setFixedHeight(height)
        if has_rows:
            self.list.setCurrentRow(self._item_of_row[self.selected])
        self.adjustSize()

    def _badge(self, i: int) -> str:
        """Enter on the selected row; Option+N on rows 2 to 9; none past that."""
        if i == self.selected:
            return "\u21b5"
        return f"\u2325{i + 1}" if 1 <= i < MAX_ROWS else ""

    def _clicked(self, item) -> None:
        index = item.data(ROW_ROLE)
        if index is not None:
            self.activate(index)

    def _move_selection(self, step: int) -> None:
        if not self.rows:
            return
        self.selected = max(0, min(len(self.rows) - 1, self.selected + step))
        for i, index in enumerate(self._item_of_row):
            self.list.item(index).setData(BADGE_ROLE, self._badge(i))
        self.list.setCurrentRow(self._item_of_row[self.selected])
        self.list.viewport().update()

    def activate(self, index: int) -> None:
        """Run row `index` (0-based) and close; out of range does nothing."""
        if not 0 <= index < len(self.rows):
            return
        run = self.rows[index].run
        self.hide()
        run()

    def _handle_key(self, event) -> bool:
        """Palette keys; True when the key was taken."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activate(self.selected)
            return True
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._move_selection(-1 if event.key() == Qt.Key.Key_Up else 1)
            return True
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            digit = option_digit(event.key(), event.text())
            if digit is not None:
                self.activate(digit - 1)
                return True
        return False

    def eventFilter(self, obj, event) -> bool:
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            return self._handle_key(event)
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:
        if not self._handle_key(event):
            super().keyPressEvent(event)
