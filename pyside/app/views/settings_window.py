"""Settings: a window of panes (Selkeä, Settings). One topic shows at a time, it
stays beside the work, and every change holds at once."""

from __future__ import annotations

import threading
from functools import partial
from pathlib import Path
from typing import Any, Callable

import shiboken6
from PySide6.QtCore import QEvent, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app import labels, motion, theme
from app.models.captions import DEFAULT_MAX_CAPTION_WORDS
from app.portal_client import Portal, PortalError
from app.services import render_settings, secret_store, updates
from app.services.render_settings import (
    BUG_CORNERS,
    BUG_FILES,
    BUG_OPACITIES,
    BUG_SIZES,
    BUMPER_FILES,
    BUMPERS,
)
from app.services.secret_store import PORTAL_TOKEN, StoreError
from app.views.portal_dialog import URL_KEY
from app.views.tile_buttons import CHECK_STYLE, ROW_HEIGHT, set_icon

PANE_KEY = "settings/pane"
ENGINE_KEY = "transcription/backend"
MODEL_KEY = "transcription/whisper_model"
WORDS_KEY = "transcription/max_caption_words"

WIDTH = 640
LABEL_WIDTH = 200
CHECK_INDENT = 22  # the box and its gap: help is under the text of a check
PANES = (
    ("General", "gear"),
    ("Transcription", "mic"),
    ("Video", "film"),
    ("Accounts", "people"),
)
ENGINES = (("orukeet", "Orukeet"), ("whisper", "Whisper"))
WHISPER_MODELS = ["tiny", "base", "small", "medium", "large", "turbo"]
# Another program's error can run to pages, and nothing here scrolls.
MAX_STATUS = 280

_WINDOW = (
    CHECK_STYLE
    + """
QWidget#settings { background-color: $surface_panel; }
QLabel { color: $text; font-size: 12px; }
QPushButton { background-color: $surface_raised; color: $text; font-size: 12px;
    border: 1px solid $border; border-radius: $radius_sm; padding: 3px 12px; }
QPushButton:hover { background-color: $surface_hover; border-color: $border_strong; }
QPushButton:pressed { background-color: $surface_panel; }
QPushButton:focus { border-color: $focus_ring; }
QPushButton:disabled { background-color: $surface_panel; border-color: $border_subtle; color: $text_disabled; }
QLineEdit, QComboBox, QSpinBox { background-color: $surface_raised; color: $text; font-size: 12px;
    border: 1px solid $border_strong; border-radius: $radius_sm; padding: 3px 8px; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: $focus_ring; }
QComboBox:disabled { background-color: $surface_panel; border-color: $border_subtle; color: $text_disabled; }
QSpinBox { padding-right: 2px; }
QSpinBox::up-button, QSpinBox::down-button { border: none; width: 18px; background: transparent; }
QSpinBox::up-arrow { image: url($chevron_up_url); width: 10px; height: 10px; }
QSpinBox::down-arrow { image: url($chevron_url); width: 10px; height: 10px; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox::down-arrow { image: url($chevron_url); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background-color: $surface_raised; color: $text;
    selection-background-color: $accent_subtle; selection-color: $accent_text; }
QToolButton#pane { background: transparent; border: 1px solid transparent; border-radius: $radius_md;
    color: $text; font-size: 11px; padding: 4px 8px; }
QToolButton#pane:hover { background-color: $surface_hover; }
QToolButton#pane:checked { background-color: $surface_active; }
QToolButton#pane:focus { border-color: $focus_ring; }
QFrame#rule { background-color: $border_subtle; border: none; }
QFrame#rule[inset="true"] { margin: 0 8px; }
QFrame#row { background: transparent; border: none; border-radius: $radius_sm; }
QFrame#row[match="true"] { background-color: $accent_subtle; }
QLabel#noMatch { color: $text_secondary; padding: 24px; }
"""
)
_HELP = "QLabel { color: $text_tertiary; font-size: 11px; background: transparent; }"
# On the fill of a match, where the usual help is too faint.
_MARKED_HELP = _HELP.replace("tertiary", "secondary")
_ERROR = "QLabel { color: $danger_text; font-size: 11px; background: transparent; }"


def _text(key: str, default: str = "") -> str:
    return str(QSettings().value(key, default, type=str) or default)


