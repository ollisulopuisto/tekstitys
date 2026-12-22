"""The release notes, in a window that scrolls however long they are."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


class WhatsNewDialog(QDialog):
    def __init__(self, title: str, html: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.notes = QTextBrowser()
        self.notes.setHtml(html)
        self.notes.setAccessibleName("Release notes")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.notes)
        layout.addWidget(buttons)
        # A fixed, comfortable size that still fits a small screen.
        room = self.screen().availableGeometry()
        self.resize(min(560, room.width() - 80), min(520, room.height() - 120))
