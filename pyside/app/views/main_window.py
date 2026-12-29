import base64
import bisect
import hashlib
import json
import os
import subprocess
import threading
from collections import deque
from dataclasses import replace
from pathlib import Path


from PySide6.QtCore import QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QGuiApplication,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QButtonGroup,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QToolButton,
    QPushButton,
    QSplitter,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from app.models.changes import changed_rows, describe
from app.models.history import History
from app.models import transcript
from app.models.captions import CaptionsFile, UnreadableCaptions
from app.core_client import CoreClient
from app.models.captions import (
    Clip,
    DEFAULT_MAX_CAPTION_WORDS,
    CaptionSegment,
    CaptionStyle,
    ProjectState,
    apply_orphan_rules,
    chunk_long_segments,
    combine_separated_syllables,
)
from app.portal_client import Portal, PortalError
from app.services import (
    media,
    render_settings,
    transcribe_range,
    updates,
    whatsnew,
)
from app.services.frame_rate import FrameRateProbe
from app.services.broll import pipeline as broll_pipeline
from app.services.broll import reel as broll_reel
from app.services.broll import suggest as broll_suggest
from app.services.broll.picks import Picks as BrollPicks
from app.views.broll_dialog import BrollDialog
from app.views.portal_dialog import PublishDialog, portal_from_settings
from app.models.review import (
    ReviewMismatch,
    WrongPassword,
    apply_review,
    is_locked,
    lock_file,
    new_review_password,
    review_export_dict,
    unlock_file,
)
from app.views.caption_panel import POSITION_TAB, CaptionPanelWidget, format_timestamp
from app import labels
from app.shortcuts import COMMANDS, bind_button, tooltip
from app import theme
from app.views.command_palette import CommandPalette, action_rows
from app.views.settings_window import SettingsWindow
from app.services import vision_frames
from app.views.thumbnail_panel import ThumbnailPanel
from app.views.tile_buttons import (
    CHECK_STYLE,
    ROW_HEIGHT,
    SMALL_QSS,
    dense_tile,
    segments,
)
from app.views.clip_tabs import ClipTabs
from app.views.flow_layout import FlowLayout
from app.views.timeline import TimelineScroll, VisualTimelineWidget
from app.views.toast import Toast
from app.views.video_canvas import SAFE_PLATFORMS
from app.views.whats_new_dialog import WhatsNewDialog
from app.views.video_player import VideoPlayerWidget


# What the export format dropdown offers, and the aspect each one asks the
# renderer for. "Source" keeps the video's own frame.
EXPORT_FORMATS: list[tuple[str, str]] = [
    ("Export: Source", "source"),
    ("Export: 9:16 Portrait", "9:16"),
    ("Export: 16:9 Landscape", "16:9"),
    ("Export: 1:1 Square", "1:1"),
    ("Export: 4:5 Vertical", "4:5"),
]

# What to do with the part of the source that does not fit an export shape it
# does not share: letterbox it (fit), or cut its edges off centred (fill),
# from the start (top/left) or from the end (bottom/right). Offered only when
# the export's aspect differs from the source's; the choice is kept.
CROP_MODES: list[tuple[str, str]] = [
    ("Fit: whole frame, black bars", "fit"),
    ("Crop: fill the frame, cut the edges", "fill"),
    ("Crop from the start (top/left)", "start"),
    ("Crop from the end (bottom/right)", "end"),
]
# The same choices as the Output tile names them.
CROP_SUMMARY = {
    "fit": "Fit with black bars",
    "fill": "Crop",
    "start": "Crop from start",
    "end": "Crop from end",
}
CROP_MODE_KEY = "render/crop_mode"
PANEL_FIELD_WIDTH = 256  # the longest choice, a crop, fits
PANEL_LABEL_WIDTH = 128  # Selkeä, Forms: the label column of a panel
# Shapes closer than this are the same shape: nothing to crop or letterbox.
ASPECT_TOLERANCE = 0.01

# Proof copy next to the full-size render: label, short side in pixels (0 = none).
PROOF_COPIES = [
    ("No proof copy", 0),
    ("+ 720p proof", 720),
    ("+ 540p proof", 540),
]

# An audio-only episode opens too: it is transcribed and fed to the B-roll reel.
OPEN_FILES = (
    "Video and Audio (*.mp4 *.mov *.mkv *.avi *.webm *.wmv *.m4v *.ts "
    "*.m4a *.mp3 *.wav *.aac *.flac *.ogg);;All Files (*)"
)

# A new clip starts at the playhead and has this length until someone marks it.
NEW_CLIP_MS = 60_000
MIN_NEW_CLIP_MS = 5_000

# Where the review page (review/ in this repo) is published by GitHub Pages.
REVIEW_PAGE_URL = "https://ollisulopuisto.github.io/pycapslap/"

# How many rendered cues to keep. Each is a full-frame ARGB pixmap, so this
# is a memory budget, not a hit-rate tuning knob.
LAYER_CACHE_SIZE = 24

# Renders allowed in flight at once. Each is two ffmpeg processes.
MAX_LAYER_RENDERS = 3


# Dark combo boxes to match the buttons; without this the text is white on white.
def combo_style() -> str:
    """The combo box stylesheet template (apply it with theme.style)."""
    return (
        "QComboBox { background-color: $surface_raised; color: $text; font-size: 11px; "
        "font-weight: 500; border: 1px solid $border; border-radius: $radius_sm; "
        "padding: 2px 8px; }"
        "QComboBox:hover { background-color: $surface_hover; border-color: $border_strong; }"
        "QComboBox::drop-down { border: none; width: 18px; }"
        "QComboBox::down-arrow { image: url($chevron_url); width: 12px; height: 12px; }"
        "QComboBox QAbstractItemView { background-color: $surface_raised; color: $text; "
        "selection-background-color: $accent_subtle; selection-color: $accent_text; }"
    )


