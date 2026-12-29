"""The tabs over the timeline: one for each clip of the open video."""

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QMenu, QTabBar, QWidget

from app import labels
from app.shortcuts import COMMANDS

_MAX_TAB_PX = 180


class ClipTabs(QTabBar):
    rename_requested = Signal()
    remove_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAccessibleName("Clips")
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)
        self.tabBarDoubleClicked.connect(self._rename)
        self.show_clips(["Whole video"], 0)

    def show_clips(self, names: list[str], current: int) -> None:
        """These names, `current` open. Tells nobody: the project knows already."""
        with QSignalBlocker(self):
            while self.count() > len(names):
                self.removeTab(self.count() - 1)
            for index, name in enumerate(names):
                if index == self.count():
                    self.addTab(name)
                self.setTabText(index, name)
                self.setTabToolTip(index, name)
            self.setCurrentIndex(current)

    def tabSizeHint(self, index: int):  # type: ignore[override]
        size = super().tabSizeHint(index)
        size.setWidth(min(size.width(), _MAX_TAB_PX))
        return size

    def _rename(self, index: int) -> None:
        if index >= 0:
            self.rename_requested.emit()

    def _show_menu(self, where) -> None:
        index = self.tabAt(where)
        if index < 0:
            return
        self.setCurrentIndex(index)
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for command_id, signal in (
            ("rename_clip", self.rename_requested),
            ("remove_clip", self.remove_requested),
        ):
            action = menu.addAction(labels.label(COMMANDS[command_id].text))
            action.triggered.connect(lambda _checked=False, s=signal: s.emit())
        menu.popup(self.mapToGlobal(where))
