"""Cmd/Ctrl+K command palette: jump to a caption or run a menu action.

Enter runs the selected row (row 1 until Up/Down moves the selection),
Option/Alt+2..9 run rows 2..9. The rows are CUES (captions
matched by text or timestamp) then ACTIONS (the menu actions, with their
shortcuts). The palette runs the menu's own QAction, so an action's enabled
state and behavior stay the same as in the menu.
"""

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from app.models.captions import CaptionSegment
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

# Menu actions that are not commands worth searching.
EXCLUDED = {
    "Cut",
    "Copy",
    "Paste",
    "Select All",
    "Quit Tekstitys",
    "Close Window",
    "Minimize",
    "Zoom",
    "Command Palette…",
}
# Sketch order first; any other menu action follows in menu order.
PRIORITY = [
    "Transcribe",
    "Render Video…",
    "Add Caption",
    "Auto Dodge",
    "Fit Timeline",
    "Save Project",
    "Fix Orphans",
]


@dataclass
class Row:
    section: str  # "cues" or "actions"
    label: str
    hint: str  # timestamp for a cue, shortcut for an action
    run: Callable[[], None]


def action_rows(actions) -> list[Row]:
    """Menu QActions as rows, sketch order first. Duplicate names count once."""
    seen: dict[str, object] = {}
    for action in actions:
        text = action.text().replace("&", "")
        if text and text not in EXCLUDED and text not in seen:
            seen[text] = action
    names = [n for n in PRIORITY if n in seen] + [n for n in seen if n not in PRIORITY]
    return [
        Row(
            "actions",
            name,
            seen[name].shortcut().toString(QKeySequence.SequenceFormat.NativeText),
            lambda a=seen[name]: a.trigger(),
        )
        for name in names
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
) -> list[Row]:
    query = query.strip()
    cues = []
    for seg in segments:
        stamp = format_timestamp(seg.start_ms)
        if not query or matches(query, f"{seg.text} {stamp}"):
            cues.append(
                Row("cues", seg.text.strip() or "(empty)", stamp, lambda s=seg: jump(s))
            )
    cues = cues[: IDLE_CUES if not query else MAX_RESULTS]
    acts = [r for r in actions if not query or matches(query, r.label)]
    return (cues + acts)[:MAX_RESULTS]


def option_digit(key: int, text: str) -> int | None:
    """2..9 for Option+digit, by key or by the character macOS types."""
    if Qt.Key.Key_2 <= key <= Qt.Key.Key_9:
        return key - Qt.Key.Key_0
    return _MAC_OPTION_CHARS.get(text)


class CommandPalette(QDialog):
    def __init__(self, parent, get_segments, get_actions, jump) -> None:
        super().__init__(parent)
        self.setWindowTitle("Command Palette")
        self.setModal(True)
        self.resize(520, 360)
        self._get_segments = get_segments
        self._get_actions = get_actions
        self._jump = jump
        self.rows: list[Row] = []
        self.selected = 0  # 0-based row that Enter runs
        self._item_of_row: list[int] = []  # list index of each row's item
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Jump to a caption or run an action")
        self.list = QListWidget(self)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout = QVBoxLayout(self)
        layout.addWidget(self.input)
        layout.addWidget(self.list)
        self.input.textChanged.connect(self.refresh)
        # The focused search field sees every key first and would type the
        # character an Option chord produces; take the chords before it.
        self.input.installEventFilter(self)
        self.list.itemClicked.connect(lambda item: self.activate(self.list.row(item)))
        self.refresh()

    def open_palette(self) -> None:
        self.input.clear()
        self.refresh()
        self.show()
        self.input.setFocus()

    def refresh(self, *_args) -> None:
        self.rows = build_rows(
            self.input.text(), self._get_segments(), self._get_actions(), self._jump
        )
        self.selected = 0
        self._render()

    def _render(self) -> None:
        self.list.clear()
        self._item_of_row = []
        last = None
        for i, row in enumerate(self.rows):
            if row.section != last:
                head = QListWidgetItem("CUES" if row.section == "cues" else "ACTIONS")
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(head)
                last = row.section
            if i == self.selected:
                badge = "\u21b5"
            elif 1 <= i < MAX_ROWS:
                badge = f"\u2325{i + 1}"
            else:
                badge = ""
            item = QListWidgetItem(f"{badge:>3}  {row.label}    {row.hint}")
            item.setData(Qt.ItemDataRole.UserRole, i)
            self.list.addItem(item)
            self._item_of_row.append(self.list.count() - 1)
        if self._item_of_row:
            self.list.setCurrentRow(self._item_of_row[self.selected])

    def _move_selection(self, step: int) -> None:
        if not self.rows:
            return
        self.selected = max(0, min(len(self.rows) - 1, self.selected + step))
        self._render()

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
