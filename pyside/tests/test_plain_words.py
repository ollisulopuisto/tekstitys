"""Words from outside (a client's, another server's) are never shown as markup.

Qt takes a text that looks like HTML for HTML, and a message box opens the links
in it, programs on this computer too."""

import ast
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox

from app.views.main_window import MainWindow

APP = Path(__file__).resolve().parents[1] / "app"
LINK = '<a href="file:///Applications/Calculator.app">Open</a>'


def test_a_clients_review_is_shown_as_it_was_written(qtbot, monkeypatch):
    shown = []

    def run(box):
        shown.append((box.text(), box.textFormat()))

    monkeypatch.setattr(QMessageBox, "exec", run)
    window = MainWindow()
    qtbot.addWidget(window)
    window._show_review_comments(f"From {LINK}", [(1, LINK, LINK)])
    ((text, how),) = shown
    assert text.count(LINK) == 3
    assert how == Qt.TextFormat.PlainText
    window.close()


def fixed(text: ast.expr) -> bool:
    return isinstance(text, ast.Constant)


def test_a_ready_made_message_box_shows_only_fixed_words():
    """QMessageBox.information and its like cannot be told to show plain text."""
    ready_made = ("information", "warning", "critical", "question")
    calls, odd = 0, []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ready_made
                and ast.unparse(node.func.value) == "QMessageBox"
            ):
                calls += 1
                if not all(fixed(text) for text in node.args[1:3]):
                    odd.append(f"{path.name}:{node.lineno}")
    assert calls and odd == []


@pytest.fixture
def refusing_portal():
    from app.portal_client import Portal, PortalError

    class Refuses(Portal):
        def series(self):
            raise PortalError(f"Portal: {LINK} (500)")

    return Refuses


def test_what_a_server_says_is_shown_as_it_was_written(
    qtbot, monkeypatch, refusing_portal
):
    from app.views import portal_dialog

    monkeypatch.setattr(portal_dialog, "Portal", refusing_portal)
    portal = refusing_portal("https://portal.example.com", "t")
    dialog = portal_dialog.PublishDialog(portal, "", "9:16", "Jakso")
    qtbot.addWidget(dialog)
    saying = [label for label in dialog.findChildren(QLabel) if LINK in label.text()]
    assert [label.textFormat() for label in saying] == [Qt.TextFormat.PlainText]