class _Row(QFrame):
    """A label and its field, on the grid: what a search finds and marks."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.setObjectName("row")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.label = QLabel(text)

    def words(self) -> str:
        """All that the row says, chosen or not."""
        said = []
        for child in self.findChildren(QWidget):
            if isinstance(child, QComboBox):
                said += [child.itemText(i) for i in range(child.count())]
            elif isinstance(child, (QLabel, QAbstractButton)):
                said.append(child.text())
        return " ".join(said).casefold()


class _FileRow:
    """The buttons and the line of a setting that is a file."""

    def __init__(self, what: str, help_label: QLabel) -> None:
        self.choose = QPushButton(labels.label("Choose…"))
        self.choose.setAccessibleName(f"Choose the {what}")
        self.remove = QPushButton(labels.label("Remove"))
        self.remove.setAccessibleName(f"Remove the {what}")
        self.status = help_label


class SettingsWindow(QWidget):
    engine_changed = Signal(str)
    test_versions_chosen = Signal(bool)
    video_changed = Signal()
    _answered = Signal(object)  # a callable, to run in the window's own thread

    def __init__(self, core: Any = None, updater: Any = None, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("settings")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.core = core
        self.updater = updater or updates.shared()
        self._busy: set[str] = set()  # downloads under way, by model
        self._portal_try = 0
        self._found: list[str] = []  # the panes a search matches
        self._answered.connect(self._run)
        theme.style(self, _WINDOW)

        # The content always has its full size; the window's edge moves over it.
        self.content = QWidget(self)
        self._motion = None
        column = QVBoxLayout(self.content)
        column.setContentsMargins(0, 8, 0, 16)
        column.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 0, 16, 8)
        bar.setSpacing(4)
        self._group = QButtonGroup(self)
        self.pane_buttons: list[QToolButton] = []
        for number, (name, icon_name) in enumerate(PANES, start=1):
            button = QToolButton()
            button.setObjectName("pane")
            button.setText(name)
            button.setCheckable(True)
            button.setIconSize(QSize(26, 26))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            set_icon(button, icon_name, checked="accent")
            button.setMinimumWidth(72)
            self._group.addButton(button)
            button.toggled.connect(partial(self._pane_toggled, name))
            QShortcut(QKeySequence(f"Ctrl+{number}"), self, button.click)
            bar.addWidget(button)
            self.pane_buttons.append(button)
        bar.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search settings")
        self.search.setAccessibleName("Search settings")
        self.search.setFixedWidth(168)
        self.search.setMinimumHeight(ROW_HEIGHT)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search)
        self.search.installEventFilter(self)
        QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self, self._find)
        bar.addWidget(self.search)
        column.addLayout(bar)
        self.no_match = QLabel()
        self.no_match.setObjectName("noMatch")
        self.no_match.setTextFormat(Qt.TextFormat.PlainText)
        self.no_match.setWordWrap(True)
        self.no_match.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_match.hide()
        column.addWidget(self._rule())
        column.addSpacing(16)

        column.addWidget(self.no_match)
        self.rows: list[_Row] = []
        self.panes: dict[str, QWidget] = {}
        for name, build in (
            ("General", self._build_general),
            ("Transcription", self._build_transcription),
            ("Video", self._build_video),
            ("Accounts", self._build_accounts),
        ):
            pane = QWidget()
            rows = QVBoxLayout(pane)
            # With the rows' own margins: 16 px at the sides, 10 px between.
            rows.setContentsMargins(8, 0, 8, 0)
            rows.setSpacing(2)
            build(rows)
            pane.hide()
            column.addWidget(pane)
            self.panes[name] = pane
            self.rows += pane.findChildren(_Row)
            button = self.pane_buttons[len(self.panes) - 1]
            button.clicked.connect(partial(self._show_pane, name))
        QShortcut(QKeySequence(QKeySequence.StandardKey.Close), self, self.close)
        for button, *texts in (
            (self.orukeet_button, "Verify files", "Download", "Downloading…"),
            (self.whisper_button, "Download", "Downloading…"),
            (self.portal_button, "Test connection", "Connecting…"),
        ):
            self._steady(button, *texts)
        self._refresh()

    # The window

    def open_pane(self, name: str | None = None) -> None:
        """Show Settings on `name`, or on the pane it was left on."""
        name = name or _text(PANE_KEY, PANES[0][0])
        names = [pane for pane, _icon in PANES]
        button = self.pane_buttons[names.index(name) if name in names else 0]
        if not self.isVisible():
            self._refresh()
        if button.isChecked():
            self._show_pane(button.text())
        else:
            button.setChecked(True)
        self.show()
        self._fit()
        self.raise_()
        self.activateWindow()
        self.setFocus()  # no pane or field is lit until the person tabs to one

    def _pane_toggled(self, name: str, on: bool) -> None:
        if on:
            self._show_pane(name)

    def _show_pane(self, name: str) -> None:
        self.no_match.hide()
        for other, pane in self.panes.items():
            pane.setVisible(other == name)
        self.setWindowTitle(name if labels.on_mac() else f"Settings – {name}")
        QSettings().setValue(PANE_KEY, name)
        self._fit()

    def _fit(self) -> None:
        """As tall as the pane on show; nothing scrolls."""
        for child in self.findChildren(QWidget):
            child.ensurePolished()
        layout = self.content.layout()
        layout.activate()
        height = layout.totalHeightForWidth(WIDTH)
        self.content.setFixedSize(WIDTH, height)
        motion.end(self._motion)
        start = self.height()
        self._motion = motion.play(
            self,
            "base",
            "standard",
            lambda part: self.setFixedSize(
                WIDTH, round(start + (height - start) * part)
            ),
            still=not self.isVisible() or start == height,
        )

    # Search

    def _find(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def matches(self, row: _Row, text: str) -> bool:
        said = row.words()
        return all(word in said for word in text.casefold().split())

    def _search(self, text: str) -> None:
        """Mark the rows that match, and open the first pane that has one."""
        found = {row for row in self.rows if text.strip() and self.matches(row, text)}
        for row in self.rows:
            if bool(row.property("match")) != (row in found):
                row.setProperty("match", row in found)
                row.style().unpolish(row)
                row.style().polish(row)
                for label in row.findChildren(QLabel, "help"):
                    self._dress(label)
        self._found = [
            name
            for name, pane in self.panes.items()
            if any(pane.isAncestorOf(row) for row in found)
        ]
        if self._found:
            self._go_to(self._found[0])
        elif text.strip():
            for pane in self.panes.values():
                pane.hide()
            self.no_match.setText(f"No setting matches “{text.strip()}”.")
            self.no_match.show()
            self._fit()
        else:
            self._show_pane(self._group.checkedButton().text())

    def _go_to(self, name: str) -> None:
        button = self.pane_buttons[[pane for pane, _icon in PANES].index(name)]
        if button.isChecked():
            self._show_pane(name)
        else:
            button.setChecked(True)

    def _step_search(self, by: int) -> None:
        """To the next or the previous pane with a match."""
        if not self._found:
            return
        checked = self._group.checkedButton()
        # The pane on screen may have been chosen after the search ran, so it
        # need not be one of the matches: step in from the end being stepped to.
        here = checked.text() if checked is not None else ""
        if here in self._found:
            now = self._found.index(here)
        else:
            now = -1 if by > 0 else 0
        self._go_to(self._found[(now + by) % len(self._found)])

    def eventFilter(self, watched, event) -> bool:
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(event.key())
            if step:
                self._step_search(step)
                return True
            if event.key() == Qt.Key.Key_Escape and self.search.text():
                self.search.clear()
                return True
        return super().eventFilter(watched, event)

    def _refresh(self) -> None:
        """What can change while the window is closed."""
        self._show_updates()
        self._show_video()
        self._check_orukeet()
        self._check_whisper()

    # The grid

    @staticmethod
    def _rule() -> QFrame:
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        return rule

    def _group_rule(self, rows: QVBoxLayout) -> None:
        # 16 px above and below, with the rows' own margins and spacing.
        rows.addSpacing(8)
        rule = self._rule()
        rule.setProperty("inset", True)
        rows.addWidget(rule)
        rows.addSpacing(8)

    @staticmethod
    def _row(rows: QVBoxLayout, text: str, *field) -> None:
        """A label, and beside it the field's lines: widgets, or tuples of
        widgets that share a line."""
        frame = _Row(text)
        row = QHBoxLayout(frame)
        row.setContentsMargins(8, 4, 8, 4)
        row.setSpacing(12)
        label = frame.label
        label.setFixedWidth(LABEL_WIDTH)
        label.setMinimumHeight(ROW_HEIGHT)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(label, 0, Qt.AlignmentFlag.AlignTop)
        lines = QVBoxLayout()
        lines.setSpacing(4)
        above = None
        for line in field:
            box = QHBoxLayout()
            box.setSpacing(8)
            widgets = line if isinstance(line, tuple) else (line,)
            for widget in widgets:
                wide = isinstance(widget, (QLabel, QLineEdit))
                if not isinstance(widget, QLabel):
                    widget.setMinimumHeight(ROW_HEIGHT)
                    # A Mac's own controls otherwise shift by their margins and
                    # leave the line the fields share.
                    widget.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
                    if not widget.accessibleName() and not hasattr(widget, "click"):
                        widget.setAccessibleName(text)
                box.addWidget(widget, 1 if wide else 0)
            if not any(isinstance(w, (QLabel, QLineEdit)) for w in widgets):
                box.addStretch(1)
            if isinstance(line, QLabel) and isinstance(above, QCheckBox):
                box.setContentsMargins(CHECK_INDENT, 0, 0, 0)
            above = line
            lines.addLayout(box)
        row.addLayout(lines, 1)
        rows.addWidget(frame)

    @staticmethod
    def _steady(button: QPushButton, *texts: str) -> None:
        """Room for each of `texts`, so nothing moves when the button says another."""
        button.ensurePolished()
        now, widths = button.text(), []
        for text in texts:
            button.setText(labels.label(text))
            widths.append(button.sizeHint().width())
        button.setText(now)
        button.setFixedWidth(max(widths))

    @staticmethod
    def _help(text: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName("help")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        theme.style(label, _HELP)
        return label

    @staticmethod
    def _dress(label: QLabel) -> None:
        """An error in red; help faint, but not on the fill of a match."""
        row = label.parentWidget()
        marked = isinstance(row, _Row) and row.property("match")
        usual = _MARKED_HELP if marked else _HELP
        theme.style(label, _ERROR if label.property("error") else usual)

    def _say(self, label: QLabel, text: str, *, error: bool = False) -> None:
        label.setProperty("error", error)
        self._dress(label)
        text = text.strip()
        short = text if len(text) <= MAX_STATUS else text[:MAX_STATUS].rstrip() + "…"
        label.setText(short)
        label.setToolTip(text if short != text else "")
        label.setVisible(bool(text))
        if self.isVisible():
            self._fit()

    # Answers from other threads

    def _run(self, action: Callable[[], None]) -> None:
        action()

    def _answer(self, action: Callable[[], None]) -> None:
        """Run `action` in the window's thread, unless the window is gone."""
        try:
            if shiboken6.isValid(self):
                self._answered.emit(action)
        except RuntimeError:
            pass  # it went between the check and the call

    def _ask(self, method: str, params: Any, then: Callable[[Any, str], None]) -> None:
        """Ask the core; `then(result, error)` runs in the window's thread."""

        def done(future) -> None:
            try:
                result, error = future.result(), ""
            except Exception as err:
                result, error = None, str(err) or type(err).__name__
            self._answer(lambda: then(result, error))

        self.core.call(method, params).add_done_callback(done)

    # General

    def _build_general(self, rows: QVBoxLayout) -> None:
        self.auto_update = QCheckBox("Check for updates automatically")
        self.auto_update.clicked.connect(self._set_updates)
        self.update_help = self._help()
        self.test_versions = QCheckBox("Offer test versions too")
        self.test_versions.clicked.connect(self._set_test_versions)
        self.test_help = self._help(
            "Try new things before they are released. If you turn this off, a test "
            "version you have stays until the next release replaces it."
        )
        self._row(
            rows,
            "Updates",
            self.auto_update,
            self.update_help,
            self.test_versions,
            self.test_help,
        )

    def _set_test_versions(self, on: bool) -> None:
        updates.set_test_versions(on)
        self.test_versions_chosen.emit(on)

    def _set_updates(self, on: bool) -> None:
        self.updater.set_automatic(on)

    def _show_updates(self) -> None:
        on = self.updater.automatic()
        self.auto_update.setEnabled(on is not None)
        self.auto_update.setChecked(bool(on))
        self.test_versions.setEnabled(on is not None)
        self.test_versions.setChecked(updates.test_versions())
        self._say(
            self.update_help,
            "This copy cannot update itself. Get new versions from the releases page."
            if on is None
            else "You are asked before a new version is installed.",
        )

    # Transcription

    def _build_transcription(self, rows: QVBoxLayout) -> None:
        self.engines: dict[str, QRadioButton] = {}
        for key, name in ENGINES:
            radio = QRadioButton(name)
            radio.toggled.connect(partial(self._engine_toggled, key))
            self.engines[key] = radio
        self.set_engine(_text(ENGINE_KEY, "orukeet"))
        self._row(
            rows,
            "Speech engine",
            *self.engines.values(),
            self._help("Both work on this computer; the sound never leaves it."),
        )
        self._group_rule(rows)

        self.orukeet_button = QPushButton()
        self.orukeet_button.clicked.connect(self._install_orukeet)
        self.orukeet_status = self._help()
        self._row(rows, "Orukeet model", self.orukeet_button, self.orukeet_status)

        self.whisper_model = QComboBox()
        self.whisper_model.addItems(WHISPER_MODELS)
        self.whisper_model.setCurrentText(_text(MODEL_KEY, "tiny"))
        self.whisper_model.setMinimumWidth(128)
        self.whisper_model.currentTextChanged.connect(self._model_chosen)
        self.whisper_button = QPushButton(labels.label("Download"))
        self.whisper_button.setAccessibleName("Download the Whisper model")
        self.whisper_button.clicked.connect(self._download_whisper)
        self.whisper_status = self._help()
        self._row(
            rows,
            "Whisper model",
            (self.whisper_model, self.whisper_button),
            self.whisper_status,
        )
        self._group_rule(rows)

        self.max_words = QSpinBox()
        self.max_words.setRange(2, 20)
        self.max_words.setFixedWidth(128)
        self.max_words.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.max_words.setValue(
            int(QSettings().value(WORDS_KEY, DEFAULT_MAX_CAPTION_WORDS, type=int))
        )
        self.max_words.valueChanged.connect(
            lambda value: QSettings().setValue(WORDS_KEY, int(value))
        )
        self._row(
            rows,
            "Words per caption, at most",
            self.max_words,
            self._help("Used the next time you transcribe."),
        )

    def set_engine(self, key: str) -> None:
        self.engines.get(key, self.engines["orukeet"]).setChecked(True)

    def _engine_toggled(self, key: str, on: bool) -> None:
        if on:
            QSettings().setValue(ENGINE_KEY, key)
            self.engine_changed.emit(key)

    def _check_orukeet(self) -> None:
        if "orukeet" in self._busy:
            return
        self._show_orukeet("Checking the model…", can_act=False)
        if self.core is None:
            self._show_orukeet("The transcription core is unavailable.", can_act=False)
            return

        def then(installed, error: str) -> None:
            if "orukeet" in self._busy:
                return
            if error:
                self._show_orukeet(
                    f"The model could not be checked: {error}", error=True
                )
            elif installed:
                self._show_orukeet("The model is ready.", ready=True)
            else:
                self._show_orukeet("The model is not downloaded yet.")

        self._ask("checkOrukeetInstalled", {}, then)

    def _show_orukeet(
        self, text: str, *, ready=False, can_act=True, error=False
    ) -> None:
        self.orukeet_button.setText(
            labels.label("Verify files" if ready else "Download")
        )
        self.orukeet_button.setAccessibleName(
            "Verify the Orukeet model" if ready else "Download the Orukeet model"
        )
        if "orukeet" in self._busy:
            self.orukeet_button.setText("Downloading…")
        self.orukeet_button.setEnabled(can_act)
        self._say(self.orukeet_status, text, error=error)

    def _install_orukeet(self) -> None:
        self._busy.add("orukeet")
        self._show_orukeet("Downloading and verifying the model…", can_act=False)

        def then(_result, error: str) -> None:
            self._busy.discard("orukeet")
            if error:
                self._show_orukeet(f"The model was not downloaded: {error}", error=True)
            else:
                self._show_orukeet("The model is ready.", ready=True)

        self._ask("installOrukeet", {}, then)

    def _model_chosen(self, model: str) -> None:
        QSettings().setValue(MODEL_KEY, model)
        self._check_whisper()

    def _check_whisper(self) -> None:
        model = self.whisper_model.currentText()
        if model in self._busy:
            self._show_whisper(model, f"Downloading {model}…", can_download=False)
            return
        self._show_whisper(model, f"Checking {model}…", can_download=False)
        if self.core is None:
            self._show_whisper(
                model, "The transcription core is unavailable.", can_download=False
            )
            return

        def then(installed, error: str) -> None:
            if model in self._busy:
                return
            if error:
                self._show_whisper(model, f"{model} could not be checked: {error}")
            elif installed:
                self._show_whisper(model, f"{model} is ready.", can_download=False)
            else:
                self._show_whisper(model, f"{model} is not downloaded yet.")

        self._ask("checkWhisperModel", model, then)

    def _show_whisper(
        self, model: str, text: str, *, can_download=True, error=False
    ) -> None:
        """Say how `model` is, unless another is chosen by now."""
        if model != self.whisper_model.currentText():
            return
        self.whisper_button.setText(
            "Downloading…" if model in self._busy else labels.label("Download")
        )
        self.whisper_button.setEnabled(can_download)
        self._say(self.whisper_status, text, error=error)

    def _download_whisper(self) -> None:
        model = self.whisper_model.currentText()
        self._busy.add(model)
        self._show_whisper(model, f"Downloading {model}…", can_download=False)

        def then(_result, error: str) -> None:
            self._busy.discard(model)
            if error:
                self._show_whisper(
                    model, f"{model} was not downloaded: {error}", error=True
                )
            else:
                self._show_whisper(model, f"{model} is ready.", can_download=False)

        self._ask("downloadWhisperModel", {"model": model}, then)

    # Video

    def _build_video(self, rows: QVBoxLayout) -> None:
        self.clip_rows = {
            which: _FileRow(f"{which} clip", self._help()) for which in BUMPERS
        }
        self.logo_row = _FileRow("logo", self._help())
        for which, row in self.clip_rows.items():
            row.choose.clicked.connect(partial(self._choose_clip, which))
            row.remove.clicked.connect(partial(self._set_clip, which, ""))
            self._row(
                rows, f"{which.capitalize()} clip", (row.choose, row.remove), row.status
            )
        self._group_rule(rows)

        self.logo_row.choose.clicked.connect(self._choose_logo)
        self.logo_row.remove.clicked.connect(partial(self._set_logo, ""))
        self._row(
            rows,
            "Logo",
            (self.logo_row.choose, self.logo_row.remove),
            self.logo_row.status,
        )
        self.logo_corner = self._logo_choice(rows, "Corner", "corner", BUG_CORNERS)
        self.logo_size = self._logo_choice(rows, "Size", "sizePct", BUG_SIZES)
        self.logo_opacity = self._logo_choice(
            rows, "Opacity (%)", "opacity", BUG_OPACITIES
        )

    def _logo_choice(self, rows, text: str, name: str, choices) -> QComboBox:
        combo = QComboBox()
        for label, value in choices:
            combo.addItem(label, value)
        combo.setFixedWidth(128)
        combo.activated.connect(lambda _i: self._set_logo_style(name, combo))
        self._row(rows, text, combo)
        return combo

    def _show_video(self) -> None:
        """What is chosen now, and whether it is still where it was."""
        for which, row in self.clip_rows.items():
            when = "before" if which == "intro" else "after"
            self._show_file(
                row,
                render_settings.bumper_path(which),
                f"Played {when} the video in every render.",
            )
        path = render_settings.bug_path()
        self._show_file(
            self.logo_row,
            path,
            "Laid over every render. You can turn it off for one video under Output.",
        )
        style = render_settings.bug_style()
        for name, combo in (
            ("corner", self.logo_corner),
            ("sizePct", self.logo_size),
            ("opacity", self.logo_opacity),
        ):
            combo.setCurrentIndex(max(0, combo.findData(style[name])))
            combo.setEnabled(bool(path))

    def _show_file(self, row: _FileRow, path: str, what: str) -> None:
        row.remove.setEnabled(bool(path))
        name = Path(path).name
        if path and not Path(path).is_file():
            text = f"{name} is not there any more. It may have been moved or deleted."
            self._say(row.status, text, error=True)
        else:
            self._say(row.status, f"{name}. {what}" if path else f"None. {what}")

    def _pick_file(self, title: str, start: str, kinds: str) -> str:
        return QFileDialog.getOpenFileName(self, title, start, kinds)[0]

    def _choose_clip(self, which: str) -> None:
        now = render_settings.bumper_path(which)
        path = self._pick_file(f"Choose {which.capitalize()} Clip", now, BUMPER_FILES)
        if path:
            self._set_clip(which, path)

    def _set_clip(self, which: str, path: str) -> None:
        render_settings.set_bumper(which, path)
        self._video_was_changed()

    def _choose_logo(self) -> None:
        path = self._pick_file("Choose Logo", render_settings.bug_path(), BUG_FILES)
        if path:
            self._set_logo(path)

    def _set_logo(self, path: str) -> None:
        render_settings.set_bug_path(path)
        self._video_was_changed()

    def _set_logo_style(self, name: str, combo: QComboBox) -> None:
        render_settings.set_bug_style(name, combo.currentData())
        self._video_was_changed()

    def _video_was_changed(self) -> None:
        self._show_video()
        self.video_changed.emit()

    # Accounts

    def _build_accounts(self, rows: QVBoxLayout) -> None:
        self.portal_url = QLineEdit(_text(URL_KEY))
        self.portal_url.setPlaceholderText("https://review.example.com")
        try:
            self._kept_token, refused = secret_store.read(PORTAL_TOKEN), ""
        except StoreError as err:
            self._kept_token, refused = "", str(err)
        self.portal_token = QLineEdit(self._kept_token)
        self.portal_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.portal_button = QPushButton(labels.label("Test connection"))
        self.portal_button.clicked.connect(self._test_portal)
        self.portal_status = self._help()
        self.portal_url.textChanged.connect(self._portal_edited)
        self.portal_token.textChanged.connect(self._portal_edited)
        self._row(
            rows,
            "Review portal",
            self.portal_url,
            self._help("Where clients watch a video and correct its captions."),
        )
        self._row(rows, "Admin token", self.portal_token)
        self._row(rows, "Connection", self.portal_button, self.portal_status)
        self._portal_edited()
        if refused:
            self._say(self.portal_status, refused, error=True)

    def _keep_token(self, token: str) -> str:
        """Put the token in the Keychain; returns why not, when it is refused."""
        # Only what was typed here: a token that could not be read stays.
        if token != self._kept_token:
            try:
                secret_store.write(PORTAL_TOKEN, token)
                self._kept_token = token
            except StoreError as err:
                return str(err)
        return ""

    def _portal_edited(self) -> None:
        url, token = self.portal_url.text().strip(), self.portal_token.text().strip()
        if _text(URL_KEY) != url:
            QSettings().setValue(URL_KEY, url)
        refused = self._keep_token(token)
        self._portal_try += 1  # an answer about the old values is late
        self.portal_button.setEnabled(bool(url and token))
        self.portal_button.setText(labels.label("Test connection"))
        self._say(self.portal_status, refused, error=bool(refused))

    def _test_portal(self) -> None:
        self._portal_try += 1
        this_try = self._portal_try
        url, token = self.portal_url.text().strip(), self.portal_token.text().strip()
        # Publishing uses the kept token, so that is the one to test.
        if refused := self._keep_token(token):
            self._say(self.portal_status, refused, error=True)
            return
        self.portal_button.setEnabled(False)
        self.portal_button.setText("Connecting…")
        self._say(self.portal_status, "")

        def show(text: str, error: bool) -> None:
            if this_try == self._portal_try:
                self.portal_button.setText(labels.label("Test connection"))
                self.portal_button.setEnabled(True)
                self._say(self.portal_status, text, error=error)

        def work() -> None:
            try:
                series = Portal(url, token, timeout=10).series()
                text, failed = f"Connected. Series on the portal: {len(series)}.", False
            except (PortalError, OSError, ValueError) as err:
                text, failed = f"Could not connect: {err}", True
            self._answer(lambda: show(text, failed))

        threading.Thread(target=work, daemon=True).start()
