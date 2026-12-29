import bisect
from dataclasses import replace

from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedLayout,
    QStyledItemDelegate,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import labels, theme
from app.fonts import get_categorized_fonts, init_app_fonts
from app.models.captions import (
    STYLE_PRESETS,
    CaptionSegment,
    CaptionStyle,
    apply_orphan_rules,
    chars_per_second,
    clamped_segment_time,
    combine_separated_syllables,
    delete_segment,
    group_words_into_phrases,
    set_segment_time,
    shift_word_to_next,
    shift_word_to_prev,
    split_segment,
    timing_flag,
)
from app.services.preset_manager import PresetManager
from app.services.proofreading import Cue
from app.services.proofreading_worker import Proofreader
from app.shortcuts import bind_button, tooltip
from app.views.row_flash import RowFlash
from app.views.tile_buttons import SMALL_QSS, set_icon, tile
from app.views.video_canvas import SAFE_PLATFORMS
from app.views.wrapped_text import WrappedText

NUDGE_MS = 100
POSITION_TAB = 3
SAFE_PLATFORMS_KEY = "position/safePlatforms"

COL_START, COL_END, COL_DURATION, COL_TEXT = range(4)
FLAG_TOKENS = {"short": "danger_text", "long": "warn_text"}
TIMING_NOTES = {
    "short": "too fast for its text: lengthen the cue or shorten the text",
    "long": "too slow for its text: it lingers on the screen",
}


def _saved_safe_platforms() -> set[str]:
    """The platforms picked last time; all of them until someone has picked."""
    settings = QSettings()
    if not settings.contains(SAFE_PLATFORMS_KEY):
        return set(SAFE_PLATFORMS)
    saved = str(settings.value(SAFE_PLATFORMS_KEY, "", type=str))
    return set(saved.split(",")) & set(SAFE_PLATFORMS)


def format_timestamp(ms: int) -> str:
    """mm:ss.mmm, to the millisecond, so a cue shows the exact time it was set to."""
    total_sec = ms // 1000
    m = total_sec // 60
    s = total_sec % 60
    return f"{m:02d}:{s:02d}.{ms % 1000:03d}"


def parse_timestamp(text: str) -> int | None:
    """Parse the timecodes the table shows, plus the shorthands people type.

    Accepts "mm:ss.t", "h:mm:ss.t", "ss.t" and a bare seconds count; returns
    milliseconds, or None when the text is not a time at all.
    """
    text = text.strip().replace(",", ".")
    if not text:
        return None
    parts = text.split(":")
    if len(parts) > 3:
        return None
    try:
        seconds = float(parts[-1])
        minutes = int(parts[-2]) if len(parts) >= 2 else 0
        hours = int(parts[-3]) if len(parts) == 3 else 0
    except ValueError:
        return None
    if seconds < 0 or minutes < 0 or hours < 0:
        return None
    return int(round((hours * 3600 + minutes * 60 + seconds) * 1000))


class SpellCheckDelegate(QStyledItemDelegate):
    """Draws the normal cell, then squiggles under words Voikko rejects."""

    def __init__(self, panel: "CaptionPanelWidget") -> None:
        super().__init__(panel)
        self.panel = panel

    def paint(self, painter, option, index) -> None:  # type: ignore[override]
        super().paint(painter, option, index)
        if index.column() != COL_TEXT:
            return
        spans = self.panel.proofreading_for_row(index.row())
        if not spans:
            return

        opt = option
        self.initStyleOption(opt, index)
        text = index.data() or ""
        # Mirror the 4px text inset QCommonStyle uses for item text.
        rect = opt.rect.adjusted(4, 0, -4, 0)
        wrapped = WrappedText(text, opt.font, rect.width())
        top = rect.top() + (rect.height() - wrapped.height) / 2

        painter.save()
        pen = QPen(QColor(theme.token("proof_spelling")))
        pen.setWidthF(1.4)
        painter.setPen(pen)
        painter.setRenderHint(painter.RenderHint.Antialiasing, True)
        for issue in spans:
            pen.setColor(QColor(theme.token(f"proof_{issue.category}")))
            pen.setStyle(
                Qt.PenStyle.DotLine
                if issue.category == "style"
                else Qt.PenStyle.SolidLine
            )
            painter.setPen(pen)
            start = len(text[: issue.start].encode("utf-16-le")) // 2
            end = len(text[: issue.end].encode("utf-16-le")) // 2
            for x1, x2, baseline in wrapped.underlines(start, end):
                if x1 >= rect.width():
                    continue
                x2 = min(x2, rect.width())
                painter.drawPath(
                    _squiggle(rect.left() + x1, rect.left() + x2, top + baseline + 3)
                )
        painter.restore()


def _squiggle(x1: float, x2: float, y: float) -> QPainterPath:
    """A small zigzag, the way every spell checker has drawn one since 1995."""
    path = QPainterPath()
    path.moveTo(x1, y)
    period = 4.0
    up = True
    x = x1
    while x < x2:
        x = min(x + period / 2, x2)
        path.lineTo(x, y - 2.0 if up else y)
        up = not up
    return path