class MainWindow(QMainWindow):
    # Core replies arrive on the core client's reader thread. They reach the GUI
    # through this signal, queued onto the window's thread. QTimer.singleShot called
    # from that thread makes a timer object there and hands it to the GUI thread's
    # timer list, and the macOS test run crashed inside that list
    # (QTimerInfoList::activateTimers) with such timers pending.
    _gui_call = Signal(object)

    def __init__(
        self, core_client: CoreClient | None = None, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self.setWindowTitle("Tekstitys — High-Performance Native Video Captions")
        # Most video is vertical, so the window opens tall: the 9:16 preview
        # gets the height and the sidebar sits beside it.
        screen = QGuiApplication.primaryScreen()
        height = min(900, screen.availableGeometry().height() - 60) if screen else 900
        # Wide enough that the sidebar keeps its 3:2 share (the preview column
        # cannot shrink below about 372 px, see the splitter below).
        self.resize(1060, height)
        self.setMinimumSize(720, 640)
        self.setAcceptDrops(True)

        self.core = core_client or CoreClient(parent=self)
        # Set by closeEvent; work finishing after that is not shown (see _in_gui).
        self._closed = False
        self._frame_rate_probe = FrameRateProbe(self)
        self._frame_rate_probe.ready.connect(self._apply_frame_rate)
        self._gui_call.connect(self._run_gui_call, Qt.ConnectionType.QueuedConnection)
        self.project = ProjectState()
        self._histories: dict[str, History] = {}
        self._history_loading = True
        self._history_restoring = False
        self._broll_cancel = None

        self._seek_latencies: deque[float] = deque(maxlen=10)

        # Caption layout as the renderer computes it, so the preview draws the
        # same blocks the burn will. Refreshed off a timer because every
        # keystroke in the cue table would otherwise hit the core.
        self._preview_cues: list[dict] = []
        # Precomputed start timestamps for O(log N) binary search lookups during playback.
        self._preview_cue_starts: list[int] = []
        # The password the last review went out with; opens the reply without asking.
        self._review_password = ""
        # The newest render's files, the default to publish to the portal.
        self._last_render: dict = {}
        # libass's own rendering of each cue, keyed by the cue's start. The
        # editor draws these instead of painting text itself, so what is on
        # screen is literally what the burn produces. Thrown away whenever
        # anything that feeds the ASS document changes.
        self._layer_cache: dict[int, QPixmap] = {}
        self._layer_pending: set[int] = set()
        # Renders the core is actually working on, stale epochs included: an
        # invalidation forgets their keys, not the ffmpeg processes behind them.
        self._layer_in_flight = 0
        self._layer_epoch = 0
        self._layer_wanted: dict | None = None
        self._layer_queue: list[dict] = []
        self._prefetched_block: tuple[int, int] | None = None
        # The canvas the renderer last laid the captions out on — the export
        # canvas, which is the source frame only when the two agree.
        self._canvas_size: tuple[int, int] | None = None
        # Scrubbing crosses a cue every few pixels; rendering each one it
        # passes over would keep two ffmpeg processes busy per cue for
        # nothing. Only the cue the user comes to rest on gets rendered.
        self._layer_timer = QTimer(self)
        self._layer_timer.setSingleShot(True)
        self._layer_timer.setInterval(150)
        self._layer_timer.timeout.connect(self._render_wanted_layer)
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.setInterval(120)
        self._layout_timer.timeout.connect(self._request_preview_layout)

        self._setup_ui()
        self._setup_connections()
        self._setup_dark_theme()
        self._setup_perf_timer()
        self._apply_bug()
        self._history_loading = False
        self._record_history()

    def _trim_to_keep(self) -> tuple[int | None, int | None]:
        """The trim for the history. The whole video has none, so a step made before
        the video's length was known fits it afterwards too."""
        line = self.timeline
        if not line.duration_ms:
            return self.project.trim_start_ms, self.project.trim_end_ms
        if line.trim_start_ms <= 0 and line.trim_end_ms >= line.duration_ms:
            return None, None
        return line.trim_start_ms, line.trim_end_ms

    def _snapshot(self) -> dict:
        trim_start_ms, trim_end_ms = self._trim_to_keep()
        # Loading a caption without word times gives it some. Do so here too, or
        # going back to a step would look like a new edit.
        segments = []
        for segment in self.project.segments:
            if segment.text and not segment.words:
                segment = replace(segment)
                segment.update_text(segment.text)
            segments.append(segment)
        return CaptionsFile(
            segments=segments,
            position_overrides=self.project.position_overrides,
            style=self.project.style,
            trim_start_ms=trim_start_ms,
            trim_end_ms=trim_end_ms,
            thumbnail=self.project.thumbnail,
            clips=self.project.clips,
            active_clip=self.project.active_clip,
        ).to_dict()

    def _history_key(self) -> str:
        return self.project.video_path or ""

    def _record_history(self) -> None:
        if self._history_loading or self._history_restoring:
            return
        # Showing a step does this too. Without it here, going back to one that has
        # no position would look like a new edit, and Redo would lose its way.
        self.project.ensure_position()
        value = self._snapshot()
        key = self._history_key()
        if key not in self._histories:
            self._histories[key] = History(value)
        else:
            self._histories[key].record(value)

    def _restore_history(self, value: dict | None) -> None:
        if value is None:
            return
        self._history_restoring = True
        try:
            saved = CaptionsFile.from_dict(value)
            self.project.segments = saved.segments
            self.project.position_overrides = saved.position_overrides
            self.project.style = saved.style
            self.project.thumbnail = saved.thumbnail
            self.project.trim_start_ms = saved.trim_start_ms
            self.project.trim_end_ms = saved.trim_end_ms
            self.project.clips = saved.clips
            self.project.active_clip = saved.active_clip
            self.set_caption_segments(saved.segments)
            self.caption_panel.set_style(saved.style)
            self.player.canvas.set_style(saved.style)
            self._show_trim()
            self._show_clips()
            self._restore_thumbnail()
            self.project.is_dirty = True
            self.schedule_preview_layout()
            self._on_position_changed(self.player.media_player.position())
        finally:
            self._history_restoring = False

    def _undo_project(self) -> None:
        self._step_in_history(back=True)

    def _redo_project(self) -> None:
        self._step_in_history(back=False)

    def _step_in_history(self, *, back: bool) -> None:
        """Undo or redo, say what that did, and show it on the captions."""
        self.caption_panel.commit_active_editor()
        self._record_history()
        history = self._histories[self._history_key()]
        left = history.nodes[history.current].value
        shown = history.undo() if back else history.redo()
        if shown is None:
            return
        self._restore_history(shown)
        if back:
            text = f"Undid: {describe(shown, left)}"
            way_back = ("Redo", self._redo_project)
        else:
            text = f"Redid: {describe(left, shown)}"
            way_back = ("Undo", self._undo_project)
        self.toast.say(text, action=way_back)
        self.caption_panel.row_flash.flash(
            changed_rows(shown, left), still=self.player.is_playing()
        )

    def _show_history_branches(self) -> None:
        self.caption_panel.commit_active_editor()
        self._record_history()
        history = self._histories[self._history_key()]
        tips = history.tips()
        labels = [f"Branch ending at edit {i}" for i in tips]
        label, accepted = QInputDialog.getItem(
            self,
            "Session branches",
            "Restore a branch tip:",
            labels,
            0,
            False,
        )
        if accepted and label in labels:
            self._restore_history(history.select(tips[labels.index(label)]))

    def _confirm_unsaved(self) -> bool:
        self.caption_panel.commit_active_editor()
        self._save_trim_points_to_project()
        if not self.project.is_dirty:
            return True
        choice = QMessageBox.question(
            self,
            "Unsaved captions",
            "Save this project's changes before continuing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if choice == QMessageBox.StandardButton.Discard:
            return True
        if choice == QMessageBox.StandardButton.Save:
            return self._on_save_requested()
        return False

    def _on_trim_changed(self, *_args) -> None:
        if not self._history_loading and not self._history_restoring:
            self._save_trim_points_to_project()
            self.project.is_dirty = True
            self._record_history()
            self._show_clips()

    def _show_trim(self) -> None:
        """The project's trim on the timeline and in the player."""
        start, end = self.project.trim_start_ms, self.project.trim_end_ms
        if start is None or end is None:
            self.timeline.reset_trim_range()
        else:
            self.timeline.set_trim_range(start, end)
        self._sync_play_range()

    def _show_clips(self) -> None:
        """The tabs as the project has the clips."""
        names = [clip.name for clip in self.project.clips]
        if not names:
            whole = self._trim_to_keep() == (None, None)
            names = ["Whole video" if whole else "Clip 1"]
        self.clip_tabs.show_clips(names, self.project.active_clip)
        self.render_all_btn.setVisible(len(names) > 1)

    def _change_clips(self, change) -> None:
        """Run `change` on the project's clips, then show where that leads."""
        self.caption_panel.commit_active_editor()
        self._keep_trim()
        change()
        self._show_trim()
        self._show_clips()
        self._record_history()

    def _go_to_clip(self) -> None:
        start, end = self._trim_to_keep()
        if start is None or end is None:
            self.timeline_scroll.fit()
            return
        self.timeline_scroll.show_range(start, end)
        self.player.seek_to_ms(start)

    def _keep_trim(self) -> None:
        self.project.trim_start_ms, self.project.trim_end_ms = self._trim_to_keep()

    def _on_clip_chosen(self, index: int) -> None:
        if not self.project.clips or index == self.project.active_clip:
            return
        self._change_clips(lambda: self.project.select_clip(index))
        self._go_to_clip()

    def _on_next_clip(self) -> None:
        count = len(self.project.clips)
        if count > 1:
            self._on_clip_chosen((self.project.active_clip + 1) % count)

    def _on_new_clip(self) -> None:
        duration = self.timeline.duration_ms
        if not duration:
            self._say_what_is_missing()
            return
        # Never too short to see: at the very end the clip begins before the playhead.
        start = min(
            self.player.media_player.position(), max(0, duration - MIN_NEW_CLIP_MS)
        )
        end = min(duration, start + NEW_CLIP_MS)
        self._change_clips(lambda: self.project.add_clip(start, end))
        self.project.is_dirty = True
        self.timeline_scroll.show_range(start, end)
        self.status.showMessage("New clip. I and O set where it starts and ends.", 5000)

    def _on_rename_clip(self) -> None:
        if not self.project.clips:
            self._say_there_are_no_clips()
            return
        index = self.project.active_clip
        old = self.project.clips[index].name
        name, accepted = QInputDialog.getText(
            self,
            labels.label("Rename clip"),
            "Name, also in the file's name:",
            text=old,
        )
        name = name.strip()
        if not accepted or not name or name == old:
            return
        if name in [clip.name for clip in self.project.clips]:
            self.toast.say(f"There is a clip named {name} already.")
            return
        self._change_clips(lambda: self.project.rename_clip(index, name))
        self.project.is_dirty = True

    def _on_remove_clip(self) -> None:
        if not self.project.clips:
            self._say_there_are_no_clips()
            return
        index = self.project.active_clip
        name = self.project.clips[index].name
        self._change_clips(lambda: self.project.remove_clip(index))
        self.project.is_dirty = True
        self.toast.say(f"Removed {name}.", action=("Undo", self._undo_project))

    def _say_there_are_no_clips(self) -> None:
        self.toast.say(
            "No clips are marked yet.", action=("New clip", self._on_new_clip)
        )

    def _setup_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        # The controls have a level of their own; the content (the picture, the
        # caption table, the timeline) lies on another.
        central.setObjectName("controls")
        theme.style(central, "QWidget#controls { background-color: $surface_raised; }")
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(8)

        # Splitter between Player/Timeline (Left) and Inspector/Captions (Right)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Column: Action Bar, Video Player + Overlay, Visual Timeline
        left_widget = QWidget()
        left_col = QVBoxLayout(left_widget)
        left_col.setContentsMargins(4, 4, 4, 4)
        left_col.setSpacing(8)

        # Top Action Bar: one compact row of tiles that wraps onto further
        # rows only when the column is too narrow (a vertical video beside a
        # 9:16 preview). A wide window must not spread the buttons apart.
        action_bar = FlowLayout(spacing=4)
        self.action_bar = action_bar
        self.open_btn = dense_tile("Open", "folder", tooltip("open_video"))
        self.open_btn.clicked.connect(self.open_file_dialog)
        action_bar.addWidget(self.open_btn)

        self.save_btn = dense_tile(
            "Save",
            "save",
            tooltip("save_project"),
        )
        self.save_btn.clicked.connect(self._on_save_requested)
        self.save_btn.setEnabled(False)
        action_bar.addWidget(self.save_btn)

        # Client review: send the captions to a client's browser, take the fixes back
        self.review_btn = dense_tile(
            "Review",
            "people",
            "Send captions to a client to check and correct on the review page, "
            "then import what they send back",
        )
        # Filled in _build_menus: the File menu has the same actions.
        review_menu = QMenu(self.review_btn)
        self.review_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.review_btn.setMenu(review_menu)
        self.review_btn.setEnabled(False)
        action_bar.addWidget(self.review_btn)

        # B-roll: Creative Commons pictures and footage over the audio, credited
        self.broll_btn = dense_tile(
            "B-roll",
            "film",
            "Find Creative Commons pictures and footage for the episode, pick "
            "what fits and build a reel with credits",
        )
        self.broll_btn.clicked.connect(self._on_broll)
        self.broll_btn.setEnabled(False)
        action_bar.addWidget(self.broll_btn)

        # The export format belongs here, not in a dialog at render time: it
        # decides the canvas the captions are laid out on, so the preview
        # cannot be honest about anything until it knows which one it is.
        self.format_combo = QComboBox()
        for label, value in EXPORT_FORMATS:
            self.format_combo.addItem(label, value)
        self.format_combo.setToolTip(
            "Aspect ratio of the exported video. The preview shows this frame."
        )
        self.format_combo.currentIndexChanged.connect(self._on_export_format_changed)
        theme.style(self.format_combo, combo_style())
        self.format_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.format_combo.setMinimumContentsLength(9)
        self.format_combo.setFixedHeight(ROW_HEIGHT)
        self.format_combo.currentIndexChanged.connect(
            lambda _i: self._update_output_summary()
        )

        # Crop or letterbox, when the export changes the shape of the source.
        # Hidden otherwise, so the row takes no room.
        self.crop_combo = QComboBox()
        for label, value in CROP_MODES:
            self.crop_combo.addItem(label, value)
        self.crop_combo.setCurrentIndex(
            max(0, self.crop_combo.findData(QSettings().value(CROP_MODE_KEY, "fit")))
        )
        self.crop_combo.setToolTip(
            "The export has another shape than the video: fit the whole frame "
            "with black bars, or fill the shape and cut the edges off — centred, "
            "from the start (top/left) or from the end (bottom/right)"
        )
        self.crop_combo.currentIndexChanged.connect(self._on_crop_mode_changed)
        theme.style(self.crop_combo, combo_style())
        self.crop_combo.setFixedHeight(ROW_HEIGHT)
        self.crop_combo.setVisible(False)
        self.crop_label = QLabel("Crop")
        self.crop_label.setVisible(False)

        # A smaller copy from the same encode: small for clients to proof, the
        # full-size one for publishing.
        self.proof_combo = QComboBox()
        for label, side in PROOF_COPIES:
            self.proof_combo.addItem(label, side)
        self.proof_combo.setCurrentIndex(1)
        self.proof_combo.setToolTip(
            "Also render a smaller proof copy, in the same pass as the full-size video"
        )
        theme.style(self.proof_combo, combo_style())
        self.proof_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.proof_combo.setMinimumContentsLength(9)
        self.proof_combo.setFixedHeight(ROW_HEIGHT)
        self.proof_combo.currentIndexChanged.connect(
            lambda _i: self._update_output_summary()
        )

        # What goes with every render is chosen in Settings; here is what it is now,
        # and whether this video gets the logo.
        self.bumpers_btn = dense_tile("Intro/outro", "layers", "Intro and outro clips")
        self.bumpers_btn.clicked.connect(self._open_video_settings)
        self._update_bumpers_button()
        self.bug_btn = dense_tile("Logo", "tag", "A logo in a corner of the video")
        self.bug_btn.clicked.connect(self._open_video_settings)
        self.bug_here = QCheckBox("Put it on this video")
        theme.style(self.bug_here, CHECK_STYLE)
        self.bug_here.setToolTip("Turn this off for a video that has a logo already.")
        self.bug_here.clicked.connect(self.set_bug_on_this_video)
        self._apply_bug()

        # One Output button carries every render setting, so the strip holds
        # actions only and the settings stop posing as buttons. Its text is a
        # live summary; the click opens the panel with the controls themselves.
        self.output_btn = dense_tile(
            "Output",
            "gear",
        )
        self.output_btn.clicked.connect(self._show_output_panel)

        self.output_panel = QDialog(self, Qt.WindowType.Popup)
        # Selkeä's form grid: one label column, and the fields on one line.
        output_form = QFormLayout(self.output_panel)
        output_form.setContentsMargins(16, 16, 16, 16)
        output_form.setHorizontalSpacing(12)
        output_form.setVerticalSpacing(10)
        output_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        for label, field in (
            ("Format", self.format_combo),
            (self.crop_label, self.crop_combo),
            ("Proof copy", self.proof_combo),
            ("Intro and outro", self.bumpers_btn),
            ("Logo", self.bug_btn),
            ("", self.bug_here),
        ):
            label = QLabel(label) if isinstance(label, str) else label
            label.setFixedSize(PANEL_LABEL_WIDTH, ROW_HEIGHT)
            label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            field.setFixedHeight(ROW_HEIGHT)
            field.setMinimumWidth(PANEL_FIELD_WIDTH)
            field.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
            output_form.addRow(label, field)

        self.thumb_btn = dense_tile("Thumbnail", "image", tooltip("extract_thumbnail"))
        self.thumb_btn.clicked.connect(self.trigger_extract_thumbnail)
        self.thumb_btn.setEnabled(False)
        action_bar.addWidget(self.thumb_btn)
        # The actions end here; the Output settings and Render close the row.
        action_bar.addWidget(self.output_btn)

        self.render_btn = dense_tile(
            "Render",
            "share",
            tooltip("render_video"),
            primary=True,
        )
        self.render_btn.clicked.connect(self._on_render_video_requested)
        self.render_btn.setEnabled(False)
        action_bar.addWidget(self.render_btn)

        left_col.addLayout(action_bar)

        # I / O set the trim's start / end at the playhead, as in video editors: stop
        # playback on the right frame and mark it. Text fields keep their letters,
        # since a line edit claims plain keys before shortcuts see them.
        for command_id, run in (
            ("trim_start", self._set_trim_start_here),
            ("trim_end", self._set_trim_end_here),
        ):
            key = QKeySequence(COMMANDS[command_id].plain_key)
            QShortcut(key, self, activated=run)

        # Video Player Widget with embedded Caption Overlay
        self.player = VideoPlayerWidget(self)
        self.player.seek_latency_measured.connect(self._on_seek_latency)
        self.overlay = self.player.overlay
        # The crop in the summary depends on the video's shape: after the player.
        self._update_output_summary()
        left_col.addWidget(self.player, stretch=1)

        # Visual Timeline Widget, with its edit tools and zoom above it.
        # It docks full width below the splitter, so a wide window gives the
        # captions more room instead of widening the sidebar past its design.
        self.timeline = VisualTimelineWidget(self)
        self.timeline_scroll = TimelineScroll(self.timeline, self)
        self.timeline_scroll.set_track_height(140)

        splitter.addWidget(left_widget)

        # Right Column: Captions Panel (takes maximum space for caption text editing)
        right_widget = QWidget()
        right_col = QVBoxLayout(right_widget)
        right_col.setContentsMargins(4, 4, 4, 4)
        right_col.setSpacing(4)

        # Caption Editor & Inspector Panel
        self.settings_window: SettingsWindow | None = None
        self.caption_panel = CaptionPanelWidget(self)
        backend = str(QSettings().value("transcription/backend", "orukeet", type=str))
        index = self.caption_panel.combo_transcription_backend.findData(backend)
        self.caption_panel.combo_transcription_backend.setCurrentIndex(max(0, index))
        self.caption_panel.transcription_backend_changed.connect(
            self._on_transcription_backend_changed
        )
        self._on_transcription_backend_changed(
            str(self.caption_panel.combo_transcription_backend.currentData())
        )
        self._build_menus()
        QTimer.singleShot(0, self._maybe_show_whats_new)
        right_col.addWidget(self.caption_panel, stretch=1)

        # Thumbnail: a frame from the playhead, with its own title written over it
        self.thumbnail_panel = ThumbnailPanel(self)
        self.thumbnail_panel.capture_requested.connect(self.trigger_extract_thumbnail)
        self.thumbnail_panel.changed.connect(self._on_thumbnail_changed)
        self.thumbnail_panel.suggest_requested.connect(self._suggest_frames)
        self.thumbnail_panel.suggestion_chosen.connect(
            lambda seconds: self.trigger_extract_thumbnail(
                int(round(seconds * 1000)), mark_changed=True
            )
        )
        self.thumbnail_panel.save_requested.connect(self._save_thumbnail)
        self.thumbnail_panel.set_style(self.project.style)
        self.caption_panel.add_thumbnail_tab(self.thumbnail_panel)

        # Internal labels retained for telemetry & unit tests without cluttering UI
        # Parented and hidden: parentless top-level labels get destroyed by the
        # Python GC at arbitrary times, which segfaulted in the QLabel destructor.
        self.meta_lbl = QLabel(
            "No video loaded\nDrop a file or click Open Video.", self
        )
        self.thumb_lbl = QLabel("No thumbnail generated yet", self)
        self.perf_lbl = QLabel("Measuring...", self)
        for lbl in (self.meta_lbl, self.thumb_lbl, self.perf_lbl):
            lbl.hide()

        splitter.addWidget(right_widget)
        # On a wide window the sidebar stops at its designed width and the
        # preview column takes the rest; past that, controls only spread out.
        right_widget.setMaximumWidth(560)
        # The sidebar gets three parts to the preview column's two: the caption
        # list and its controls need the room more than the 9:16 preview does.
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([420, 630])
        root_layout.addWidget(splitter, stretch=1)

        # Full-width timeline dock under both columns.
        timeline_dock = QVBoxLayout()
        timeline_dock.setContentsMargins(0, 0, 0, 0)
        timeline_dock.setSpacing(4)
        timeline_dock.addLayout(self._build_timeline_toolbar())
        timeline_dock.addWidget(self.timeline_scroll)
        root_layout.addLayout(timeline_dock)

        # Status Bar
        self.status = QStatusBar()
        self.setStatusBar(self.status)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(14)
        self.progress_bar.setFixedWidth(160)
        theme.style(
            self.progress_bar,
            """
            QProgressBar {
                background-color: $surface_raised;
                border: 1px solid $border;
                border-radius: $radius_sm;
                text-align: center;
                color: $text;
                font-size: 11px;
                font-weight: 600;
            }
            QProgressBar::chunk {
                background-color: $accent;
                border-radius: $radius_xs;
            }
        """,
        )
        self.progress_bar.setVisible(False)
        self.status.addPermanentWidget(self.progress_bar)
        self.broll_cancel_btn = QPushButton(labels.label("Cancel B-roll"))
        self.broll_cancel_btn.hide()
        self.broll_cancel_btn.clicked.connect(self._cancel_broll)
        self.status.addPermanentWidget(self.broll_cancel_btn)

        self.status.showMessage("Ready. Drop a 1080p video or click Open Video.")
        self.toast = Toast(self, above=self.status, still=self.player.is_playing)
        if self.caption_panel.preset_manager.unreadable:
            self.toast.say_error(
                "Your saved styles could not be read. The file is kept: when you save"
                " a style, it is set aside as presets.json.damaged."
            )

    def _setup_connections(self) -> None:
        # Player signals
        self.player.position_changed.connect(self._on_position_changed)
        self.player.duration_changed.connect(self._on_duration_changed)
        # Pausing stops position updates, so the moment the user settles on a
        # frame is the moment to fetch the renderer's version of it.
        self.player.media_player.playbackStateChanged.connect(
            self._on_playback_state_changed
        )

        # Timeline signals
        self.timeline.seek_requested.connect(self.player.seek_to_ms)
        self.timeline.trim_range_changed.connect(self.player.set_play_range)
        self.timeline.trim_range_changed.connect(self._on_trim_changed)
        self.player.mark_in_requested.connect(self._set_trim_start_here)
        self.player.mark_out_requested.connect(self._set_trim_end_here)
        self.timeline.segment_selected.connect(self._on_segment_selected)
        self.timeline.cue_retimed.connect(self.caption_panel.cue_moved_on_timeline)

        # Overlay signals
        self.overlay.anchor_changed.connect(self._on_overlay_anchor_changed)
        # Until a frame has been decoded the frame size is a guess, and every
        # layout computed from it is a guess too. Redo them once it is known.
        self.player.canvas.video_size_changed.connect(self._on_video_size_changed)

        # Caption Panel signals
        self.caption_panel.segment_selected.connect(self._on_segment_selected)
        self.caption_panel.position_override_changed.connect(
            self._on_panel_override_changed
        )
        self.caption_panel.apply_position_to_all_requested.connect(
            self._on_apply_position_to_all_requested
        )
        self.caption_panel.segment_updated.connect(self._on_segment_text_updated)
        self.caption_panel.segments_updated.connect(self._on_segments_updated)
        self.caption_panel.style_changed.connect(self._on_style_changed)
        self.caption_panel.mark_start_requested.connect(self._set_caption_start_here)
        self.caption_panel.mark_end_requested.connect(self._set_caption_end_here)
        self.caption_panel.auto_place_requested.connect(self._on_auto_place_requested)
        self.caption_panel.transcribe_requested.connect(self._on_transcribe_requested)
        self.caption_panel.orukeet_settings_requested.connect(
            lambda: self.open_settings("Transcription")
        )
        self.caption_panel.add_cue_requested.connect(self._on_add_cue_requested)
        self.caption_panel.safe_platforms_changed.connect(
            self.player.canvas.set_active_safe_platforms
        )
        self.player.canvas.set_active_safe_platforms(
            self.caption_panel.active_safe_platforms
        )
        self.caption_panel.tab_bar.currentChanged.connect(
            lambda tab: self.player.canvas.set_positioning(tab == POSITION_TAB)
        )

        # Core signals
        self.core.progress.connect(self._on_core_progress)

    def _setup_dark_theme(self) -> None:
        theme.style(
            self,
            """
            QMainWindow { background-color: $surface_app; color: $text; }
            QDialog, QMessageBox { background-color: $surface_panel; color: $text; }
            QDialog QLabel, QMessageBox QLabel { color: $text; background: transparent; }
            QDialog QComboBox, QDialog QLineEdit { background-color: $surface_raised; color: $text; border: 1px solid $border_strong; padding: 4px; }
            QDialog QAbstractItemView { background-color: $surface_raised; color: $text; selection-background-color: $accent_subtle; selection-color: $accent_text; }
            QWidget { color: $text; }
            QGroupBox { font-weight: 600; border: 1px solid $border_subtle; border-radius: $radius_md; margin-top: 10px; padding-top: 10px; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: $text_secondary; }
            QPushButton { background-color: $surface_raised; border: 1px solid $border; border-radius: $radius_sm; padding: 5px 12px; font-weight: 500; }
            QPushButton:hover { background-color: $surface_hover; }
            QPushButton:pressed { background-color: $surface_active; }
            QPushButton:disabled { background-color: $surface_panel; color: $text_disabled; border-color: $border_subtle; }
            QSlider::groove:horizontal { height: 6px; background: $surface_raised; border-radius: $radius_xs; }
            QSlider::sub-page:horizontal { background: $accent; border-radius: $radius_xs; }
            QSlider::handle:horizontal { background: $text; width: 14px; margin: -4px 0; border-radius: $radius_handle; }
            QStatusBar { background-color: $surface_panel; border-top: 1px solid $border_subtle; color: $text_secondary; }
            QSplitter::handle { background-color: $border_subtle; }
            QTabBar::tab { background: $surface_panel; color: $text_secondary; padding: 7px 10px; border-top-left-radius: $radius_md; border-top-right-radius: $radius_md; font-weight: 600; margin-right: 2px; }
            QTabBar::tab:selected { background: $accent_subtle; color: $accent_text; }
            QTabBar::tab:hover:!selected { background: $surface_raised; color: $text; }
            """,
        )

    def _setup_perf_timer(self) -> None:
        self.perf_timer = QTimer(self)
        self.perf_timer.setInterval(1000)  # Update every 1s
        self.perf_timer.timeout.connect(self._update_telemetry)
        self.perf_timer.start()

    def set_caption_segments(self, segments: list[CaptionSegment]) -> None:
        self.project.segments = list(segments)
        self.timeline.set_segments(self.project.segments)
        self.caption_panel.set_segments(self.project.segments)
        self.schedule_preview_layout()

    def _on_style_changed(self, style: CaptionStyle) -> None:
        if style.anchor_pct != self.project.style.anchor_pct:
            self.project.apply_position_to_all(style.anchor_pct)
        self.project.style = style
        self.thumbnail_panel.set_style(style)
        self.project.is_dirty = True
        self.player.canvas.set_style(style)
        self.schedule_preview_layout()

    def schedule_preview_layout(self) -> None:
        """Ask the renderer for a fresh layout once the edits settle."""
        self.project.ensure_position()
        self._record_history()
        self._invalidate_caption_layers()
        self._layout_timer.start()

    def _invalidate_caption_layers(self) -> None:
        """Drop every rendered cue; the ASS document they came from is stale.

        The epoch bump makes in-flight renders land on nothing instead of
        overwriting the cache with pixels from the previous style.
        """
        self._layer_epoch += 1
        self._layer_cache.clear()
        self._layer_pending.clear()
        self._layer_wanted = None
        self._layer_queue.clear()
        self._prefetched_block = None
        self.overlay.set_caption_layer(None)

    def _preview_frame_size(self) -> tuple[int, int]:
        size = self.player.canvas.get_video_size()
        return size or (1080, 1920)

    def _export_format(self) -> str:
        return self.format_combo.currentData() or "source"

    def _canvas_frame_size(self) -> tuple[int, int]:
        """The frame the captions were laid out on, as the renderer sized it."""
        return self._canvas_size or self._preview_frame_size()

    def _on_video_size_changed(self, _w: int, _h: int) -> None:
        self._update_crop_offer()
        self.schedule_preview_layout()

    def _on_export_format_changed(self, _index: int) -> None:
        # Another canvas means another layout and other pixels: everything
        # rendered for the previous one is wrong.
        self._update_crop_offer()
        self.schedule_preview_layout()

    def _crop_offered(self) -> bool:
        """Whether the export has another shape than the video it comes from."""
        export = self._export_format()
        size = self.player.canvas.get_video_size()
        if export == "source" or not size:
            return False
        try:
            w, h = (float(v) for v in export.split(":"))
        except ValueError:
            return False
        export_ar = w / h
        source_ar = size[0] / size[1]
        return abs(source_ar - export_ar) / export_ar > ASPECT_TOLERANCE

    def _crop_mode(self) -> str:
        """What the render and the placement are asked for: "fill" or "fit"."""
        if not self._crop_offered():
            return "fit"
        return self.crop_combo.currentData() or "fit"

    def _update_crop_offer(self) -> None:
        offered = self._crop_offered()
        self.crop_combo.setVisible(offered)
        self.crop_label.setVisible(offered)
        # The editor draws the same choice the render makes.
        self.player.canvas.set_crop_fill(offered and self._crop_mode() != "fit")
        self._update_output_summary()

    def _update_output_summary(self) -> None:
        """The Output tile names what differs from the defaults; its tooltip
        says everything Render makes."""
        fmt = self.format_combo.currentData()
        fmt = "Source" if fmt == "source" else str(fmt)
        side = self.proof_combo.currentData()
        proof = f"+{side}p" if side else "No proof"
        now = [fmt, proof, self.bumpers_btn.text(), self.bug_btn.text()]
        if self._crop_offered():
            now.insert(1, CROP_SUMMARY[self._crop_mode()])
        usual = {
            "Source",
            CROP_SUMMARY["fit"],
            f"+{PROOF_COPIES[1][1]}p",
            "No intro/outro",
            "No logo",
        }
        differs = [value for value in now if value not in usual]
        self.output_btn.setText(" \u00b7 ".join(["Output", *differs]))
        self.output_btn.setToolTip(
            f"What Render makes: {', '.join(now)}.\nOpens the output settings."
        )

    def _show_output_panel(self) -> None:
        """One panel with every render setting, from the strip or the menu."""
        self._update_crop_offer()
        below = self.output_btn.mapToGlobal(self.output_btn.rect().bottomLeft())
        self.output_panel.move(below)
        self.output_panel.show()
        self.output_panel.raise_()
        self.output_panel.activateWindow()

    def _on_crop_mode_changed(self, _index: int) -> None:
        QSettings().setValue(CROP_MODE_KEY, self.crop_combo.currentData())
        self._update_crop_offer()

    def _request_preview_layout(self) -> None:
        if not self.project.segments:
            self._preview_cues = []
            self._preview_cue_starts = []
            self._apply_preview_layout()
            return

        source_size = self._preview_frame_size()
        frame_w, frame_h = source_size
        style = self.project.style
        params = {
            "segments": [s.to_dict() for s in self.project.segments],
            "width": frame_w,
            "height": frame_h,
            "fontName": style.font_name,
            "fontSize": style.font_size,
            "textColor": style.text_color,
            "highlightWordColor": style.highlight_color,
            "outlineColor": style.outline_color,
            "outlineWidth": style.outline_width,
            "backgroundBox": style.background_box,
            "position": None,
            "karaoke": style.karaoke,
            "multiline": style.multiline,
            "justifyLines": style.justify_lines,
            "glowEffect": style.glow_effect,
            "positionOverrides": [o.to_dict() for o in self.project.position_overrides],
            "blockedBands": [],
            "exportFormat": self._export_format(),
        }

        try:
            fut = self.core.call("previewLayout", params)
        except Exception:
            return

        def on_done(f) -> None:
            try:
                result = f.result()
            except Exception:
                # No core, or it refused: the canvas keeps drawing its own
                # stand-in layout rather than going blank.
                return
            cues = (result or {}).get("cues", [])
            canvas = (
                int((result or {}).get("frameWidth", 0)),
                int((result or {}).get("frameHeight", 0)),
            )

            def apply(cues=cues, canvas=canvas, source=source_size) -> None:
                self._preview_cues = cues
                self._preview_cue_starts = [int(c.get("startMs", 0)) for c in cues]
                if canvas[0] > 0 and canvas[1] > 0:
                    self._canvas_size = canvas
                    # Padding only exists when the export canvas differs from
                    # the frame this layout was computed against.
                    self.player.canvas.set_export_canvas(
                        None if canvas == source else canvas
                    )
                self._apply_preview_layout()

            # Three-argument form: this runs on the core client's reader
            # thread, which has no event loop, so a timer created there would
            # never fire. Passing `self` as the context object queues the call
            # onto the GUI thread instead.
            self._in_gui(apply)

        fut.add_done_callback(on_done)

    # ---- Caption layers ---------------------------------------------------
    #
    # The editor's own painting can only ever approximate libass: it has to
    # guess at the same font, the same wrapping, the same outline geometry.
    # So for anything that stands still — paused, scrubbed, restyled — the
    # renderer is asked for the cue as pixels, on a transparent canvas the
    # size of the video frame, from the same ASS document the burn writes.
    # Dragging keeps the painted approximation, which follows the pointer for
    # free. Playback keeps whatever the block prefetch has already rendered.

    def _sync_caption_layer(self, cue: dict | None) -> None:
        if cue is None:
            self.overlay.set_caption_layer(None)
            return

        key = int(cue.get("startMs", 0))
        cached = self._layer_cache.get(key)
        if cached is not None:
            # Most recently used goes last, so eviction drops the cue the
            # user has been away from longest rather than the oldest render.
            self._layer_cache[key] = self._layer_cache.pop(key)
        self.overlay.set_caption_layer(cached)
        if cached is None:
            self._layer_wanted = cue
            self._layer_timer.start()

        # Karaoke cuts a caption into one cue per word, and the reader sees
        # all of them in a couple of seconds. Rendering the whole block as
        # soon as one of its windows comes up is what lets playback show the
        # real thing instead of the approximation.
        block = (int(cue.get("groupStartMs", key)), int(cue.get("groupEndMs", key)))
        if block != self._prefetched_block:
            self._prefetched_block = block
            self._prefetch_block(cue)

    def _prefetch_block(self, cue: dict) -> None:
        group = (
            int(cue.get("groupStartMs", -1)),
            int(cue.get("groupEndMs", -1)),
        )
        if group == (-1, -1):
            return
        # Cues are chronologically sorted; bisect jumps directly to the block's
        # starting index and breaks early once past the block's end.
        if self._preview_cue_starts and len(self._preview_cue_starts) == len(
            self._preview_cues
        ):
            # Preview cue starts are centisecond-aligned (generate_preview_layout
            # floors each window start via ms_to_cs) while the group bounds keep
            # the raw millisecond timestamp. Bisecting at the raw group start
            # would skip the block's first window whenever that timestamp is not
            # divisible by ten, so search from the same centisecond units. The
            # group equality check below still rejects same-start cues belonging
            # to a neighbouring block.
            start_idx = bisect.bisect_left(
                self._preview_cue_starts, (group[0] // 10) * 10
            )
            for i in range(start_idx, len(self._preview_cues)):
                other = self._preview_cues[i]
                if int(other.get("startMs", 0)) >= group[1]:
                    break
                if (
                    int(other.get("groupStartMs", -2)),
                    int(other.get("groupEndMs", -2)),
                ) == group:
                    self._queue_caption_layer(other)
        else:
            for other in self._preview_cues:
                if (
                    int(other.get("groupStartMs", -2)),
                    int(other.get("groupEndMs", -2)),
                ) == group:
                    self._queue_caption_layer(other)
        self._pump_layer_queue()

    def _render_wanted_layer(self) -> None:
        cue = self._layer_wanted
        self._layer_wanted = None
        if cue is None:
            return
        pos_ms = self.player.media_player.position()
        current = self._cue_for_position(pos_ms)
        # Only render what the user actually stopped on.
        if current is None or int(current.get("startMs", 0)) != int(
            cue.get("startMs", 0)
        ):
            return
        # Straight to the front: this is the cue on screen right now.
        self._queue_caption_layer(cue, front=True)
        self._pump_layer_queue()

    def _layer_source_video(self) -> str:
        path = self.player.media_player.source().toLocalFile()
        return path or (self.project.video_path or "")

    def _queue_caption_layer(self, cue: dict, front: bool = False) -> None:
        key = int(cue.get("startMs", 0))
        if key in self._layer_cache or key in self._layer_pending:
            return
        self._layer_queue = [
            q for q in self._layer_queue if int(q.get("startMs", 0)) != key
        ]
        if front:
            self._layer_queue.insert(0, cue)
        else:
            self._layer_queue.append(cue)

    def _pump_layer_queue(self) -> None:
        """Keep a few renders in flight, never the whole queue at once.

        Each one is two ffmpeg processes; letting a twelve-word block start
        twelve of them at once would fight the video playback for the same
        cores it is trying to stay ahead of. Counted across epochs: a render
        made stale by an edit still runs to the end, and dragging a caption
        would otherwise start three more on every pause of the pointer.
        """
        while self._layer_queue and self._layer_in_flight < MAX_LAYER_RENDERS:
            cue = self._layer_queue.pop(0)
            key = int(cue.get("startMs", 0))
            if key in self._layer_cache or key in self._layer_pending:
                continue
            if not self._request_caption_layer(cue):
                break

    def _request_caption_layer(self, cue: dict) -> bool:
        source_file = self._layer_source_video()
        if not source_file or not self.project.segments:
            return False

        key = int(cue.get("startMs", 0))
        if key in self._layer_pending:
            return False

        # A karaoke window opens with a \fscx pop; render past it so the cue
        # is caught at rest and one render stands for the whole window.
        end_ms = int(cue.get("endMs", key))
        timestamp = min(key + 200, max(key, end_ms - 20))

        style = self.project.style
        params = {
            "inputVideo": str(Path(source_file).resolve()),
            "segments": [s.to_dict() for s in self.project.segments],
            "timestampMs": timestamp,
            # The same canvas the layout was computed on, which is what the
            # editor is now showing, padding and all.
            "exportFormat": self._export_format(),
            "karaoke": style.karaoke,
            "multiline": style.multiline,
            "justifyLines": style.justify_lines,
            "fontName": style.font_name,
            "fontSize": style.font_size,
            "textColor": style.text_color,
            "highlightWordColor": style.highlight_color,
            "outlineColor": style.outline_color,
            "outlineWidth": style.outline_width,
            "backgroundBox": style.background_box,
            "glowEffect": style.glow_effect,
            "positionOverrides": [o.to_dict() for o in self.project.position_overrides],
            "renderMode": "captions",
            "thumbnailHeight": self.player.canvas.layer_height(),
        }

        try:
            fut = self.core.call("generatePreviewFrame", params)
        except Exception:
            return False

        self._layer_pending.add(key)
        self._layer_in_flight += 1
        epoch = self._layer_epoch

        def finish() -> None:
            self._layer_in_flight -= 1
            # A stale render's key may already be pending again in the new
            # epoch; that request is not this one's to release.
            if epoch == self._layer_epoch:
                self._layer_pending.discard(key)

        def release() -> None:
            finish()
            self._pump_layer_queue()

        def on_done(f) -> None:
            try:
                result = f.result()
            except Exception:
                self._in_gui(release)
                return
            data_uri = (result or {}).get("imageData", "")
            raw = data_uri.split(",", 1)[1] if "," in data_uri else ""
            if not raw:
                self._in_gui(release)
                return
            try:
                image = QImage.fromData(base64.b64decode(raw))
            except (ValueError, TypeError):
                self._in_gui(release)
                return

            def store(image=image) -> None:
                finish()
                self._pump_layer_queue()
                if epoch != self._layer_epoch or image.isNull():
                    return
                pixmap = QPixmap.fromImage(image)
                self._layer_cache[key] = pixmap
                # A full-frame layer is megabytes; keep only the handful of
                # cues around wherever the user is working.
                while len(self._layer_cache) > LAYER_CACHE_SIZE:
                    self._layer_cache.pop(next(iter(self._layer_cache)))
                pos_ms = self.player.media_player.position()
                current = self._cue_for_position(pos_ms)
                if current is not None and int(current.get("startMs", 0)) == key:
                    self.overlay.set_caption_layer(pixmap)

            self._in_gui(store)

        fut.add_done_callback(on_done)
        return True

    def _cue_for_position(self, pos_ms: int) -> dict | None:
        """Find the preview layout cue active at `pos_ms`.

        Performance note: During video playback and scrubbing, this method is
        queried on every position tick (every few milliseconds). With ordered
        cues, bisect_right achieves O(log N) lookup time instead of an O(N)
        linear scan, providing up to ~190x speedup on transcripts with 1,000+ cues.
        """
        if not self._preview_cues:
            return None
        idx = bisect.bisect_right(self._preview_cue_starts, pos_ms) - 1
        if idx >= 0:
            cand = self._preview_cues[idx]
            if cand.get("startMs", 0) <= pos_ms < cand.get("endMs", 0):
                return cand
        return None

    def _apply_preview_layout(self) -> None:
        pos_ms = self.player.media_player.position()
        cue = self._cue_for_position(pos_ms)
        self.overlay.set_layout_cue(cue, self._canvas_frame_size())
        self._sync_caption_layer(cue)

    def _on_position_changed(self, pos_ms: int) -> None:
        self.timeline.set_position(pos_ms)
        line = self.timeline
        self.player.canvas.set_progress(
            (pos_ms - line.trim_start_ms)
            / max(1, line.trim_end_ms - line.trim_start_ms),
            line.trim_end_ms - pos_ms,
        )
        cue = self._cue_for_position(pos_ms)
        self.overlay.set_layout_cue(cue, self._canvas_frame_size())
        self._sync_caption_layer(cue)
        active = self.project.get_active_segment(pos_ms)
        self.caption_panel.set_playhead_segment(active)
        if active:
            anchor_y = self.project.get_anchor_y_for_segment(active)
            self.overlay.set_segment(active, anchor_y, current_pos_ms=pos_ms)
        else:
            self.overlay.set_segment(None, current_pos_ms=pos_ms)

    def _on_playback_state_changed(self, _state) -> None:
        self._apply_preview_layout()

    def _on_segment_selected(self, seg: CaptionSegment) -> None:
        self.player.seek_to_ms(seg.start_ms)
        anchor_y = self.project.get_anchor_y_for_segment(seg)
        self.overlay.set_segment(seg, anchor_y)
        self.caption_panel.select_segment(seg, anchor_y)
        self.timeline.select_segment(seg)

    def _on_overlay_anchor_changed(self, anchor_pct: float) -> None:
        if self.overlay.current_segment:
            seg = self.overlay.current_segment
            self.project.set_segment_position_override(seg, anchor_pct)
            self.caption_panel.set_anchor_pct(anchor_pct, user_action=False)
            self.schedule_preview_layout()

    def _on_panel_override_changed(
        self, seg: CaptionSegment, anchor_pct: float
    ) -> None:
        self.project.set_segment_position_override(seg, anchor_pct)
        self.schedule_preview_layout()
        if self.overlay.current_segment == seg:
            self.overlay.set_segment(seg, anchor_pct)

    def _on_apply_position_to_all_requested(self, anchor_pct: float) -> None:
        self.project.apply_position_to_all(anchor_pct)
        self.schedule_preview_layout()
        pos_ms = self.player.media_player.position()
        self._on_position_changed(pos_ms)
        self.status.showMessage(
            f"Applied {anchor_pct:.1f}% vertical position to all captions.", 3000
        )

    def _on_segment_text_updated(self, seg: CaptionSegment) -> None:
        self.project.is_dirty = True
        self.timeline.update()
        self.schedule_preview_layout()
        if self.overlay.current_segment == seg:
            pos_ms = self.player.media_player.position()
            anchor_y = self.project.get_anchor_y_for_segment(seg)
            self.overlay.set_segment(seg, anchor_y, current_pos_ms=pos_ms)

    def _on_segments_updated(self, segments: list[CaptionSegment]) -> None:
        self.project.segments = list(segments)
        self.project.is_dirty = True
        self.timeline.set_segments(self.project.segments)
        self.schedule_preview_layout()
        pos_ms = self.player.media_player.position()
        self._on_position_changed(pos_ms)

    def _on_add_cue_requested(self) -> None:
        pos = self.player.media_player.position()
        start_ms = max(0, pos)
        end_ms = start_ms + 2500
        new_cue = CaptionSegment(
            start_ms=start_ms, end_ms=end_ms, text="New caption text"
        )
        self.project.segments.append(new_cue)
        self.project.segments.sort(key=lambda s: s.start_ms)
        self.project.is_dirty = True
        self.set_caption_segments(self.project.segments)
        self._on_segment_selected(new_cue)
        self.status.showMessage("Added new caption cue.", 2500)

    def _on_save_requested(self) -> bool:
        self.caption_panel.commit_active_editor()
        self.project.segments = list(self.caption_panel.segments)
        self._save_trim_points_to_project()
        if not self.project.video_path:
            return False
        sidecar_path = self.project.get_default_sidecar_path()
        if not sidecar_path:
            return False

        success = self.project.save_sidecar(sidecar_path)
        if success:
            self.status.showMessage(
                f"Saved {len(self.project.segments)} captions to sidecar.", 3000
            )
        else:
            self.status.showMessage("Failed to save captions sidecar.", 3000)
            self.toast.say_error(
                "The project was not saved. Your edits are still open."
            )
        return success

    def _in_gui(self, fn) -> None:
        """Run `fn` on the GUI thread, after the current event. Safe from any thread.

        Workers and core replies can finish after the window is closed, or
        deleted; their results are dropped then rather than shown on a dead window.
        """
        if self._closed:
            return
        try:
            self._gui_call.emit(fn)
        except RuntimeError:
            pass  # the window's C++ side is already gone

    def _run_gui_call(self, fn) -> None:
        if not self._closed:
            fn()

    def _on_broll(self) -> None:
        if self._broll_cancel is not None:
            return
        self.caption_panel.commit_active_editor()
        self.project.segments = list(self.caption_panel.segments)
        if not self.project.video_path or not self.project.segments:
            self._say_what_is_missing()
            return
        segments = list(self.project.segments)
        source = self.project.video_path
        self.status.showMessage("Searching Wikimedia Commons…")

        def work() -> None:
            try:
                found = broll_suggest.proposals(segments)
            except (OSError, ValueError) as err:
                message = str(err)
                self._in_gui(lambda: self._broll_failed(message))
                return
            self._in_gui(
                lambda: (
                    self._broll_choose(found)
                    if self.project.video_path == source
                    else None
                )
            )

        threading.Thread(target=work, daemon=True).start()

    def _broll_choose(self, found: list) -> None:
        self.status.clearMessage()
        picks = BrollPicks(found)
        dialog = BrollDialog(picks, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        transition = dialog.transition
        audio = Path(self.project.video_path)
        out = audio.with_name(f"{audio.stem}.reel.mp4")
        if not self._on_save_requested():
            return
        sidecar = self.project.sidecar_path
        self._broll_cancel = threading.Event()
        cancel = self._broll_cancel
        self.broll_cancel_btn.show()
        self.broll_btn.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)
        self.status.showMessage("Building the reel…")

        def work() -> None:
            try:
                broll_pipeline.build(
                    audio,
                    picks,
                    out,
                    sidecar=Path(sidecar) if sidecar else None,
                    transition=transition,
                    cancel=cancel,
                )
            except (
                OSError,
                ValueError,
                broll_reel.ReelError,
                subprocess.SubprocessError,
            ) as err:
                message = str(err)
                self._in_gui(lambda: self._broll_failed(message))
                return
            self._in_gui(lambda: self._broll_done(out))

        threading.Thread(target=work, daemon=True).start()

    def _cancel_broll(self) -> None:
        if self._broll_cancel is not None:
            self._broll_cancel.set()
            self.status.showMessage("Cancelling B-roll…")

    def _finish_broll(self) -> None:
        self._broll_cancel = None
        self.broll_cancel_btn.hide()
        self.broll_btn.setEnabled(bool(self.project.video_path))

    def _broll_done(self, out: Path) -> None:
        self._finish_broll()
        self.progress_bar.setVisible(False)
        self.status.showMessage(f"Reel ready: {out}", 15000)

    def _broll_failed(self, message: str) -> None:
        self._finish_broll()
        self.progress_bar.setVisible(False)
        self.status.clearMessage()
        self.toast.say_error(f"The B-roll reel was not made: {message}")

    def _on_export_for_review(self) -> None:
        self.caption_panel.commit_active_editor()
        self.project.segments = list(self.caption_panel.segments)
        if not self.project.video_path or not self.project.segments:
            self._say_what_is_missing()
            return
        default = f"{self.project.video_path}.review.capslap.json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export for Review", default, "Captions (*.capslap.json *.json)"
        )
        if not path:
            return
        password = self._ask_export_password()
        if password is None:
            return
        data = review_export_dict(self.project)
        if password:
            data = lock_file(data, password)
        try:
            Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as err:
            self.toast.say_error(f"The review file was not saved: {err}")
            return
        self._review_password = password
        how = (
            "Send the file and the video to the client, and the password some "
            "other way (a text message); "
            if password
            else "Send the file and the video to the client; "
        )
        self.status.showMessage(
            f"Exported for review. {how}they open both on {REVIEW_PAGE_URL}", 10000
        )

    def _ask_export_password(self) -> str | None:
        """The password to lock the review file with: '' for none, None to cancel."""
        password, ok = QInputDialog.getText(
            self,
            "Export for Review",
            "Password for the client. Send it separately from the file, "
            "e.g. by text message.\nClear it to export without a password.",
            QLineEdit.EchoMode.Normal,
            new_review_password(),
        )
        return password.strip() if ok else None

    def _ask_import_password(self, wrong: bool) -> str | None:
        prompt = "Wrong password. Try again:" if wrong else "Password for this file:"
        password, ok = QInputDialog.getText(
            self, "Import Review", prompt, QLineEdit.EchoMode.Password
        )
        return password if ok else None

    def _unlock_review(self, data: dict) -> dict | None:
        """The file inside a locked review: the export's password first, then asks."""
        if self._review_password:
            try:
                return unlock_file(data, self._review_password)
            except WrongPassword:
                pass
        wrong = False
        while (password := self._ask_import_password(wrong)) is not None:
            try:
                return unlock_file(data, password)
            except WrongPassword:
                wrong = True
        return None

    def _on_import_transcript(self) -> None:
        if not self.project.video_path:
            self._say_what_is_missing()
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Transcript",
            os.path.dirname(self.project.video_path),
            "Transcripts (*.srt *.vtt *.json);;All Files (*)",
        )
        if path:
            self.import_transcript_file(path)

    def _read_transcript(self, path: str | Path) -> list[CaptionSegment]:
        words = QSettings().value(
            "transcription/max_caption_words", DEFAULT_MAX_CAPTION_WORDS, type=int
        )
        return transcript.load(path, max_words=int(words))

    def import_transcript_file(self, path: str) -> None:
        """Take a transcript made elsewhere as the captions. Undo brings back the
        ones that were there."""
        name = os.path.basename(path)
        try:
            segments = self._read_transcript(path)
        except (OSError, UnreadableCaptions) as err:
            self.toast.say_error(f"{name} could not be read as a transcript: {err}")
            return
        self.caption_panel.commit_active_editor()
        replaced = bool(self.project.segments)
        self.set_caption_segments(segments)
        self.project.is_dirty = True
        self._on_position_changed(self.player.media_player.position())
        self.toast.say(
            f"Imported {len(segments)} captions from {name}.",
            action=("Undo", self._undo_project) if replaced else None,
        )

    def _offer_transcript_beside(self, video: str) -> None:
        """Say so when the video's transcript is in its folder already."""
        found = transcript.beside(video)
        if found is None:
            return
        try:
            self._read_transcript(found)
        except (OSError, UnreadableCaptions):
            return  # some other file with the video's name

        def take() -> None:
            if self.project.video_path == video:
                self.import_transcript_file(str(found))

        self.toast.say(
            f"There is a transcript beside the video: {found.name}",
            action=("Import", take),
            duration_ms=20000,
        )

    def _on_import_review(self) -> None:
        self.caption_panel.commit_active_editor()
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Reviewed Captions",
            os.path.dirname(self.project.video_path or ""),
            "Reviewed captions (*.capslap.json *.json)",
        )
        if path:
            self.import_review_file(path)

    def import_review_file(self, path: str) -> None:
        """Apply a client's reviewed captions and show what they changed and said."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not a captions file")
            if is_locked(data):
                data = self._unlock_review(data)
                if data is None:
                    return
        except (OSError, ValueError) as err:
            self.toast.say_error(f"Could not read the review file: {err}")
            return
        self.import_review_data(data)

    def import_review_data(self, data: dict) -> None:
        try:
            segments = list(self.caption_panel.segments)
            result = apply_review(segments, data)
        except (OSError, ValueError) as err:
            reason = (
                str(err)
                if isinstance(err, ReviewMismatch)
                else f"Could not read the review: {err}"
            )
            self.toast.say_error(reason)
            return
        if result.changed:
            self.project.segments = segments
            self.project.is_dirty = True
            self.set_caption_segments(segments)
            self._on_position_changed(self.player.media_player.position())
        message = result.summary()
        if result.changed:
            self.toast.say(message, action=("Save project", self.save_btn.click))
        else:
            self.toast.say(message)
        if result.comments:
            self._show_review_comments(message, result.comments)

    def _show_review_comments(self, summary: str, comments) -> None:
        """What a client wrote, in a dialog: it is there to be read, line by line."""
        notes = "\n\n".join(
            f"#{n} “{text}”\n→ {comment}" for n, text, comment in comments
        )
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Review Comments")
        # As it was written: a message box would open a link in it.
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"{summary}\n\n{notes}")
        box.exec()

    def _say_what_is_missing(self) -> None:
        """What a command needs first: a video, or captions."""
        if not self.project.video_path and not (
            self.player.media_player.source().toLocalFile()
        ):
            self.toast.say(
                "Open a video first.",
                action=("Open video…", lambda: self.open_btn.click()),
            )
        else:
            self.toast.say(
                "There are no captions yet. Transcribe the video first.",
                action=("Transcribe", self._on_transcribe_requested),
            )

    def _show_video_settings(self) -> None:
        """The clips or the logo changed in Settings."""
        self._update_bumpers_button()
        self._apply_bug()

    def _open_video_settings(self) -> None:
        self.output_panel.close()
        self.open_settings("Video")

    def _update_bumpers_button(self) -> None:
        intro, outro = map(render_settings.bumper_path, ("intro", "outro"))
        parts = [name for name, path in (("intro", intro), ("outro", outro)) if path]
        self.bumpers_btn.setText(
            "+ " + " & ".join(parts) if parts else "No intro/outro"
        )
        lines = [
            f"{which.capitalize()}: {Path(path).name if path else 'none'}"
            for which, path in (("intro", intro), ("outro", outro))
        ]
        self.bumpers_btn.setToolTip(
            "Clips played before and after the captioned video in every render.\n"
            + "\n".join(lines)
            + "\nOpens Settings, where you choose them."
        )
        if hasattr(self, "output_btn"):
            self._update_output_summary()

    # ── Logo ("bug") ──────────────────────────────────────────────────────

    def bug_on_this_video(self) -> bool:
        """Whether the logo goes on the current video: yes, unless turned off for it."""
        if not self.project.video_path:
            return True
        return not QSettings().value(
            self._video_key("render/bug_off"), False, type=bool
        )

    def watermark_params(self) -> dict | None:
        """The `watermark` the render gets, or None."""
        path = render_settings.bug_path()
        if not path or not self.bug_on_this_video():
            return None
        return {"path": path, **render_settings.bug_style()}

    def set_bug_on_this_video(self, on: bool) -> None:
        if self.project.video_path:
            key = self._video_key("render/bug_off")
            if on:
                QSettings().remove(key)
            else:
                QSettings().setValue(key, True)
        self._apply_bug()

    def _apply_bug(self) -> None:
        """Button text and the preview, after any change to the logo or the video."""
        params = self.watermark_params()
        path = render_settings.bug_path()
        if not path:
            self.bug_btn.setText("No logo")
        elif params:
            self.bug_btn.setText("+ logo")
        else:
            self.bug_btn.setText("Logo off")
        self.bug_here.setEnabled(bool(path) and bool(self.project.video_path))
        self.bug_here.setChecked(bool(path) and self.bug_on_this_video())
        self.bug_btn.setToolTip(
            "A logo in a corner of the render, for videos without one of their own."
            + (f"\nLogo: {Path(path).name}" if path else "")
            + "\nOpens Settings, where you choose it."
        )
        if not hasattr(self, "player"):
            return  # still building the window; __init__ applies it again
        canvas = self.player.canvas
        if params:
            canvas.set_watermark(QPixmap(params["path"]), params)
        else:
            canvas.set_watermark(None)
        if hasattr(self, "output_btn"):
            self._update_output_summary()

    # ── Review portal ─────────────────────────────────────────────────────

    def _video_key(self, prefix: str) -> str:
        """A QSettings key of this video's own, under `prefix`."""
        path = str(Path(self.project.video_path).resolve())
        return f"{prefix}/" + hashlib.sha1(path.encode()).hexdigest()

    def _portal_key(self) -> str:
        """Where the portal id of this video's last publish is kept."""
        return self._video_key("portal/videos")

    def _portal_or_say(self) -> Portal | None:
        try:
            portal = portal_from_settings()
            why = "Set up the review portal first: its address and admin token."
        except PortalError as err:  # an address left half-typed
            portal, why = None, str(err)
        if portal is None:
            self.toast.say(
                why,
                action=("Portal settings…", lambda: self.open_settings("Accounts")),
            )
        return portal

    def _on_publish_to_portal(self) -> None:
        self.caption_panel.commit_active_editor()
        self.project.segments = list(self.caption_panel.segments)
        if not self.project.video_path:
            self._say_what_is_missing()
            return
        portal = self._portal_or_say()
        if portal is None:
            return
        render = self._last_render
        video = render.get("proof") or render.get("video") or ""
        label = render.get("format", self._export_format())
        if render.get("proof"):
            label += " proof"
        dialog = PublishDialog(
            portal, video, label, Path(self.project.video_path).stem, self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.publish_to_portal(portal, dialog.values())

    def publish_to_portal(self, portal: Portal, values: dict) -> None:
        """Upload in the background; the progress bar and status line follow it."""
        captions = review_export_dict(self.project) if values["captions"] else None
        key = self._portal_key()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.status.showMessage("Publishing to the portal…")

        def work() -> None:
            try:
                placed = portal.publish(
                    values["series"],
                    values["episode"],
                    values["label"],
                    Path(self.project.video_path).name,
                    captions,
                )
                portal.upload(
                    placed["video"]["uploadUrl"],
                    values["video"],
                    lambda done: self._in_gui(
                        lambda: self.progress_bar.setValue(int(done * 100))
                    ),
                )
            except (PortalError, OSError, ValueError, KeyError) as err:
                message = str(err)
                self._in_gui(lambda: self._publish_failed(message))
                return
            link = portal.url + placed["episodeLink"]
            self._in_gui(lambda: self._published(key, placed["video"]["id"], link))

        threading.Thread(target=work, daemon=True).start()

    def _published(self, key: str, video_id: int, link: str) -> None:
        QSettings().setValue(key, video_id)
        self.progress_bar.setVisible(False)
        QGuiApplication.clipboard().setText(link)
        self.status.showMessage(f"Published: {link} (link copied)", 15000)

    def _publish_failed(self, message: str) -> None:
        self.progress_bar.setVisible(False)
        self.status.clearMessage()
        self.toast.say_error(f"The video was not published: {message}")

    def _on_import_from_portal(self) -> None:
        self.caption_panel.commit_active_editor()
        video_id = (
            QSettings().value(self._portal_key()) if self.project.video_path else None
        )
        if not video_id:
            self.toast.say(
                "Publish this video to the portal first; its reviewed captions "
                "come back from there."
            )
            return
        portal = self._portal_or_say()
        if portal is None:
            return
        self.status.showMessage("Fetching captions from the portal…")

        def answered(data: dict | None = None, error: str = "") -> None:
            self.status.clearMessage()
            if data is None:
                self.toast.say_error(
                    f"Could not get the captions from the portal: {error}"
                )
            else:
                self.import_review_data(data)

        def work() -> None:
            try:
                data = portal.latest_captions(int(video_id))
            except (PortalError, OSError, ValueError) as err:
                message = str(err)
                self._in_gui(lambda: answered(error=message))
                return
            self._in_gui(lambda: answered(data))

        threading.Thread(target=work, daemon=True).start()

    def _on_render_all_clips(self) -> None:
        if not self.project.clips:
            self._say_there_are_no_clips()
        elif self.render_btn.isEnabled():
            self._keep_trim()
            self._render(self.project.clip_list())

    def _on_render_video_requested(self) -> None:
        self._render(None)

    def _render(self, clips: list[Clip] | None) -> None:
        """Render `clips` one after another, or what is open."""
        self.caption_panel.commit_active_editor()
        self.project.segments = list(self.caption_panel.segments)
        self._save_trim_points_to_project()
        # Keep sidecar file on disk synchronized so output and sidecar never diverge
        if self.project.get_default_sidecar_path():
            if not self._on_save_requested():
                return
        source_file = self.player.media_player.source().toLocalFile()
        if not source_file:
            self._say_what_is_missing()
            return
        if media.has_video(source_file) is False:
            self.toast.say(
                "This is an audio file, so there is no picture to put captions on. "
                "B-roll Reel… makes a video from it."
            )
            return

        if not self.project.segments:
            self._say_what_is_missing()
            return

        # Whatever the editor has been previewing all along.
        export_fmt = self._export_format()

        if clips is None:
            opened = self.project.clips
            name = opened[self.project.active_clip].name if opened else ""
            clips = [Clip(name, self.timeline.trim_start_ms, self.timeline.trim_end_ms)]
        duration_ms = self.timeline.duration_ms

        self.status.showMessage(
            f"Rendering {export_fmt} video with burned-in captions..."
        )
        self.render_btn.setEnabled(False)
        self.render_all_btn.setEnabled(False)
        self.render_btn.setText("Rendering...")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)

        params = {
            "inputVideo": str(Path(source_file).resolve()),
            "segments": [s.to_dict() for s in self.project.segments],
            "exportFormats": [export_fmt],
            "progressBar": self.project.style.progress_params(),
            "endText": self.project.style.end_params(),
            "cropStrategy": self._crop_mode(),
            "proofShortSide": self.proof_combo.currentData() or None,
            "introVideo": render_settings.bumper_path("intro") or None,
            "outroVideo": render_settings.bumper_path("outro") or None,
            "watermark": self.watermark_params(),
            "karaoke": self.project.style.karaoke,
            "multiline": self.project.style.multiline,
            "justifyLines": self.project.style.justify_lines,
            "fontName": self.project.style.font_name,
            "fontSize": self.project.style.font_size,
            "textColor": self.project.style.text_color,
            "highlightWordColor": self.project.style.highlight_color,
            "outlineColor": self.project.style.outline_color,
            "outlineWidth": self.project.style.outline_width,
            "backgroundBox": self.project.style.background_box,
            "positionOverrides": [o.to_dict() for o in self.project.position_overrides],
        }

        left = deque(clips)
        made: list[str] = []
        failed: list[str] = []

        def finish() -> None:
            self.render_btn.setEnabled(True)
            self.render_all_btn.setEnabled(True)
            self.render_btn.setText("Render")
            self.progress_bar.setVisible(False)
            if made:
                self.status.showMessage(f"Render complete: {', '.join(made)}", 8000)
            if failed:
                self.toast.say_error(f"The video was not rendered: {'; '.join(failed)}")

        def render_next() -> None:
            if self._closed:
                return
            if not left:
                finish()
                return
            clip = left.popleft()
            end_ms = duration_ms if clip.end_ms is None else clip.end_ms
            fut = self.core.call(
                "burn",
                params
                | {
                    "trimStartMs": clip.start_ms or 0,
                    "trimEndMs": max(0, duration_ms - end_ms),
                    "outputLabel": clip.name or None,
                },
            )

            def on_done(f) -> None:
                try:
                    res = f.result()
                    if isinstance(res, list) and res:
                        output_path = res[0].get("captionedVideo", "")
                        proof_path = res[0].get("proofVideo")
                        self._last_render = {
                            "video": output_path,
                            "proof": proof_path,
                            "format": export_fmt,
                        }
                        if proof_path:
                            output_path += f" (proof: {os.path.basename(proof_path)})"
                        made.append(output_path)
                except (RuntimeError, ValueError, OSError) as err:
                    failed.append(f"{clip.name}: {err}" if clip.name else str(err))
                self._in_gui(render_next)

            fut.add_done_callback(on_done)

        render_next()

    def _set_trim_start_here(self) -> None:
        if not self.timeline.duration_ms:
            return
        self.timeline.set_trim_start_at(self.player.media_player.position())
        self.status.showMessage(
            f"Trim start set to {self._format_trim_time(self.timeline.trim_start_ms)}",
            2000,
        )

    def _set_trim_end_here(self) -> None:
        if not self.timeline.duration_ms:
            return
        self.timeline.set_trim_end_at(self.player.media_player.position())
        self.status.showMessage(
            f"Trim end set to {self._format_trim_time(self.timeline.trim_end_ms)}",
            2000,
        )

    @staticmethod
    def _focused_edit(command_id: str):
        """Clipboard verb applied to whatever widget has focus.

        Cut/Copy/Paste/Select All belong to the focused line edit or text
        edit, not to a toolbar button, so there is no button to press.
        Widgets without the verb (labels, buttons) make it a no-op."""

        verb = {"select_all": "selectAll"}.get(command_id, command_id)

        def run() -> None:
            widget = QApplication.focusWidget()
            fn = getattr(widget, verb, None)
            if callable(fn):
                fn()

        return run

    def _toggle_zoom(self) -> None:
        """Window > Zoom: the Mac green-button fit, maximized or back to normal."""
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _build_menus(self) -> None:
        """Menu bar with the standard shortcuts. Each item presses the button it
        names, so that button's own enabled state decides whether it does anything."""
        panel = self.caption_panel
        self._menu_actions: list[QAction] = []
        for button, command_id in (
            (self.open_btn, "open_video"),
            (self.save_btn, "save_project"),
            (self.output_btn, "output_settings"),
            (self.render_btn, "render_video"),
            (self.thumb_btn, "extract_thumbnail"),
            (self.broll_btn, "broll_reel"),
        ):
            bind_button(button, command_id)
        bar = self.menuBar()
        theme.style(
            bar,
            "QMenuBar { background-color: $surface_panel; color: $text; } "
            "QMenuBar::item:selected { background-color: $surface_raised; } "
            "QMenu { background-color: $surface_raised; color: $text; } "
            "QMenu::item:selected { background-color: $accent_subtle; color: $accent_text; }",
        )

        def press(button: QPushButton):
            def run() -> None:
                if button.isEnabled():
                    button.click()

            return run

        def add(menu: QMenu, command_id: str, action, role=None) -> None:
            command = COMMANDS[command_id]
            item = QAction(labels.label(command.text), self)
            item.setObjectName(command.id)
            if command.key is not None:
                item.setShortcut(QKeySequence(command.key))
            if role is not None:
                item.setMenuRole(role)
            item.triggered.connect(lambda _checked=False: action())
            menu.addAction(item)
            self._menu_actions.append(item)

        file_menu = bar.addMenu("File")
        add(
            file_menu,
            "open_video",
            press(self.open_btn),
        )
        add(
            file_menu,
            "save_project",
            press(self.save_btn),
        )
        file_menu.addSeparator()
        add(file_menu, "import_transcript", self._on_import_transcript)
        file_menu.addSeparator()
        review = self.review_btn

        def with_captions(run):
            """Review works on an open video, as its button does."""
            return lambda: run() if review.isEnabled() else None

        for group in (
            (
                ("export_for_review", with_captions(self._on_export_for_review)),
                ("import_reviewed", with_captions(self._on_import_review)),
            ),
            (
                ("publish_to_portal", with_captions(self._on_publish_to_portal)),
                ("import_from_portal", with_captions(self._on_import_from_portal)),
            ),
            (
                (
                    "open_review_page",
                    lambda: QDesktopServices.openUrl(QUrl(REVIEW_PAGE_URL)),
                ),
            ),
        ):
            for command_id, run in group:
                add(file_menu, command_id, run)
                review.menu().addAction(self._menu_actions[-1])
            file_menu.addSeparator()
            if group[0][0] != "open_review_page":
                review.menu().addSeparator()
        add(
            file_menu,
            "settings",
            lambda: self.open_settings(),
            QAction.MenuRole.PreferencesRole,
        )
        add(
            file_menu,
            "quit",
            self.close,
            QAction.MenuRole.QuitRole,
        )

        edit_menu = bar.addMenu("Edit")
        for command_id in ("cut", "copy", "paste", "select_all"):
            add(edit_menu, command_id, self._focused_edit(command_id))
        edit_menu.addSeparator()
        add(
            edit_menu,
            "undo_project",
            self._undo_project,
        )
        add(
            edit_menu,
            "redo_project",
            self._redo_project,
        )
        add(edit_menu, "session_branches", self._show_history_branches)
        add(edit_menu, "add_caption", press(panel.btn_add_cue))

        view_menu = bar.addMenu("View")
        add(
            view_menu,
            "zoom_in",
            lambda: self.timeline_scroll.zoom_by(1.25),
        )
        add(
            view_menu,
            "zoom_out",
            lambda: self.timeline_scroll.zoom_by(0.8),
        )
        add(view_menu, "fit_timeline", self.timeline_scroll.fit)
        view_menu.addSeparator()
        add(view_menu, "command_palette", self.show_command_palette)

        playback_menu = bar.addMenu("Playback")
        for command_id, run in self.player.commands.items():
            if command_id in ("back_one_second", "previous_frame", "slower"):
                playback_menu.addSeparator()
            add(playback_menu, command_id, run)

        video_menu = bar.addMenu("Video")
        add(video_menu, "trim_start", press(self.player.mark_in_btn))
        add(video_menu, "trim_end", press(self.player.mark_out_btn))
        video_menu.addSeparator()
        for command_id, run in (
            ("new_clip", self._on_new_clip),
            ("next_clip", self._on_next_clip),
            ("rename_clip", self._on_rename_clip),
            ("remove_clip", self._on_remove_clip),
            ("render_all_clips", self._on_render_all_clips),
        ):
            add(video_menu, command_id, run)
        video_menu.addSeparator()
        add(video_menu, "output_settings", self._show_output_panel)
        add(video_menu, "render_video", press(self.render_btn))
        add(video_menu, "extract_thumbnail", press(self.thumb_btn))
        add(video_menu, "broll_reel", press(self.broll_btn))

        caption_menu = bar.addMenu("Captions")
        add(caption_menu, "transcribe", press(panel.btn_transcribe))
        add(caption_menu, "auto_dodge", press(panel.btn_autoplace))
        add(caption_menu, "fix_syllables", press(panel.btn_combine_syllables))
        add(caption_menu, "group_words", press(panel.btn_group_words))
        add(caption_menu, "fix_orphans", press(panel.btn_fix_orphans))
        caption_menu.addSeparator()
        add(caption_menu, "caption_start", press(panel.btn_mark_start))
        add(caption_menu, "caption_end", press(panel.btn_mark_end))
        add(caption_menu, "word_to_previous", press(panel.btn_shift_prev))
        add(caption_menu, "word_to_next", press(panel.btn_shift_next))
        add(caption_menu, "delete_empty", press(panel.btn_delete_empty))

        window_menu = bar.addMenu("Window")
        add(window_menu, "minimize", self.showMinimized)
        add(window_menu, "zoom_window", self._toggle_zoom)
        add(window_menu, "close_window", self._close_front_window)

        help_menu = bar.addMenu("Help")
        # AboutRole moves this to the app menu (Tekstitys) on macOS, the
        # standard place for About; elsewhere it stays here under Help.
        add(
            help_menu,
            "about",
            self._show_about,
            QAction.MenuRole.AboutRole,
        )
        add(help_menu, "whats_new", self.show_whats_new)
        # Moves to the app menu on macOS. Only a bundle that carries Sparkle and
        # its keys shows it; a dev checkout has nothing to update.
        add(
            help_menu,
            "check_for_updates",
            updates.shared().check,
            QAction.MenuRole.ApplicationSpecificRole,
        )
        self._menu_actions[-1].setVisible(updates.shared().available())
        add(help_menu, "test_versions", self._toggle_test_versions)
        self.test_versions_action = self._menu_actions[-1]
        self.test_versions_action.setCheckable(True)
        self.test_versions_action.setChecked(updates.test_versions())
        self.test_versions_action.setVisible(updates.shared().available())
        QTimer.singleShot(0, updates.shared().start)

    def _toggle_test_versions(self) -> None:
        self._set_test_versions(not updates.test_versions())

    def _set_test_versions(self, on: bool) -> None:
        """Chosen in the menu, the palette or Settings; all of them show it."""
        updates.set_test_versions(on)
        self.test_versions_action.setChecked(on)
        if self.settings_window is not None:
            self.settings_window.test_versions.setChecked(on)

    def show_command_palette(self) -> None:
        """Cmd/Ctrl+K: jump to a caption or run a menu action."""
        if getattr(self, "_palette", None) is None:
            self._palette = CommandPalette(
                self,
                lambda: self.project.segments,
                lambda: action_rows(self._menu_actions),
                self._on_segment_selected,
                self.player.media_player.position,
            )
        self._palette.open_palette()

    def _show_about(self) -> None:
        """About Tekstitys: name, running version, what the app is for."""
        # The packaged bundle version wins: a release tag can be newer than
        # the latest changelog heading, and users should see the version they
        # installed. The changelog is the development fallback.
        current = whatsnew.packaged_version() or whatsnew.current_version(
            self._whats_new_entries()
        )
        if current and not current.startswith("v"):
            current = f"v{current}"
        version = f"<p>Version {current}</p>" if current else ""
        QMessageBox.about(
            self,
            "About Tekstitys",
            "<b>Tekstitys</b>"
            f"{version}"
            "<p>Drop a video, get perfect captions. Transcription, styling "
            "and rendering all run locally on this Mac.</p>"
            '<p>Based on <a href="https://github.com/riseandignite/capslap">'
            "CapSlap</a> by Nikita Kryzhanouski and contributors. Both are under "
            "the MIT License.</p>",
        )

    def _whats_new_entries(self) -> list:
        path = whatsnew.changelog_path()
        if path is None:
            return []
        return whatsnew.parse_changelog(path.read_text(encoding="utf-8"))

    def _whats_new_html(self, entries: list) -> str:
        parts = []
        for version, items in entries:
            if not items:
                continue
            bullets = "".join(f"<li>{whatsnew.note_html(item)}</li>" for item in items)
            parts.append(f"<h3>{whatsnew.shown_name(version)}</h3><ul>{bullets}</ul>")
        return "".join(parts)

    def _open_whats_new(self, current: str, entries: list) -> None:
        dialog = WhatsNewDialog(
            f"What's New in Tekstitys {current}", self._whats_new_html(entries), self
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def show_whats_new(self) -> None:
        """Help -> What's New: the full changelog, always reachable."""
        entries = self._whats_new_entries()
        current = whatsnew.current_version(entries)
        if current is None:
            self.toast.say("This build has no release notes.")
            return
        self._open_whats_new(whatsnew.shown_name(current), entries)
        QSettings().setValue(whatsnew.QSETTINGS_KEY, current)

    def _maybe_show_whats_new(self) -> None:
        """On startup, show only versions the user has not been shown yet."""
        entries = self._whats_new_entries()
        current = whatsnew.current_version(entries)
        if current is None:
            return
        last_seen = str(QSettings().value(whatsnew.QSETTINGS_KEY, "", type=str))
        # First run of this feature (or a fresh install): show only the
        # current version's notes, not the whole history - everything else
        # is from before the user ever ran the app.
        unseen = (
            entries[:1]
            if not last_seen
            else whatsnew.unseen_entries(entries, last_seen)
        )
        if not unseen:
            return
        self._open_whats_new(whatsnew.shown_name(current), unseen)
        QSettings().setValue(whatsnew.QSETTINGS_KEY, current)

    def _build_timeline_toolbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        self.edit_group = QButtonGroup(self)
        modes = {
            "regular": (
                "Regular edit",
                "Drag a caption's edge to retime it; a boundary shared with "
                "a neighbour moves both sides",
            ),
            "rolling": (
                "Rolling edit",
                "Drag the splice between two captions: one grows as the other shrinks",
            ),
        }
        joined = QHBoxLayout()
        joined.setSpacing(0)
        for mode, button in zip(modes, segments(list(modes.values()))):
            button.setChecked(mode == self.timeline.edit_mode)
            button.clicked.connect(
                lambda _checked=False, m=mode: self.timeline.set_edit_mode(m)
            )
            self.edit_group.addButton(button)
            joined.addWidget(button)
        row.addLayout(joined)
        # A tab for each clip. They share the captions; the trim marks are each
        # clip's own.
        self.clip_tabs = ClipTabs(self)
        self.clip_tabs.currentChanged.connect(self._on_clip_chosen)
        self.clip_tabs.rename_requested.connect(self._on_rename_clip)
        self.clip_tabs.remove_requested.connect(self._on_remove_clip)
        row.addSpacing(10)
        row.addWidget(self.clip_tabs)
        self.new_clip_btn = QPushButton(labels.label("New clip"))
        self.render_all_btn = QPushButton(labels.label("Render all"))
        for button, command_id, run in (
            (self.new_clip_btn, "new_clip", self._on_new_clip),
            (self.render_all_btn, "render_all_clips", self._on_render_all_clips),
        ):
            theme.style(button, SMALL_QSS)
            button.setFixedHeight(ROW_HEIGHT)
            button.setToolTip(tooltip(command_id))
            bind_button(button, command_id)
            button.clicked.connect(run)
            row.addWidget(button)
        self.render_all_btn.setVisible(False)
        row.addStretch()
        for label, tip, action in (
            ("−", "Zoom out", lambda: self.timeline_scroll.zoom_by(0.8)),
            ("Fit", "Show the whole video", self.timeline_scroll.fit),
            ("+", "Zoom in", lambda: self.timeline_scroll.zoom_by(1.25)),
        ):
            button = QPushButton(label)
            theme.style(button, SMALL_QSS)
            button.setFixedHeight(ROW_HEIGHT)
            button.setToolTip(tip)
            button.clicked.connect(action)
            row.addWidget(button)
        return row

    def _set_caption_start_here(self) -> None:
        pos = self.player.media_player.position()
        if not self.caption_panel.set_active_start(pos):
            self.status.showMessage("Select a caption to set its start", 2000)
            return
        self.status.showMessage(f"Caption start set to {format_timestamp(pos)}", 2000)

    def _set_caption_end_here(self) -> None:
        pos = self.player.media_player.position()
        if not self.caption_panel.set_active_end(pos):
            self.status.showMessage("Select a caption to set its end", 2000)
            return
        self.status.showMessage(f"Caption end set to {format_timestamp(pos)}", 2000)

    @staticmethod
    def _format_trim_time(ms: int) -> str:
        return f"{ms // 60000:02d}:{(ms // 1000) % 60:02d}.{(ms % 1000) // 100}"

    def _sync_play_range(self) -> None:
        """Give the player the timeline's trim, so Stop and playback respect it."""
        self.player.set_play_range(
            self.timeline.trim_start_ms, self.timeline.trim_end_ms
        )

    def _on_duration_changed(self, duration_ms: int) -> None:
        self.timeline.set_duration(duration_ms)
        if (
            self.project.trim_start_ms is not None
            and self.project.trim_end_ms is not None
        ):
            self.timeline.set_trim_range(
                self.project.trim_start_ms, self.project.trim_end_ms
            )
        self._sync_play_range()
        self._show_clips()
        if self.project.video:
            self.project.video.duration_sec = max(0, duration_ms) / 1000.0
        history = self._histories.get(self._history_key())
        if duration_ms > 0 and history and not self._history_loading:
            self.project.ensure_position()
            history.settle(self._snapshot())

    def _save_trim_points_to_project(self) -> None:
        if not self.timeline.duration_ms:
            return  # not known yet, and nobody can have moved the marks
        self.project.trim_start_ms = self.timeline.trim_start_ms
        self.project.trim_end_ms = self.timeline.trim_end_ms

    def _on_auto_place_requested(self) -> None:
        if not self.project.segments:
            self._say_what_is_missing()
            return

        source_file = self.player.media_player.source().toLocalFile()
        if not source_file:
            return

        blocked_bands: list[tuple[float, float]] = []
        for plat_id in self.caption_panel.active_safe_platforms:
            plat = SAFE_PLATFORMS.get(plat_id)
            if plat:
                for reg in plat.regions:
                    blocked_bands.append((reg.top, reg.top + reg.height))

        export_fmt = self._export_format()

        self.status.showMessage("Running automatic caption placement via Rust core...")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)

        params = {
            "inputVideo": str(Path(source_file).resolve()),
            "segments": [s.to_dict() for s in self.project.segments],
            "exportFormat": export_fmt,
            "cropStrategy": self._crop_mode(),
            "karaoke": self.project.style.karaoke,
            "multiline": self.project.style.multiline,
            "justifyLines": self.project.style.justify_lines,
            "fontName": self.project.style.font_name,
            "fontSize": self.project.style.font_size,
            "textColor": self.project.style.text_color,
            "highlightWordColor": self.project.style.highlight_color,
            "outlineColor": self.project.style.outline_color,
            "outlineWidth": self.project.style.outline_width,
            "backgroundBox": self.project.style.background_box,
            "blockedBands": blocked_bands,
        }

        fut = self.core.call("autoPlaceCaptions", params)

        def on_done(f):
            try:
                res = f.result()
                overrides_data = res.get("positionOverrides", [])
                moved = res.get("moved", 0)
                from app.models.captions import PositionOverride

                def apply_placement():
                    if self.project.video_path != source_file:
                        return
                    self.project.position_overrides = [
                        PositionOverride.from_dict(o) for o in overrides_data
                    ]
                    self.project.is_dirty = True
                    self.schedule_preview_layout()

                self._in_gui(apply_placement)
                self._in_gui(lambda: self.progress_bar.setVisible(False))
                self._in_gui(
                    lambda: self.status.showMessage(
                        f"Auto Dodge complete: moved {moved} captions.", 4000
                    ),
                )
                self._in_gui(self.schedule_preview_layout)
            except (RuntimeError, ValueError, OSError) as err:
                err_msg = str(err)
                self._in_gui(lambda: self.progress_bar.setVisible(False))
                self._in_gui(
                    lambda msg=err_msg: self.toast.say_error(
                        f"The captions were not moved: {msg}"
                    ),
                )

        fut.add_done_callback(on_done)

    def open_settings(self, pane: str | None = None) -> None:
        """The one Settings window, on `pane` or where it was left."""
        if self.settings_window is None:
            self.settings_window = SettingsWindow(self.core, parent=self)
            self.settings_window.engine_changed.connect(self._choose_backend)
            self.settings_window.video_changed.connect(self._show_video_settings)
            self.settings_window.test_versions_chosen.connect(self._set_test_versions)
        self.settings_window.open_pane(pane)

    def _choose_backend(self, backend: str) -> None:
        combo = self.caption_panel.combo_transcription_backend
        combo.setCurrentIndex(max(0, combo.findData(backend)))

    def _close_front_window(self) -> None:
        """Close window means the one in front: on a Mac the menu, and so its
        key, is this window's also while Settings is in front."""
        if self.settings_window is not None and self.settings_window.isActiveWindow():
            self.settings_window.close()
        else:
            self.close()

    def _on_transcription_backend_changed(self, backend: str) -> None:
        QSettings().setValue("transcription/backend", backend)
        if self.settings_window is not None:
            self.settings_window.set_engine(backend)
        is_orukeet = backend == "orukeet"
        self.caption_panel.combo_transcription_style.setEnabled(is_orukeet)
        self.caption_panel.combo_transcription_style.setToolTip(
            "Verbatim keeps filler words and repetitions. Edited asks Orukeet "
            "for a cleaner transcript."
            if is_orukeet
            else "Whisper uses its standard transcription; filler editing is an Orukeet option."
        )
        self.caption_panel.btn_orukeet_settings.setText(
            "Orukeet" if is_orukeet else "Whisper"
        )
        self.caption_panel.btn_transcribe.setToolTip(
            f"Transcribe audio locally with {'Orukeet' if is_orukeet else 'Whisper'}"
        )

    def _on_transcribe_requested(self) -> None:
        source_file = self.player.media_player.source().toLocalFile()
        if not source_file:
            self._say_what_is_missing()
            return

        # A long episode is transcribed a part at a time, between the I and O marks.
        plan = transcribe_range.plan(
            self.timeline.duration_ms,
            self.timeline.trim_start_ms,
            self.timeline.trim_end_ms,
        )
        if plan.kind == "ask":
            self.toast.say(
                transcribe_range.ask_text(plan.duration_ms),
                action=("Import transcript…", self._on_import_transcript),
                duration_ms=20000,
            )
            return

        backend = str(self.caption_panel.combo_transcription_backend.currentData())
        provider_label = f"local {backend.title()}"
        part = (
            f", {transcribe_range.clock(plan.start_ms)}"
            f"–{transcribe_range.clock(plan.end_ms)}"
            if plan.kind == "range"
            else ""
        )
        self.status.showMessage(
            f"Transcribing audio via Rust core ({provider_label}{part})..."
        )
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)

        params = {
            "inputVideo": str(Path(source_file).resolve()),
            "transcriptionBackend": backend,
            "whisperModel": str(
                QSettings().value("transcription/whisper_model", "tiny", type=str)
            ),
            "exportFormats": [self._export_format()],
            "karaoke": self.project.style.karaoke,
            # Orukeet returns phrase timing; retain those phrase segments as
            # the caption cues rather than inventing word-level timestamps.
        }
        if backend == "orukeet":
            params["keepFillers"] = bool(
                self.caption_panel.combo_transcription_style.currentData()
            )
        if plan.kind == "range":
            params["transcribeStartMs"] = plan.start_ms
            params["transcribeEndMs"] = plan.end_ms

        fut = self.core.call("transcribe", params)

        def on_done(f):
            try:
                res = f.result()
                transcription = res.get("transcription", {})
                segments_raw = transcription.get("segments", [])
                new_segs = [CaptionSegment.from_dict(s) for s in segments_raw]
                new_segs = combine_separated_syllables(new_segs)
                new_segs = apply_orphan_rules(new_segs)
                # Whisper cues run long; break them into readable blocks.
                new_segs = chunk_long_segments(
                    new_segs,
                    max_words=int(
                        QSettings().value(
                            "transcription/max_caption_words",
                            DEFAULT_MAX_CAPTION_WORDS,
                            type=int,
                        )
                    ),
                )
                count = len(new_segs)
                # Orukeet counted from the start of the part it was given.
                part = (
                    transcribe_range.shifted(new_segs, plan.start_ms)
                    if plan.kind == "range"
                    else new_segs
                )

                def apply() -> None:
                    # A result for an older source must not replace this project.
                    if self.project.video_path != source_file:
                        return
                    # The cues already there are read on the GUI thread.
                    result = part
                    if plan.kind == "range":
                        result = transcribe_range.merged(
                            list(self.caption_panel.segments),
                            part,
                            plan.start_ms,
                            plan.end_ms,
                        )
                    self.progress_bar.setVisible(False)
                    self.set_caption_segments(result)
                    self.project.is_dirty = True
                    self.status.showMessage(
                        f"Transcription finished: {count} segments.", 4000
                    )

                self._in_gui(apply)
            except (RuntimeError, ValueError, OSError) as err:
                err_msg = str(err)
                self._in_gui(lambda: self.progress_bar.setVisible(False))
                self._in_gui(
                    lambda msg=err_msg: self.toast.say_error(
                        f"The speech was not transcribed: {msg}"
                    ),
                )

        fut.add_done_callback(on_done)

    def _on_core_progress(self, req_id: str, status: str, progress: float) -> None:
        if isinstance(status, (int, float)) and isinstance(progress, str):
            status, progress = progress, status

        try:
            val = float(progress)
            if val < 0.0:
                self.progress_bar.setRange(0, 0)
                self.progress_bar.setVisible(True)
                pct_str = ""
            else:
                if 0.0 < val <= 1.0:
                    val = val * 100.0
                pct_val = max(0, min(100, int(round(val))))
                pct_str = f"{pct_val}%"
                self.progress_bar.setRange(0, 100)
                self.progress_bar.setValue(pct_val)
                self.progress_bar.setVisible(True)
        except (ValueError, TypeError):
            pct_str = ""

        prefix = f"Core [{req_id[:6]}]" if req_id else "Core"
        if pct_str and pct_str not in str(status):
            display_msg = f"{prefix}: {pct_str} — {status}"
        else:
            display_msg = f"{prefix}: {status}"

        self.status.showMessage(display_msg, 4000)

        if (
            not self.render_btn.isEnabled()
            and "render" in self.render_btn.text().lower()
            and pct_str
        ):
            self.render_btn.setText(f"Rendering ({pct_str})...")

    _gui_process = None
    _core_process = None

    def _update_telemetry(self) -> None:
        # The label is kept for debugging and is in no layout, so this normally
        # stops here: no psutil import, no process queries every second.
        if not self.perf_lbl.isVisible():
            return
        import psutil

        if self._gui_process is None:
            self._gui_process = psutil.Process(os.getpid())
        gui_rss = self._gui_process.memory_info().rss / (1024 * 1024)

        core_rss = 0.0
        if self.core.proc and self.core.proc.poll() is None:
            try:
                if (
                    self._core_process is None
                    or self._core_process.pid != self.core.proc.pid
                ):
                    self._core_process = psutil.Process(self.core.proc.pid)
                core_rss = self._core_process.memory_info().rss / (1024 * 1024)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        total_rss = gui_rss + core_rss
        avg_seek = (
            sum(self._seek_latencies) / len(self._seek_latencies)
            if self._seek_latencies
            else 0.0
        )

        self.perf_lbl.setText(
            f"PySide6 GUI RSS : {gui_rss:6.2f} MB\n"
            f"Rust Core RSS   : {core_rss:6.2f} MB\n"
            f"Total RSS       : {total_rss:6.2f} MB\n"
            f"Last Seek Lat   : {self._seek_latencies[-1] if self._seek_latencies else 0.0:6.1f} ms\n"
            f"Avg Seek (10)   : {avg_seek:6.1f} ms"
        )

    def _on_seek_latency(self, latency_ms: float) -> None:
        self._seek_latencies.append(latency_ms)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        self.open_dropped([url.toLocalFile() for url in event.mimeData().urls()])

    def open_dropped(self, paths: list[str]) -> None:
        """A video, a transcript for the video that is open, or one of each."""
        there = [p for p in paths if p and os.path.exists(p)]
        transcripts = [p for p in there if p.lower().endswith(transcript.SUFFIXES)]
        video = next((p for p in there if p not in transcripts), None)
        if video:
            self.load_video(video)
            if self.project.video_path != video:
                return  # the person kept the one that was open
        if transcripts and self.project.video_path:
            self.import_transcript_file(transcripts[0])
        elif transcripts:
            self._say_what_is_missing()

    def open_file_dialog(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Video",
            "",
            OPEN_FILES,
        )
        if file_path:
            self.load_video(file_path)

    def _apply_frame_rate(self, fps: float) -> None:
        if not self._closed:
            self.player.set_frame_rate(fps)

    def load_video(self, file_path: str) -> None:
        if self._broll_cancel is not None:
            self.toast.say(
                "A B-roll reel is being made. Cancel it to open another video.",
                action=("Cancel B-roll", self._cancel_broll),
            )
            return
        if not self._confirm_unsaved():
            return
        if not Path(file_path).is_file():
            self.toast.say_error(
                f"{Path(file_path).name} is not there any more. "
                "It may have been moved or deleted."
            )
            return
        self._history_loading = True
        try:
            self._show_video(file_path)
        finally:
            self._history_loading = False
        # Opening a source loads its saved state, even after Discard. Older
        # branches stay reachable, but must not silently replace that state.
        self.project.is_dirty = False
        self._record_history()

        self.setWindowTitle(f"Tekstitys — {os.path.basename(file_path)}")
        self.meta_lbl.setText(
            f"File: {os.path.basename(file_path)}\n"
            f"Path: {file_path}\n"
            f"Size: {os.path.getsize(file_path) / (1024 * 1024):.1f} MB"
        )
        if self.project.unreadable:
            self.toast.say_error(
                f"The captions saved for {os.path.basename(file_path)} could not be "
                "read, so none are shown. Saving will not replace that file, "
                f"{self.project.unreadable.name}: it is kept under another name."
            )
        elif not self.project.segments:
            self._offer_transcript_beside(file_path)

    def _show_video(self, file_path: str) -> None:
        self.status.showMessage(f"Loading video: {os.path.basename(file_path)}...")
        self.timeline.reset_trim_range()
        self._sync_play_range()
        self.player.load_video(file_path)
        self._frame_rate_probe.start(file_path)
        self.thumb_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        self.review_btn.setEnabled(True)
        self.broll_btn.setEnabled(True)
        self.render_btn.setEnabled(True)

        self.project.load_video(file_path, {})
        self._apply_bug()  # this video may have the logo turned off
        try:
            self.project.load_sidecar()
        except UnreadableCaptions:
            pass  # load_video says so when the window is ready
        if self.project.segments:
            self._restore_thumbnail()
            self.set_caption_segments(self.project.segments)
            if self.project.style:
                self.caption_panel.set_style(self.project.style)
                self.player.canvas.set_style(self.project.style)
            self.status.showMessage(
                f"Loaded sidecar with {len(self.project.segments)} captions."
            )
        else:
            def_style = self.caption_panel.preset_manager.get_default_style()
            if def_style:
                self.caption_panel.set_style(def_style)
                self.player.canvas.set_style(def_style)
                self.project.style = def_style
            self.set_caption_segments([])
            self.status.showMessage(
                "Video loaded. Click 'Transcribe Audio' or '+ Add' to create captions.",
                5000,
            )

        if (
            self.project.trim_start_ms is not None
            and self.project.trim_end_ms is not None
        ):
            self.timeline.set_trim_range(
                self.project.trim_start_ms, self.project.trim_end_ms
            )
            self._sync_play_range()
        self._show_clips()

        # Trigger initial position sync
        self._on_position_changed(0)
        if not self.project.segments or self.project.thumbnail.get("timeMs") is None:
            self.trigger_extract_thumbnail(mark_changed=False)

    def trigger_extract_thumbnail(
        self, time_ms: int | None = None, mark_changed: bool | None = None
    ) -> None:
        """Take the frame under the playhead (or at `time_ms`) into the thumbnail."""
        video_path = self.player.media_player.source().toLocalFile()
        if not video_path and self.project.video_path:
            video_path = self.project.video_path
        if not video_path:
            return
        # A capture at the playhead, or a suggestion picked, is a change to the
        # project; restoring a saved frame at its saved time is not.
        if mark_changed is None:
            mark_changed = time_ms is None
        if time_ms is None:
            time_ms = self.player.media_player.position()
        self.status.showMessage("Capturing frame...")
        self.thumb_btn.setEnabled(False)
        fut = self.core.call(
            "extractFrame",
            {"videoPath": str(Path(video_path).resolve()), "timeMs": time_ms},
        )

        def on_done(f):
            try:
                res = f.result()
                data_uri = res.get("imageData", "")
                raw_bytes = (
                    base64.b64decode(data_uri.split(",", 1)[1])
                    if "," in data_uri
                    else b""
                )
                image = QImage.fromData(raw_bytes)

                def show_frame(img=image):
                    self.thumb_btn.setEnabled(True)
                    if img.isNull():
                        self.status.showMessage("No frame at the playhead", 3000)
                        return
                    self.thumbnail_panel.set_frame(img, time_ms)
                    if mark_changed:
                        self._on_thumbnail_changed()
                    self.status.showMessage(
                        f"Frame captured at {format_timestamp(time_ms)}", 3000
                    )

                self._in_gui(show_frame)
            except (RuntimeError, ValueError, OSError) as err:
                err_msg = str(err)

                def reset_err(msg=err_msg):
                    self.thumb_btn.setEnabled(True)
                    self.toast.say_error(f"Could not get the frame: {msg}")

                self._in_gui(reset_err)

        fut.add_done_callback(on_done)

    def _suggest_frames(self) -> None:
        """Scan the video for expressive frames on a worker thread, then show them."""
        video_path = self.project.video_path
        if not video_path:
            self.status.showMessage("Open a video first", 3000)
            return
        if not vision_frames.HAS_VISION:
            self.status.showMessage("Frame suggestions need macOS (Apple Vision)", 4000)
            return
        self.thumbnail_panel.set_scanning(True, 0.0)

        def run() -> None:
            try:
                frames = vision_frames.scan_frames(
                    video_path,
                    progress=lambda fraction: self._in_gui(
                        lambda f=fraction: self.thumbnail_panel.set_scanning(True, f)
                    ),
                )
            except Exception as err:  # Vision can fail in many ways; show them all
                message = str(err)
                self._in_gui(lambda: self._suggest_failed(message))
                return
            self._in_gui(lambda: self.thumbnail_panel.show_suggestions(frames))

        threading.Thread(target=run, daemon=True).start()

    def _suggest_failed(self, message: str) -> None:
        self.thumbnail_panel.set_scanning(False)
        self.toast.say_error(f"Could not look for frames: {message}")

    def _on_thumbnail_changed(self) -> None:
        self.project.thumbnail = self.thumbnail_panel.state()
        self.project.is_dirty = True
        self._record_history()

    def _restore_thumbnail(self) -> None:
        """Show the thumbnail the project was saved with: its headline, and its frame."""
        self.thumbnail_panel.load_state(self.project.thumbnail)
        self.project.thumbnail = self.thumbnail_panel.state() or self.project.thumbnail
        time_ms = self.project.thumbnail.get("timeMs")
        if time_ms is not None and self.project.video_path:
            self.trigger_extract_thumbnail(int(time_ms))

    def _save_thumbnail(self, image) -> None:
        if image is None or image.isNull():
            return
        video_path = self.project.video_path or ""
        default = (
            str(Path(video_path).with_suffix("")) + ".thumbnail.png"
            if video_path
            else "thumbnail.png"
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Save thumbnail", default, "PNG image (*.png)"
        )
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if image.save(path, "PNG"):
            self.status.showMessage(f"Thumbnail saved: {Path(path).name}", 4000)
        else:
            self.toast.say_error(f"The thumbnail was not saved to {path}.")

    def closeEvent(self, event) -> None:
        if not self._confirm_unsaved():
            event.ignore()
            return
        if self.settings_window is not None:
            self.settings_window.close()
        # Nothing of this window should fire after it is gone.
        self._cancel_broll()
        self._closed = True
        self._frame_rate_probe.cancel()
        self.perf_timer.stop()
        self._layout_timer.stop()
        self._layer_timer.stop()
        self.caption_panel.proofreader.close()
        self.player.release()
        self.core.close()
        super().closeEvent(event)