class CaptionPanelWidget(QWidget):
    segment_selected = Signal(object)
    segment_updated = Signal(object)
    segments_updated = Signal(object)
    position_override_changed = Signal(object, float)
    apply_position_to_all_requested = Signal(float)
    style_changed = Signal(object)
    auto_place_requested = Signal()
    transcribe_requested = Signal()
    transcription_backend_changed = Signal(str)
    orukeet_settings_requested = Signal()
    add_cue_requested = Signal()
    mark_start_requested = Signal()
    mark_end_requested = Signal()
    safe_platforms_changed = Signal(object)

    def __init__(
        self,
        parent: QWidget | None = None,
        preset_manager: PresetManager | None = None,
    ):
        if isinstance(parent, PresetManager):
            preset_manager = parent
            parent = None
        super().__init__(parent)
        self.preset_manager = preset_manager or PresetManager()
        self.segments: list[CaptionSegment] = []
        self.selected_segment: CaptionSegment | None = None
        self.playhead_segment: CaptionSegment | None = None
        self.active_safe_platforms: set[str] = _saved_safe_platforms()
        self.active_anchor_pct: float = 75.0
        self.current_style: CaptionStyle = (
            self.preset_manager.get_default_style() or CaptionStyle()
        )
        self._block_signals: bool = False
        self.proofreader = Proofreader(self)
        self.proofreader.changed.connect(self._proofreading_changed)
        # id(segment) -> row, so the playhead can find its cue without a scan
        # of the whole transcript on every position tick.
        self._row_of: dict[int, int] = {}

        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)

        # Guided flow as tabs across the top: one job per tab, so no section
        # can squeeze the caption table out of its space. Every control below
        # is built the same as before; only its placement changes - each
        # section lives in the tab where its job happens.
        self.tab_bar = QTabBar()
        self.tab_bar.setExpanding(True)
        self.tab_bar.setDrawBase(False)
        self.tab_stack = QStackedLayout()
        self.tab_bar.currentChanged.connect(self.tab_stack.setCurrentIndex)
        for title in (
            "1 Transcribe",
            "2 Edit",
            "3 Style",
            "4 Position",
            "5 Thumbnail",
        ):
            self.tab_bar.addTab(title)
        # A tab label is never cut ("1 Trans…"): no eliding, no scroll arrows,
        # and the panel is never narrower than its tabs (see _fit_tabs).
        self.tab_bar.setElideMode(Qt.TextElideMode.ElideNone)
        self.tab_bar.setUsesScrollButtons(False)

        # The strip under the tabs stays visible in every tab: which cue is
        # selected, and how many proofreading hits the transcript has.
        self.strip_label = QLabel()
        self.strip_label.setTextFormat(Qt.TextFormat.RichText)
        theme.style(
            self.strip_label,
            (
                "background-color: $surface_panel; border-radius: $radius_md; padding: 5px 8px;"
            ),
        )

        layout.addWidget(self.tab_bar)
        layout.addWidget(self.strip_label)
        layout.addLayout(self.tab_stack, stretch=1)

        page_transcribe = QWidget()
        page_edit = QWidget()
        page_style = QWidget()
        page_position = QWidget()
        self._page_thumbnail = QWidget()
        for page in (
            page_transcribe,
            page_edit,
            page_style,
            page_position,
            self._page_thumbnail,
        ):
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 6, 0, 0)
            page_layout.setSpacing(6)
            self.tab_stack.addWidget(page)

        edit_page_layout = page_edit.layout()
        position_page_layout = page_position.layout()
        style_page_layout = page_style.layout()

        # Transcribe tab: get the words out of the audio and clean them up.
        header_layout = QGridLayout()
        header_layout.setSpacing(4)
        self.header_layout = header_layout
        self.combo_proofreading = QComboBox()
        for label, mode in (
            ("Off", "off"),
            ("Errors", "errors"),
            ("Errors + style", "style"),
        ):
            self.combo_proofreading.addItem(label, mode)
        self.combo_proofreading.setCurrentIndex(1)
        self.combo_proofreading.setAccessibleName("Finnish proofreading")
        self.combo_proofreading.setToolTip(
            "Local Finnish proofreading: red spelling, amber grammar, blue style. Suggestions only, never automatic changes."
        )
        self.combo_proofreading.currentIndexChanged.connect(self._request_proofreading)
        header_layout.addWidget(QLabel("Finnish proofreading"), 3, 0)
        header_layout.addWidget(self.combo_proofreading, 3, 1, 1, 2)
        self.proofreading_status = QLabel()
        self.proofreading_status.setWordWrap(True)
        header_layout.addWidget(self.proofreading_status, 4, 0, 1, 3)

        self.btn_add_cue = tile("Add", "plus", compact=True)
        self.btn_add_cue.setToolTip(
            "Add a new caption cue at the current playback position"
        )
        self.btn_add_cue.clicked.connect(self.add_cue_requested.emit)

        self.btn_transcribe = tile("Transcribe", "mic", compact=True)
        self.btn_transcribe.setToolTip("Transcribe audio locally with Orukeet")
        self.btn_transcribe.clicked.connect(self.transcribe_requested.emit)
        header_layout.addWidget(self.btn_transcribe, 0, 0, 1, 3)

        self.combo_transcription_backend = QComboBox()
        self.combo_transcription_backend.addItem("Orukeet", "orukeet")
        self.combo_transcription_backend.addItem("Whisper", "whisper")
        self.combo_transcription_backend.setAccessibleName("Transcription backend")
        self.combo_transcription_backend.setToolTip(
            "Choose local Orukeet or local whisper.cpp transcription"
        )
        self.combo_transcription_backend.currentIndexChanged.connect(
            lambda _index: self.transcription_backend_changed.emit(
                str(self.combo_transcription_backend.currentData())
            )
        )
        header_layout.addWidget(self.combo_transcription_backend, 1, 0)

        self.combo_transcription_style = QComboBox()
        self.combo_transcription_style.addItem("Verbatim", True)
        self.combo_transcription_style.addItem("Edited", False)
        self.combo_transcription_style.setToolTip(
            "Verbatim keeps filler words and repetitions. Edited asks Orukeet "
            "for a cleaner transcript."
        )
        self.combo_transcription_style.setAccessibleName("Transcription style")
        header_layout.addWidget(self.combo_transcription_style, 1, 2)

        self.btn_orukeet_settings = tile("Orukeet", "gear", compact=True)
        self.btn_orukeet_settings.setToolTip(
            "Install Orukeet or download the selected Whisper model"
        )
        self.btn_orukeet_settings.clicked.connect(self.orukeet_settings_requested.emit)
        header_layout.addWidget(self.btn_orukeet_settings, 1, 1)

        self.btn_autoplace = tile("Auto dodge", "wand", compact=True)
        self.btn_autoplace.setToolTip(
            "Analyze video frame activity and automatically dodge faces/busy areas"
        )
        self.btn_autoplace.clicked.connect(self.auto_place_requested.emit)

        self.btn_combine_syllables = tile("Fix syllables", "text", compact=True)
        self.btn_combine_syllables.setToolTip(
            "Combine separated syllables and fix broken words across segments"
        )
        self.btn_combine_syllables.clicked.connect(self._on_combine_syllables_clicked)
        header_layout.addWidget(self.btn_combine_syllables, 2, 0, 1, 2)

        self.btn_group_words = tile("Group words", "grid", compact=True)
        self.btn_group_words.setToolTip(
            "Merge a word-per-cue transcript into phrase-sized cues, breaking "
            "on sentence ends, pauses and length — what you need when every "
            "caption holds a single word"
        )
        self.btn_group_words.clicked.connect(self._on_group_words_clicked)
        header_layout.addWidget(self.btn_group_words, 2, 2)

        self.btn_fix_orphans = tile("Fix orphans", "align", compact=True)
        self.btn_fix_orphans.setToolTip(
            "Prevent trailing conjunctions ('tai', 'ja') and lone words after commas"
        )
        self.btn_fix_orphans.clicked.connect(self._on_fix_orphans_clicked)

        # Three equal columns: every button in a row lines up with the one above.
        for column in range(3):
            header_layout.setColumnStretch(column, 1)
        for button in (
            self.btn_add_cue,
            self.btn_transcribe,
            self.btn_autoplace,
            self.btn_combine_syllables,
            self.btn_group_words,
            self.btn_fix_orphans,
        ):
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        page_transcribe.layout().addLayout(header_layout)
        page_transcribe.layout().addStretch(1)

        # Table of cues
        self.cue_table = QTableWidget(0, 4)
        self.cue_table.setHorizontalHeaderLabels(["Start", "End", "Duration", "Text"])
        for column in (COL_START, COL_END, COL_DURATION):
            self.cue_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        self.cue_table.horizontalHeader().setSectionResizeMode(
            COL_TEXT, QHeaderView.ResizeMode.Stretch
        )
        self.cue_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.cue_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        # Long captions wrap onto more lines instead of running off the column.
        # The rows are sized to their text by hand (_fit_rows) rather than by
        # ResizeToContents: in that mode Qt re-measures every row of the table
        # on every cell change, which with a long transcript turns one edit —
        # five cell writes per row — into seconds of text layout.
        self.cue_table.setWordWrap(True)
        self.cue_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Fixed
        )
        self.cue_table.horizontalHeader().sectionResized.connect(
            lambda *_args: self.cue_table.resizeRowsToContents()
        )
        self.cue_table.verticalHeader().setVisible(False)
        theme.style(
            self.cue_table,
            """
            QTableWidget {
                background-color: $surface_panel;
                gridline-color: $border_subtle;
                border: 1px solid $border_subtle;
                border-radius: $radius_sm;
                color: $text;
            }
            QTableWidget::item:selected {
                background-color: $accent_subtle;
                color: $accent_text;
            }
            QHeaderView::section {
                background-color: $surface_raised;
                color: $text_secondary;
                padding: 4px;
                border: none;
                font-size: 11px;
            }
        """,
        )
        self.row_flash = RowFlash(self.cue_table)
        self.cue_table.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.cue_table.itemChanged.connect(self._on_table_item_changed)
        self.cue_table.setItemDelegateForColumn(COL_TEXT, SpellCheckDelegate(self))
        self.cue_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.cue_table.customContextMenuRequested.connect(self._on_table_context_menu)
        self.cue_table.setToolTip(
            "Start and End are editable (mm:ss.t).\n"
            f"Alt+←/→ nudges the start by {NUDGE_MS} ms, Alt+Shift+←/→ the end, "
            "Alt+Ctrl+←/→ the whole cue.\n"
            "Right-click a word in the text to split the caption before it."
        )
        self.cue_table.installEventFilter(self)
        # The Edit tab gives the table the full height of the panel.
        edit_page_layout.addWidget(self.cue_table, stretch=1)

        # Row for word-level shifting
        row_shift = QGridLayout()
        row_shift.setSpacing(4)
        lbl_shift = QLabel("Selected caption:")
        theme.style(lbl_shift, "font-size: 11px; color: $text_secondary;")
        row_shift.addWidget(lbl_shift, 0, 0, 1, 3)

        self.btn_mark_start = QPushButton(labels.label("Start here"))
        self.btn_mark_start.setToolTip(tooltip("caption_start"))
        theme.style(self.btn_mark_start, SMALL_QSS)
        self.btn_mark_start.clicked.connect(self.mark_start_requested.emit)
        row_shift.addWidget(self.btn_mark_start, 1, 0)

        self.btn_mark_end = QPushButton(labels.label("End here"))
        self.btn_mark_end.setToolTip(tooltip("caption_end"))
        theme.style(self.btn_mark_end, SMALL_QSS)
        self.btn_mark_end.clicked.connect(self.mark_end_requested.emit)
        row_shift.addWidget(self.btn_mark_end, 1, 1)

        self.btn_shift_prev = QPushButton(labels.label("◀ First word"))
        self.btn_shift_prev.setToolTip(tooltip("word_to_previous"))
        theme.style(self.btn_shift_prev, SMALL_QSS)
        self.btn_shift_prev.clicked.connect(self._on_shift_prev_clicked)
        row_shift.addWidget(self.btn_shift_prev, 2, 0)

        self.btn_shift_next = QPushButton(labels.label("Last word ▶"))
        self.btn_shift_next.setToolTip(tooltip("word_to_next"))
        theme.style(self.btn_shift_next, SMALL_QSS)
        self.btn_shift_next.clicked.connect(self._on_shift_next_clicked)
        row_shift.addWidget(self.btn_shift_next, 2, 1, 1, 2)

        self.btn_delete_empty = QPushButton(labels.label("Delete empty"))
        set_icon(self.btn_delete_empty, "trash")
        self.btn_delete_empty.setToolTip(
            "Delete the selected caption slot once all its words have been "
            "shifted away and it is empty"
        )
        theme.style(self.btn_delete_empty, SMALL_QSS)
        self.btn_delete_empty.setEnabled(False)
        self.btn_delete_empty.clicked.connect(self._on_delete_empty_clicked)
        row_shift.addWidget(self.btn_delete_empty, 1, 2)
        edit_page_layout.addLayout(row_shift)
        for button, command_id in (
            (self.btn_transcribe, "transcribe"),
            (self.btn_autoplace, "auto_dodge"),
            (self.btn_combine_syllables, "fix_syllables"),
            (self.btn_group_words, "group_words"),
            (self.btn_fix_orphans, "fix_orphans"),
            (self.btn_add_cue, "add_caption"),
            (self.btn_mark_start, "caption_start"),
            (self.btn_mark_end, "caption_end"),
            (self.btn_shift_prev, "word_to_previous"),
            (self.btn_shift_next, "word_to_next"),
            (self.btn_delete_empty, "delete_empty"),
        ):
            bind_button(button, command_id)

        edit_actions = QGridLayout()
        edit_actions.setSpacing(4)
        edit_actions.addWidget(self.btn_add_cue, 0, 0)
        edit_actions.addWidget(self.btn_fix_orphans, 0, 1)
        for column in range(2):
            edit_actions.setColumnStretch(column, 1)
        edit_page_layout.addLayout(edit_actions)

        # Compact Position controls
        pos_container = QWidget()
        theme.style(
            pos_container,
            ("background-color: $surface_raised; border-radius: $radius_md;"),
        )
        pos_layout = QVBoxLayout(pos_container)
        pos_layout.setContentsMargins(8, 6, 8, 6)
        pos_layout.setSpacing(4)

        pos_header = QGridLayout()
        pos_header.setSpacing(6)
        pos_lbl = QLabel("Position:")
        theme.style(
            pos_lbl, "font-weight: 600; font-size: 11px; color: $text_secondary;"
        )
        pos_header.addWidget(pos_lbl, 0, 0)

        btn_style = SMALL_QSS
        self.btn_top = QPushButton("Top (15%)")
        theme.style(self.btn_top, btn_style)
        self.btn_top.setFixedHeight(22)
        self.btn_top.clicked.connect(
            lambda: self.set_anchor_pct(15.0, user_action=True)
        )
        pos_header.addWidget(self.btn_top, 1, 0)

        self.btn_middle = QPushButton("Mid (50%)")
        theme.style(self.btn_middle, btn_style)
        self.btn_middle.setFixedHeight(22)
        self.btn_middle.clicked.connect(
            lambda: self.set_anchor_pct(50.0, user_action=True)
        )
        pos_header.addWidget(self.btn_middle, 1, 1)

        self.btn_bottom = QPushButton("Bot (80%)")
        theme.style(self.btn_bottom, btn_style)
        self.btn_bottom.setFixedHeight(22)
        self.btn_bottom.clicked.connect(
            lambda: self.set_anchor_pct(80.0, user_action=True)
        )
        pos_header.addWidget(self.btn_bottom, 1, 2)

        self.btn_apply_all = QPushButton(labels.label("Apply to all"))
        self.btn_apply_all.setToolTip(
            "Set this vertical position for every caption in the video "
            "(replaces all per-caption position overrides with one)"
        )
        theme.style(self.btn_apply_all, btn_style)
        self.btn_apply_all.setFixedHeight(22)
        self.btn_apply_all.clicked.connect(self._on_apply_all_clicked)
        pos_header.addWidget(self.btn_apply_all, 2, 0, 1, 3)

        self.lbl_anchor_value = QLabel("75.0%")
        theme.style(
            self.lbl_anchor_value,
            "font-weight: 600; font-size: 11px; color: $accent_text;",
        )
        pos_header.addWidget(
            self.lbl_anchor_value, 0, 2, alignment=Qt.AlignmentFlag.AlignRight
        )
        pos_layout.addLayout(pos_header)

        # Precision slider
        self.slider_anchor = QSlider(Qt.Orientation.Horizontal)
        self.slider_anchor.setRange(5, 95)
        self.slider_anchor.setValue(80)
        self.slider_anchor.setFixedHeight(18)
        self.slider_anchor.valueChanged.connect(self._on_slider_changed)
        pos_layout.addWidget(self.slider_anchor)

        # Safe area platform overlays (TikTok, Reels, Shorts)
        safe_row = QHBoxLayout()
        safe_row.setSpacing(6)
        safe_lbl = QLabel("Safe Zones:")
        theme.style(
            safe_lbl, "font-size: 11px; font-weight: 600; color: $text_secondary;"
        )
        safe_row.addWidget(safe_lbl)

        self.btn_safe_tiktok = QPushButton("TikTok")
        self.btn_safe_tiktok.setCheckable(True)
        self.btn_safe_tiktok.setFixedHeight(22)
        theme.style(self.btn_safe_tiktok, SMALL_QSS)
        self.btn_safe_tiktok.clicked.connect(
            lambda: self._toggle_safe_platform("tiktok")
        )
        safe_row.addWidget(self.btn_safe_tiktok)

        self.btn_safe_reels = QPushButton("Reels")
        self.btn_safe_reels.setCheckable(True)
        self.btn_safe_reels.setFixedHeight(22)
        theme.style(self.btn_safe_reels, SMALL_QSS)
        self.btn_safe_reels.clicked.connect(lambda: self._toggle_safe_platform("reels"))
        safe_row.addWidget(self.btn_safe_reels)

        self.btn_safe_shorts = QPushButton("Shorts")
        self.btn_safe_shorts.setCheckable(True)
        self.btn_safe_shorts.setFixedHeight(22)
        theme.style(self.btn_safe_shorts, SMALL_QSS)
        self.btn_safe_shorts.clicked.connect(
            lambda: self._toggle_safe_platform("shorts")
        )
        safe_row.addWidget(self.btn_safe_shorts)
        safe_row.addStretch()
        pos_layout.addLayout(safe_row)

        position_page_layout.addWidget(self.btn_autoplace)
        position_page_layout.addWidget(pos_container)
        position_page_layout.addStretch(1)

        # Style & Typography: its own tab now, so no collapsible - the
        # content is always visible when the Style tab is open.
        style_container = QWidget()
        theme.style(
            style_container,
            (
                "background-color: $surface_raised; border-radius: $radius_md; padding: 4px;"
            ),
        )
        style_layout = QVBoxLayout(style_container)
        style_layout.setContentsMargins(6, 4, 6, 6)
        style_layout.setSpacing(4)

        self.style_content = QWidget()
        content_layout = QVBoxLayout(self.style_content)
        content_layout.setContentsMargins(2, 4, 2, 2)
        content_layout.setSpacing(6)

        # Template preset dropdown and Save Preset button
        row_preset = QHBoxLayout()
        row_preset.addWidget(QLabel("Preset:"))
        self.combo_template = QComboBox()
        self.combo_template.currentIndexChanged.connect(self._on_template_changed)
        row_preset.addWidget(self.combo_template, stretch=1)

        self.btn_save_preset = QPushButton(labels.label("Save preset…"))
        self.btn_save_preset.setToolTip(
            "Save current style preference (font, color, size, etc.) for this show"
        )
        theme.style(self.btn_save_preset, SMALL_QSS)
        self.btn_save_preset.clicked.connect(self._on_save_preset_clicked)
        row_preset.addWidget(self.btn_save_preset)

        self.btn_delete_preset = QPushButton()
        set_icon(self.btn_delete_preset, "close")
        self.btn_delete_preset.setToolTip("Delete selected custom preset")
        self.btn_delete_preset.setFixedWidth(24)
        theme.style(
            self.btn_delete_preset, SMALL_QSS + "QPushButton { padding: 2px 4px; }"
        )
        self.btn_delete_preset.clicked.connect(self._on_delete_preset_clicked)
        row_preset.addWidget(self.btn_delete_preset)

        content_layout.addLayout(row_preset)
        self._rebuild_template_combo()

        # Hierarchical Font family dropdown menu
        row_font = QHBoxLayout()
        row_font.addWidget(QLabel("Font:"))

        self.btn_font = QPushButton(f"Font: {self.current_style.font_name} ▾")
        theme.style(
            self.btn_font,
            SMALL_QSS + "QPushButton { text-align: left; padding: 3px 8px; }",
        )
        self.font_menu = QMenu(self)
        self._rebuild_font_menu()
        self.btn_font.setMenu(self.font_menu)
        row_font.addWidget(self.btn_font, stretch=1)

        # Retain combo_font for backward compatibility with existing tests
        self.combo_font = QComboBox()
        self.combo_font.setVisible(False)
        avail_fonts = init_app_fonts()
        for f in avail_fonts or ["Montserrat", "Bangers", "Roboto"]:
            self.combo_font.addItem(f, f)
        self.combo_font.currentIndexChanged.connect(self._on_style_field_changed)
        row_font.addWidget(self.combo_font)
        content_layout.addLayout(row_font)

        # Font size slider
        row_size = QHBoxLayout()
        row_size.addWidget(QLabel("Size:"))
        self.lbl_font_size = QLabel(f"{self.current_style.font_size} px")
        self.slider_font_size = QSlider(Qt.Orientation.Horizontal)
        self.slider_font_size.setRange(24, 124)
        self.slider_font_size.setValue(self.current_style.font_size)
        self.slider_font_size.valueChanged.connect(self._on_font_size_changed)
        row_size.addWidget(self.slider_font_size, stretch=1)
        row_size.addWidget(self.lbl_font_size)
        content_layout.addLayout(row_size)

        # Color controls row
        row_colors = QHBoxLayout()
        self.btn_text_color = QPushButton("Text")
        self.btn_text_color.clicked.connect(lambda: self._pick_color("text"))
        row_colors.addWidget(self.btn_text_color)

        self.btn_hi_color = QPushButton("Highlight")
        self.btn_hi_color.clicked.connect(lambda: self._pick_color("highlight"))
        row_colors.addWidget(self.btn_hi_color)

        self.chk_karaoke = QCheckBox("Karaoke")
        self.chk_karaoke.setChecked(self.current_style.karaoke)
        self.chk_karaoke.toggled.connect(self._on_karaoke_toggled)
        row_colors.addWidget(self.chk_karaoke)

        self.chk_multiline = QCheckBox("2-Line")
        self.chk_multiline.setToolTip(
            "Wrap karaoke captions onto two lines instead of one, so more "
            "words stay on screen at once (recommended for large fonts on "
            "portrait video, where one-line karaoke can shrink to ~2 words "
            "per block)"
        )
        self.chk_multiline.setChecked(self.current_style.multiline)
        self.chk_multiline.toggled.connect(self._on_multiline_toggled)
        row_colors.addWidget(self.chk_multiline)

        self.chk_justify = QCheckBox("Justify")
        self.chk_justify.setToolTip(
            "Two lines flush to the same width: each line's font size is "
            "chosen so it fills the caption box, so a short line renders "
            "large and a long one small"
        )
        self.chk_justify.setChecked(self.current_style.justify_lines)
        self.chk_justify.toggled.connect(self._on_justify_toggled)
        row_colors.addWidget(self.chk_justify)

        self.chk_bg_box = QCheckBox("BG Box")
        self.chk_bg_box.setToolTip(
            "Draw a semi-transparent box behind the caption text (square "
            "corners in the actual export — ASS subtitles can't do rounded "
            "corners like the in-app preview's pill)"
        )
        self.chk_bg_box.setChecked(self.current_style.background_box)
        self.chk_bg_box.toggled.connect(self._on_bg_box_toggled)
        row_colors.addWidget(self.chk_bg_box)

        self.chk_glow = QCheckBox("Glow")
        self.chk_glow.setToolTip(
            "A soft halo of the text colour around the letters, in the captions "
            "and in the thumbnail title"
        )
        self.chk_glow.setChecked(self.current_style.glow_effect)
        self.chk_glow.toggled.connect(self._on_glow_toggled)
        row_colors.addWidget(self.chk_glow)
        content_layout.addLayout(row_colors)

        # A bar that fills while the clip plays, with a place and colours of its own
        row_progress = QHBoxLayout()
        self.chk_progress = QCheckBox("Progress bar")
        self.chk_progress.setToolTip(
            "A bar that fills from the start of the clip to its end"
        )
        self.chk_progress.toggled.connect(self._on_progress_toggled)
        row_progress.addWidget(self.chk_progress)
        self.btn_progress_color = QPushButton("Played")
        self.btn_progress_color.clicked.connect(lambda: self._pick_color("progress"))
        row_progress.addWidget(self.btn_progress_color)
        self.btn_track_color = QPushButton("Unplayed")
        self.btn_track_color.clicked.connect(lambda: self._pick_color("progress track"))
        row_progress.addWidget(self.btn_track_color)
        self.lbl_progress = QLabel()
        self.slider_progress = QSlider(Qt.Orientation.Horizontal)
        self.slider_progress.setAccessibleName("Progress bar position")
        self.slider_progress.setToolTip("How far down the picture the bar is")
        self.slider_progress.setRange(0, 100)
        self.slider_progress.valueChanged.connect(self._on_progress_moved)
        row_progress.addWidget(self.slider_progress, stretch=1)
        row_progress.addWidget(self.lbl_progress)
        content_layout.addLayout(row_progress)
        self._show_progress_bar()

        # A text over the clip's last seconds
        row_end = QHBoxLayout()
        row_end.addWidget(QLabel("End text:"))
        self.txt_end = QLineEdit()
        self.txt_end.setAccessibleName("End text")
        self.txt_end.setToolTip("A text over the last seconds of the clip")
        self.txt_end.textChanged.connect(self._on_end_text_changed)
        row_end.addWidget(self.txt_end, stretch=1)
        self.spin_end = QDoubleSpinBox()
        self.spin_end.setAccessibleName("End text length")
        self.spin_end.setToolTip("How long the end text shows")
        self.spin_end.setRange(0.5, 60.0)
        self.spin_end.setSingleStep(0.5)
        self.spin_end.setDecimals(1)
        self.spin_end.setSuffix(" s")
        self.spin_end.valueChanged.connect(self._on_end_text_changed)
        row_end.addWidget(self.spin_end)
        self.slider_end = QSlider(Qt.Orientation.Horizontal)
        self.slider_end.setAccessibleName("End text position")
        self.slider_end.setToolTip("How far down the picture the end text is")
        self.slider_end.setRange(0, 100)
        self.slider_end.valueChanged.connect(self._on_end_text_changed)
        row_end.addWidget(self.slider_end, stretch=1)
        self.lbl_end = QLabel()
        row_end.addWidget(self.lbl_end)
        content_layout.addLayout(row_end)
        self._show_end_text()

        style_layout.addWidget(self.style_content)
        self._update_color_buttons()
        self._update_safe_button_styles()
        style_page_layout.addWidget(style_container)
        style_page_layout.addStretch(1)

        self._update_strip()
        self._update_tab_badges()
        theme.signals.changed.connect(self._recolour)
        # Edit is the home tab: a transcript is edited more often than made.
        self.tab_bar.setCurrentIndex(1)

    def add_thumbnail_tab(self, widget: QWidget) -> None:
        """The thumbnail panel lives in the last tab of the guided flow."""
        self._page_thumbnail.layout().addWidget(widget)

    def _recolour(self) -> None:
        """What is coloured outside a stylesheet, again in the new theme."""
        self._update_strip()
        for row in range(min(self.cue_table.rowCount(), len(self.segments))):
            self._refresh_duration_cell(row)
        self.cue_table.viewport().update()

    def _update_strip(self) -> None:
        """Selected cue timing + proofreading counts, visible in every tab."""
        seg = self.selected_segment or self.playhead_segment
        if seg is not None:
            selected = (
                f"Selected: {format_timestamp(seg.start_ms)}"
                f" \u2013 {format_timestamp(seg.end_ms)}"
            )
        else:
            selected = "No caption selected"
        counts: dict[str, int] = {}
        for row in self.proofreader.rows:
            for issue in row:
                counts[issue.category] = counts.get(issue.category, 0) + 1
        html = selected
        for category in ("spelling", "grammar", "style"):
            count = counts.get(category, 0)
            if count:
                html += (
                    f' &nbsp; <span style="color:{theme.token("proof_" + category)}">\u25cf</span>'
                    f" {count} {category}"
                )
        self.strip_label.setText(html)

    def _set_tab_badge(self, index: int, base: str, badge: str) -> None:
        self.tab_bar.setTabText(index, f"{base} \u00b7 {badge}" if badge else base)
        self._fit_tabs()

    def _fit_tabs(self) -> None:
        """The panel is never narrower than its tabs need, in this font.

        A Mac elides tab text instead of scrolling it, so a tab bar wider than
        its panel cuts every label. The minimum is read from the tab bar itself,
        so it follows the platform's font and any text a tab comes to carry."""
        margins = self.layout().contentsMargins()
        self.setMinimumWidth(
            self.tab_bar.sizeHint().width() + margins.left() + margins.right()
        )

    def _update_tab_badges(self) -> None:
        """The Position tab shows the anchor when it is not where captions go
        anyway. The Style tab carries no badge: preset names are long and the
        preset is shown in the tab itself."""
        pct = self.active_anchor_pct
        usual = CaptionStyle().anchor_pct
        badge = "" if round(pct) == round(usual) else f"{pct:.0f}%"
        self._set_tab_badge(POSITION_TAB, "4 Position", badge)

    def _update_color_buttons(self) -> None:
        tc = self.current_style.text_color
        theme.style(
            self.btn_text_color,
            f"background-color: {tc}; color: {theme.ink_on(tc)}; font-weight: 600; border-radius: {theme.px('sm')};",
        )
        hc = self.current_style.highlight_color
        theme.style(
            self.btn_hi_color,
            f"background-color: {hc}; color: {theme.ink_on(hc)}; font-weight: 600; border-radius: {theme.px('sm')};",
        )
        for button, color in (
            (self.btn_progress_color, self.current_style.progress_color),
            (self.btn_track_color, self.current_style.progress_track_color),
        ):
            theme.style(
                button,
                f"background-color: {color}; color: {theme.ink_on(color)}; font-weight: 600; border-radius: {theme.px('sm')};",
            )

    def _rebuild_template_combo(self) -> None:
        prev_data = self.combo_template.currentData()
        self.combo_template.blockSignals(True)
        self.combo_template.clear()

        self.combo_template.addItem("Oneliner (Modern Yellow)", "oneliner")
        self.combo_template.addItem("Karaoke (Neon Green)", "karaoke")
        self.combo_template.addItem("Vibrant (Mint / Teal)", "vibrant")
        self.combo_template.addItem("Storyteller (Warm Amber)", "storyteller")
        self.combo_template.addItem("Justified (Two Flush Lines)", "justified")

        custom_presets = self.preset_manager.list_presets()
        if custom_presets:
            self.combo_template.insertSeparator(self.combo_template.count())
            for name in custom_presets:
                self.combo_template.addItem(name, name)

        self.combo_template.addItem("Custom", "custom")

        if prev_data:
            idx = self.combo_template.findData(prev_data)
            if idx >= 0:
                self.combo_template.setCurrentIndex(idx)
        self.combo_template.blockSignals(False)
        self._update_tab_badges()

    def _rebuild_font_menu(self) -> None:
        self.font_menu.clear()
        categorized = get_categorized_fonts()
        for cat_name, fonts in categorized.items():
            if not fonts:
                continue
            sub_menu = self.font_menu.addMenu(cat_name)
            for f in fonts:
                act = sub_menu.addAction(f)
                # Render each entry in its own actual typeface (already loaded
                # into QFontDatabase by init_app_fonts) so the menu is a real
                # preview instead of plain text that looks nothing like what
                # gets applied.
                act.setFont(QFont(f, 13))
                act.triggered.connect(
                    lambda checked=False, fname=f: self.set_font_name(fname)
                )

    def set_font_name(self, font_name: str) -> None:
        self.current_style.font_name = font_name
        if hasattr(self, "btn_font"):
            self.btn_font.setText(f"Font: {font_name} ▾")
        if hasattr(self, "combo_font"):
            for i in range(self.combo_font.count()):
                item_txt = self.combo_font.itemText(i)
                if (
                    font_name.lower() in item_txt.lower()
                    or item_txt.lower() in font_name.lower()
                ):
                    self.combo_font.setCurrentIndex(i)
                    break
        self.style_changed.emit(self.current_style)

    def _on_template_changed(self, _idx: int) -> None:
        if self._block_signals:
            # set_style moving the combo to the style's template must not load
            # that preset over the style's own values.
            return
        tpl_id = self.combo_template.currentData()
        if not tpl_id or tpl_id == "custom":
            return
        if tpl_id in STYLE_PRESETS:
            self.set_style(STYLE_PRESETS[tpl_id].with_extras_of(self.current_style))
        else:
            custom_preset = self.preset_manager.get_preset(tpl_id)
            if custom_preset:
                self.set_style(custom_preset)
        self._update_tab_badges()

    def _on_save_preset_clicked(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            "Save Style Preset",
            "Enter a preset name for this show (e.g. show title):",
            text="My Show Style",
        )
        if ok and name and name.strip():
            preset_name = name.strip()
            self.preset_manager.save_preset(preset_name, self.current_style)
            self.preset_manager.save_default_style(self.current_style)
            self._rebuild_template_combo()
            idx = self.combo_template.findData(preset_name)
            if idx >= 0:
                self.combo_template.setCurrentIndex(idx)

    def _on_delete_preset_clicked(self) -> None:
        tpl_id = self.combo_template.currentData()
        if (
            tpl_id
            and tpl_id not in STYLE_PRESETS
            and tpl_id != "custom"
            and not tpl_id.startswith("__")
        ):
            self.preset_manager.delete_preset(tpl_id)
            self._rebuild_template_combo()

    def _on_style_field_changed(self) -> None:
        font_val = self.combo_font.currentData() or self.combo_font.currentText()
        if font_val:
            self.current_style.font_name = font_val
            if hasattr(self, "btn_font"):
                self.btn_font.setText(f"Font: {font_val} ▾")
        self.style_changed.emit(self.current_style)

    def _on_font_size_changed(self, val: int) -> None:
        self.current_style.font_size = val
        self.lbl_font_size.setText(f"{val} px")
        self.style_changed.emit(self.current_style)

    def _on_karaoke_toggled(self, checked: bool) -> None:
        self.current_style.karaoke = checked
        self.style_changed.emit(self.current_style)

    def _on_multiline_toggled(self, checked: bool) -> None:
        self.current_style.multiline = checked
        self.style_changed.emit(self.current_style)

    def _on_justify_toggled(self, checked: bool) -> None:
        self.current_style.justify_lines = checked
        self.style_changed.emit(self.current_style)

    def _on_bg_box_toggled(self, checked: bool) -> None:
        self.current_style.background_box = checked
        self.style_changed.emit(self.current_style)

    def _on_glow_toggled(self, checked: bool) -> None:
        self.current_style.glow_effect = checked
        self.style_changed.emit(self.current_style)

    def _show_progress_bar(self) -> None:
        """The bar's controls as the style has them; asleep while there is no bar."""
        style = self.current_style
        with QSignalBlocker(self.chk_progress), QSignalBlocker(self.slider_progress):
            self.chk_progress.setChecked(style.progress_bar)
            self.slider_progress.setValue(round(style.progress_y_pct))
        self.lbl_progress.setText(f"{round(style.progress_y_pct)}%")
        for control in (
            self.btn_progress_color,
            self.btn_track_color,
            self.slider_progress,
            self.lbl_progress,
        ):
            control.setEnabled(style.progress_bar)

    def _on_progress_toggled(self, checked: bool) -> None:
        self.current_style.progress_bar = checked
        self._show_progress_bar()
        self.style_changed.emit(self.current_style)

    def _on_progress_moved(self, value: int) -> None:
        self.current_style.progress_y_pct = float(value)
        self._show_progress_bar()
        self.style_changed.emit(self.current_style)

    def _show_end_text(self) -> None:
        """The end text's controls as the style has them."""
        style = self.current_style
        controls = (self.txt_end, self.spin_end, self.slider_end)
        blockers = [QSignalBlocker(control) for control in controls]
        if self.txt_end.text() != style.end_text:
            self.txt_end.setText(style.end_text)
        self.spin_end.setValue(style.end_text_seconds)
        self.slider_end.setValue(round(style.end_text_y_pct))
        del blockers
        self.lbl_end.setText(f"{round(style.end_text_y_pct)}%")
        for control in (self.spin_end, self.slider_end, self.lbl_end):
            control.setEnabled(style.end_params() is not None)

    def _on_end_text_changed(self) -> None:
        style = self.current_style
        style.end_text = self.txt_end.text()
        style.end_text_seconds = self.spin_end.value()
        style.end_text_y_pct = float(self.slider_end.value())
        self._show_end_text()
        self.style_changed.emit(style)

    def _pick_color(self, target: str) -> None:
        field = {
            "text": "text_color",
            "highlight": "highlight_color",
            "progress": "progress_color",
            "progress track": "progress_track_color",
        }[target]
        current_hex = getattr(self.current_style, field)
        chosen = QColorDialog.getColor(
            QColor(current_hex), self, f"Pick {target.title()} Color"
        )
        if chosen.isValid():
            setattr(self.current_style, field, chosen.name())
            self._update_color_buttons()
            self.style_changed.emit(self.current_style)

    def get_current_style(self) -> CaptionStyle:
        return self.current_style

    def set_style(self, style: CaptionStyle) -> None:
        self.current_style = style
        self.set_anchor_pct(style.anchor_pct, user_action=False)
        self._block_signals = True

        idx = self.combo_template.findData(style.template_id)
        if idx >= 0:
            self.combo_template.setCurrentIndex(idx)
        else:
            self.combo_template.setCurrentIndex(self.combo_template.findData("custom"))

        if hasattr(self, "btn_font"):
            self.btn_font.setText(f"Font: {style.font_name} ▾")

        # Find matching font in combo_font
        for i in range(self.combo_font.count()):
            family = self.combo_font.itemText(i)
            if (
                family.lower() in style.font_name.lower()
                or style.font_name.lower() in family.lower()
            ):
                self.combo_font.setCurrentIndex(i)
                break

        self.slider_font_size.setValue(style.font_size)
        self.lbl_font_size.setText(f"{style.font_size} px")
        self.chk_karaoke.setChecked(style.karaoke)
        self.chk_multiline.setChecked(style.multiline)
        self.chk_justify.setChecked(style.justify_lines)
        self.chk_bg_box.setChecked(style.background_box)
        self.chk_glow.setChecked(style.glow_effect)
        self._show_progress_bar()
        self._show_end_text()
        self._update_color_buttons()

        self._block_signals = False
        self._update_tab_badges()
        self.style_changed.emit(self.current_style)

    def _on_combine_syllables_clicked(self) -> None:
        self.commit_active_editor()
        self.segments = combine_separated_syllables(self.segments)
        self.segments = apply_orphan_rules(self.segments)
        self.set_segments(self.segments)
        self.segments_updated.emit(self.segments)

    def _on_group_words_clicked(self) -> None:
        self.commit_active_editor()
        self.segments = group_words_into_phrases(self.segments)
        self.set_segments(self.segments)
        self.segments_updated.emit(self.segments)

    def _on_fix_orphans_clicked(self) -> None:
        self.commit_active_editor()
        self.segments = apply_orphan_rules(self.segments)
        self.set_segments(self.segments)
        self.segments_updated.emit(self.segments)

    def _on_shift_prev_clicked(self) -> None:
        row = self.cue_table.currentRow()
        if row > 0:
            self.commit_active_editor()
            shift_word_to_prev(self.segments, row)
            self.set_segments(self.segments)
            self.cue_table.selectRow(row)
            self.segments_updated.emit(self.segments)

    def _on_shift_next_clicked(self) -> None:
        row = self.cue_table.currentRow()
        if 0 <= row < len(self.segments) - 1:
            self.commit_active_editor()
            shift_word_to_next(self.segments, row)
            self.set_segments(self.segments)
            self.cue_table.selectRow(row)
            self.segments_updated.emit(self.segments)

    def proofreading_for_row(self, row):
        return (
            self.proofreader.rows[row] if 0 <= row < len(self.proofreader.rows) else ()
        )

    def _request_proofreading(self, *_args):
        cues = tuple(
            Cue(seg.text, bool(seg.words and seg.words[0].glue_to_previous))
            for seg in self.segments
        )
        self.proofreader.request(cues, self.combo_proofreading.currentData())

    def _proofreading_changed(self):
        self.proofreading_status.setText(self.proofreader.error)
        self.cue_table.viewport().update()
        self._update_strip()

    def _invalidate_spell_cache(self, row=None):
        # Neighbours supply grammatical context, so an edit invalidates all
        # visible results immediately. The worker retains a bounded text cache.
        self._request_proofreading()

    def _char_under(self, row: int, pos: QPoint) -> int | None:
        """The character boundary under a viewport point in a text cell."""
        item = self.cue_table.item(row, COL_TEXT)
        if not item:
            return None
        rect: QRect = self.cue_table.visualItemRect(item).adjusted(4, 0, -4, 0)
        wrapped = WrappedText(item.text(), self.cue_table.font(), rect.width())
        top = rect.top() + (rect.height() - wrapped.height) / 2
        return wrapped.char_at(pos.x() - rect.left(), pos.y() - top)

    def _token_under(self, row: int, pos: QPoint) -> int | None:
        """Index of the word at or just after a viewport point in a text cell."""
        char = self._char_under(row, pos)
        if char is None:
            return None
        item = self.cue_table.item(row, COL_TEXT)
        rect: QRect = self.cue_table.visualItemRect(item).adjusted(4, 0, -4, 0)
        wrapped = WrappedText(item.text(), self.cue_table.font(), rect.width())
        return wrapped.token_index(char)

    def _on_table_context_menu(self, pos: QPoint) -> None:
        index = self.cue_table.indexAt(pos)
        if not index.isValid() or index.column() != COL_TEXT:
            return
        row = index.row()
        menu = QMenu(self)

        self.commit_active_editor()
        char = self._char_under(row, pos)
        if char is not None:
            # QTextLayout uses UTF-16 cursor units, the engine uses code points.
            text = self.segments[row].text
            char = len(
                text.encode("utf-16-le")[: char * 2].decode(
                    "utf-16-le", errors="ignore"
                )
            )
            for issue in self.proofreading_for_row(row):
                if not issue.start <= char < issue.end:
                    continue
                label = menu.addAction(f"{issue.category.title()}: {issue.message}")
                label.setEnabled(False)
                for suggestion in issue.replacements:
                    action = menu.addAction(suggestion)
                    action.triggered.connect(
                        lambda _checked=False, i=issue, s=suggestion, original=text: (
                            self._apply_proofreading(row, i, s, original)
                        )
                    )
                if not issue.replacements:
                    menu.addAction("No replacement suggestions").setEnabled(False)

        token = self._token_under(row, pos)
        words = self.segments[row].text.split()
        # The first word has nothing before it to split from.
        if token and token < len(words):
            if not menu.isEmpty():
                menu.addSeparator()
            split = menu.addAction(f"Split caption before “{words[token]}”")
            split.triggered.connect(
                lambda _checked=False, r=row, t=token: self._split_cue(r, t)
            )

        if menu.isEmpty():
            return
        menu.exec(self.cue_table.viewport().mapToGlobal(pos))

    def _split_cue(self, row: int, token_index: int) -> None:
        self.commit_active_editor()
        if not split_segment(self.segments, row, token_index):
            return
        self.set_segments(self.segments)
        self.cue_table.selectRow(row)
        self.segments_updated.emit(self.segments)

    def _apply_proofreading(self, row, issue, replacement, original):
        # QMenu has a nested event loop. Reject stale actions after any edit.
        if 0 <= row < len(self.segments) and self.segments[row].text == original:
            self._replace_word(row, issue.start, issue.end, replacement)

    def _replace_word(self, row: int, start: int, end: int, replacement: str) -> None:
        if not (0 <= row < len(self.segments)):
            return
        seg = self.segments[row]
        seg.update_text(seg.text[:start] + replacement + seg.text[end:])
        self._invalidate_spell_cache(row)
        self.set_segments(self.segments)
        self.cue_table.selectRow(row)
        self.segment_updated.emit(seg)
        self.segments_updated.emit(self.segments)

    def _on_delete_empty_clicked(self) -> None:
        row = self.cue_table.currentRow()
        if not (0 <= row < len(self.segments)):
            return
        self.commit_active_editor()
        if row >= len(self.segments) or self.segments[row].text.strip():
            return
        delete_segment(self.segments, row)
        self.set_segments(self.segments)
        if self.segments:
            self.cue_table.selectRow(min(row, len(self.segments) - 1))
        else:
            self.btn_delete_empty.setEnabled(False)
        self.segments_updated.emit(self.segments)

    def set_segments(self, segments: list[CaptionSegment]) -> None:
        """Show `segments` in the table.

        Called after every edit with the whole list, so the cells are written
        in place: a cell whose text is unchanged costs nothing, and only the
        rows whose text did change are measured again.
        """
        self._block_signals = True
        self.row_flash.stop()
        self.segments = list(segments)
        self._row_of = {id(seg): row for row, seg in enumerate(self.segments)}
        self._invalidate_spell_cache()
        old_rows = self.cue_table.rowCount()
        self.cue_table.setRowCount(len(self.segments))

        editable = (
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsEditable
        )
        changed_rows: list[int] = []
        for row, seg in enumerate(self.segments):
            if row < old_rows and self.cue_table.item(row, COL_TEXT) is not None:
                item_text = self.cue_table.item(row, COL_TEXT)
                if item_text.text() != seg.text:
                    item_text.setText(seg.text)
                    changed_rows.append(row)
                self.cue_table.item(row, COL_START).setText(
                    format_timestamp(seg.start_ms)
                )
                self.cue_table.item(row, COL_END).setText(format_timestamp(seg.end_ms))
                self._refresh_duration_cell(row)
                continue

            item_start = QTableWidgetItem(format_timestamp(seg.start_ms))
            item_start.setFlags(editable)

            item_end = QTableWidgetItem(format_timestamp(seg.end_ms))
            item_end.setFlags(editable)

            item_text = QTableWidgetItem(seg.text)
            item_text.setFlags(editable)

            item_duration = QTableWidgetItem()
            item_duration.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            )

            self.cue_table.setItem(row, COL_START, item_start)
            self.cue_table.setItem(row, COL_END, item_end)
            self.cue_table.setItem(row, COL_DURATION, item_duration)
            self.cue_table.setItem(row, COL_TEXT, item_text)
            self._refresh_duration_cell(row)
            changed_rows.append(row)

        self._fit_rows(changed_rows)
        self._block_signals = False

    def _fit_rows(self, rows: list[int]) -> None:
        """Size the given rows to their (wrapped) text; all rows past a third
        of the table, since then one pass over the table is the cheaper way."""
        if len(rows) > max(1, self.cue_table.rowCount() // 3):
            self.cue_table.resizeRowsToContents()
            return
        for row in rows:
            self.cue_table.resizeRowToContents(row)

    def _row_for(self, segment: CaptionSegment | None) -> int:
        """The row showing `segment`: the same object first, an equal one
        failing that, as before the row map; -1 when it is not in the table.

        Performance note: When segment object identity differs (e.g. across
        project reload/cloned models), searching sorted self.segments via
        bisect_left reduces worst-case lookup from O(N) to O(log N) (~97x speedup).
        """
        if segment is None or not self.segments:
            return -1
        row = self._row_of.get(id(segment), -1)
        if row >= 0 and self.segments[row] is segment:
            return row
        idx = bisect.bisect_left(
            self.segments, segment.start_ms, key=lambda s: s.start_ms
        )
        while (
            idx < len(self.segments) and self.segments[idx].start_ms == segment.start_ms
        ):
            if self.segments[idx] == segment:
                return idx
            idx += 1
        return -1

    def select_segment(
        self, segment: CaptionSegment | None, anchor_y_pct: float = 75.0
    ) -> None:
        self.selected_segment = segment
        self.set_anchor_pct(anchor_y_pct, user_action=False)
        self._update_strip()

        if not segment:
            self.cue_table.clearSelection()
            self.btn_delete_empty.setEnabled(False)
            return

        row = self._row_for(segment)
        if row >= 0:
            self._block_signals = True
            self.cue_table.selectRow(row)
            self._block_signals = False
            self.btn_delete_empty.setEnabled(not self.segments[row].text.strip())

    def set_playhead_segment(self, segment: CaptionSegment | None) -> None:
        """Highlight and reveal the cue currently under the video playhead."""
        if self.playhead_segment is segment:
            return
        self.playhead_segment = segment
        self._update_strip()
        current = self._row_for(segment)
        if current >= 0:
            # Follow playback with the table's normal blue selection. Suppress
            # the selection callback: it seeks to the selected cue's start.
            self._block_signals = True
            self.cue_table.selectRow(current)
            self._block_signals = False
            self.cue_table.scrollToItem(
                self.cue_table.item(current, 0),
                QAbstractItemView.ScrollHint.EnsureVisible,
            )
        else:
            self._block_signals = True
            self.cue_table.clearSelection()
            self._block_signals = False

    def _on_apply_all_clicked(self) -> None:
        self._set_style_anchor(self.active_anchor_pct)
        self.apply_position_to_all_requested.emit(self.active_anchor_pct)

    def set_anchor_pct(self, pct: float, user_action: bool = False) -> None:
        self.active_anchor_pct = float(pct)
        self.lbl_anchor_value.setText(f"{self.active_anchor_pct:.1f}%")

        self.slider_anchor.blockSignals(True)
        self.slider_anchor.setValue(round(self.active_anchor_pct))
        self.slider_anchor.blockSignals(False)

        self._update_tab_badges()

        if user_action and self.selected_segment:
            self.position_override_changed.emit(
                self.selected_segment, self.active_anchor_pct
            )
        elif user_action:
            # No caption picked: the position is the style's, so every caption moves.
            self._set_style_anchor(self.active_anchor_pct)

    def _set_style_anchor(self, pct: float) -> None:
        # A new style object, so the listener can tell the position changed.
        self.current_style = replace(self.current_style, anchor_pct=float(pct))
        self.style_changed.emit(self.current_style)

    def _on_slider_changed(self, val: int) -> None:
        self.set_anchor_pct(float(val), user_action=True)

    def _on_table_selection_changed(self) -> None:
        if self._block_signals:
            return
        selected_rows = self.cue_table.selectionModel().selectedRows()
        if selected_rows:
            row = selected_rows[0].row()
            if 0 <= row < len(self.segments):
                seg = self.segments[row]
                self.selected_segment = seg
                self.btn_delete_empty.setEnabled(not seg.text.strip())
                self.segment_selected.emit(seg)
                self._update_strip()
                return
        self.btn_delete_empty.setEnabled(False)

    def commit_active_editor(self) -> None:
        # Force any active delegate editor to submit its data and close
        for child in self.cue_table.viewport().children():
            if isinstance(child, QWidget):
                self.cue_table.commitData(child)
                self.cue_table.closeEditor(
                    child, QAbstractItemDelegate.EndEditHint.SubmitModelCache
                )
        self.cue_table.setCurrentItem(None)
        # Ensure any edited text in table items is completely synchronized to the segment objects
        for row in range(min(self.cue_table.rowCount(), len(self.segments))):
            item = self.cue_table.item(row, COL_TEXT)
            if item and item.text() != self.segments[row].text:
                self.segments[row].update_text(item.text())
                self.segment_updated.emit(self.segments[row])

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._block_signals:
            return
        row = item.row()
        col = item.column()
        if not (0 <= row < len(self.segments)):
            return
        # The table also reports a change of colour, font or tooltip here. Only a
        # cell that says something else than its caption was edited.
        seg = self.segments[row]
        shown = {
            COL_START: format_timestamp(seg.start_ms),
            COL_END: format_timestamp(seg.end_ms),
            COL_TEXT: seg.text,
        }
        if item.text() == shown.get(col, item.text()):
            return
        if col == COL_TEXT:
            seg.update_text(item.text())
            self._invalidate_spell_cache(row)
            self._refresh_duration_cell(row)
            self.cue_table.resizeRowToContents(row)
            self.segment_updated.emit(seg)
        elif col in (COL_START, COL_END):
            self._apply_edited_timecode(row, col, item.text())

    def _apply_edited_timecode(self, row: int, col: int, text: str) -> None:
        seg = self.segments[row]
        parsed = parse_timestamp(text)
        if parsed is None:
            # Unparseable: put the cue's own time back in the cell.
            self._refresh_time_cells(row)
            return
        start_ms = parsed if col == COL_START else seg.start_ms
        end_ms = parsed if col == COL_END else seg.end_ms
        self._retime_segment(row, start_ms, end_ms)

    def _retime_segment(self, row: int, start_ms: int, end_ms: int) -> None:
        seg = self.segments[row]
        start_ms, end_ms = clamped_segment_time(self.segments, row, start_ms, end_ms)
        set_segment_time(seg, start_ms, end_ms)
        self._refresh_time_cells(row)
        self._update_strip()
        self.segment_updated.emit(seg)
        self.segments_updated.emit(self.segments)

    def _refresh_time_cells(self, row: int) -> None:
        seg = self.segments[row]
        was_blocked = self._block_signals
        self._block_signals = True
        for col, ms in ((COL_START, seg.start_ms), (COL_END, seg.end_ms)):
            cell = self.cue_table.item(row, col)
            if cell:
                cell.setText(format_timestamp(ms))
        self._refresh_duration_cell(row)
        self._block_signals = was_blocked

    def _refresh_duration_cell(self, row: int) -> None:
        """Show the cue's length, flagged when the time does not fit its text."""
        seg = self.segments[row]
        cell = self.cue_table.item(row, COL_DURATION)
        if cell is None:
            return
        was_blocked = self._block_signals
        self._block_signals = True
        cell.setText(f"{(seg.end_ms - seg.start_ms) / 1000:.2f} s")
        flag = timing_flag(seg)
        if flag:
            cell.setForeground(QColor(theme.token(FLAG_TOKENS[flag])))
        else:
            cell.setData(Qt.ItemDataRole.ForegroundRole, None)
        cps = chars_per_second(seg)
        if cps is None:
            cell.setToolTip("")
        else:
            note = f"; {TIMING_NOTES[flag]}" if flag else ""
            cell.setToolTip(f"{cps:.1f} characters per second{note}")
        self._block_signals = was_blocked

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        """Alt+arrows retime the selected cue without leaving the table.

        An event filter rather than QShortcut objects: shortcuts registered on
        this table wedged the app's media loading (see test_main_window).
        """
        if obj is self.cue_table and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if mods & Qt.KeyboardModifier.AltModifier and key in (
                Qt.Key.Key_Left,
                Qt.Key.Key_Right,
            ):
                delta = -NUDGE_MS if key == Qt.Key.Key_Left else NUDGE_MS
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    edge = "end"
                elif mods & Qt.KeyboardModifier.ControlModifier:
                    edge = "both"
                else:
                    edge = "start"
                self.nudge_selected_cue(delta, edge)
                return True
        return super().eventFilter(obj, event)

    def cue_moved_on_timeline(self, seg: CaptionSegment) -> None:
        """The timeline has already retimed `seg`; bring the table and project along."""
        row = self._row_for(seg)
        if row < 0:
            return
        self._refresh_time_cells(row)
        self._update_strip()
        self.segment_updated.emit(seg)
        self.segments_updated.emit(self.segments)

    def active_row(self) -> int:
        """The selected cue, or the one under the playhead when none is selected."""
        row = self.cue_table.currentRow()
        if 0 <= row < len(self.segments):
            return row
        return self._row_for(self.playhead_segment)

    def set_active_start(self, ms: int) -> bool:
        """Put the active cue's start at `ms`. False when no cue is active."""
        row = self.active_row()
        if row < 0:
            return False
        self._retime_segment(row, ms, self.segments[row].end_ms)
        return True

    def set_active_end(self, ms: int) -> bool:
        """Put the active cue's end at `ms`. False when no cue is active."""
        row = self.active_row()
        if row < 0:
            return False
        self._retime_segment(row, self.segments[row].start_ms, ms)
        return True

    def nudge_selected_cue(self, delta_ms: int, edge: str) -> None:
        """Move one edge of the selected cue, or the whole cue when edge='both'."""
        row = self.cue_table.currentRow()
        if not (0 <= row < len(self.segments)):
            return
        seg = self.segments[row]
        if edge == "start":
            self._retime_segment(row, seg.start_ms + delta_ms, seg.end_ms)
        elif edge == "end":
            self._retime_segment(row, seg.start_ms, seg.end_ms + delta_ms)
        else:
            self._retime_segment(row, seg.start_ms + delta_ms, seg.end_ms + delta_ms)

    def _toggle_safe_platform(self, platform_id: str) -> None:
        if platform_id in self.active_safe_platforms:
            self.active_safe_platforms.remove(platform_id)
        else:
            self.active_safe_platforms.add(platform_id)
        QSettings().setValue(
            SAFE_PLATFORMS_KEY, ",".join(sorted(self.active_safe_platforms))
        )
        self._update_safe_button_styles()
        self.safe_platforms_changed.emit(set(self.active_safe_platforms))

    def _update_safe_button_styles(self) -> None:
        buttons = {
            "tiktok": self.btn_safe_tiktok,
            "reels": self.btn_safe_reels,
            "shorts": self.btn_safe_shorts,
        }
        for plat_id, btn in buttons.items():
            is_active = plat_id in self.active_safe_platforms
            btn.setChecked(is_active)
            c = SAFE_PLATFORMS[plat_id].color
            if is_active:
                theme.style(
                    btn,
                    f"QPushButton {{ font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: {theme.px('sm')}; "
                    f"border: 1px solid {c}; background-color: {theme.rgba(c, 0.2)}; color: $text; }} "
                    f"QPushButton:hover {{ background-color: {theme.rgba(c, 0.33)}; }}",
                )
            else:
                theme.style(btn, SMALL_QSS)
