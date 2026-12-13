"""The one place that pins the keys chosen for the app, on purpose.

Everything else refers to commands by id (app/shortcuts.py). Rebinding a key
means editing the registry and this table; no other test names a key.
"""

import pytest
from PySide6.QtGui import QAction, QKeySequence

from app.shortcuts import COMMANDS, shortcut_label
from app.views.command_palette import action_rows
from app.views.main_window import MainWindow

# The owner's own choices (not the platform's standard ones).
PINNED = {
    "add_caption": "Ctrl+Shift+N",
    "render_video": "Ctrl+R",
    "extract_thumbnail": "Ctrl+Shift+T",
    "broll_reel": "Ctrl+Shift+B",
    "fit_timeline": "Ctrl+0",
    "command_palette": "Ctrl+K",
    "transcribe": "Ctrl+T",
    "auto_dodge": "Ctrl+Shift+D",
    "minimize": "Ctrl+M",
}
STANDARD = {
    "open_video": QKeySequence.StandardKey.Open,
    "save_project": QKeySequence.StandardKey.Save,
    "quit": QKeySequence.StandardKey.Quit,
    "cut": QKeySequence.StandardKey.Cut,
    "copy": QKeySequence.StandardKey.Copy,
    "paste": QKeySequence.StandardKey.Paste,
    "select_all": QKeySequence.StandardKey.SelectAll,
    "undo_project": QKeySequence.StandardKey.Undo,
    "redo_project": QKeySequence.StandardKey.Redo,
    "zoom_in": QKeySequence.StandardKey.ZoomIn,
    "zoom_out": QKeySequence.StandardKey.ZoomOut,
    "transcription_settings": QKeySequence.StandardKey.Preferences,
    "close_window": QKeySequence.StandardKey.Close,
}


@pytest.fixture
def window(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    return w


def _menu_actions(window):
    for menu_action in window.menuBar().actions():
        for action in menu_action.menu().actions():
            if not action.isSeparator():
                yield action


def test_the_owners_keys_are_pinned(window):
    for command_id, key in PINNED.items():
        action = window.findChild(QAction, command_id)
        assert action is not None, command_id
        assert action.shortcut() == QKeySequence(key), command_id


def test_standard_keys_follow_the_platform(window):
    for command_id, key in STANDARD.items():
        action = window.findChild(QAction, command_id)
        assert action is not None, command_id
        assert action.shortcut() == QKeySequence(key), command_id


def test_commands_without_a_key_stay_without_one(window):
    keyed = set(PINNED) | set(STANDARD)
    for command_id in COMMANDS.keys() - keyed:
        assert window.findChild(QAction, command_id).shortcut().isEmpty(), command_id


def test_every_menu_action_is_a_registered_command(window):
    for action in _menu_actions(window):
        assert action.objectName() in COMMANDS, action.text()
        assert action.text() == COMMANDS[action.objectName()].text


def test_every_registered_command_is_in_the_menu(window):
    in_menu = {a.objectName() for a in _menu_actions(window)}
    assert in_menu == set(COMMANDS)


def test_palette_hints_are_the_menus_own_shortcuts(window):
    rows = [r for r in action_rows(window._menu_actions)]
    assert rows
    for row in rows:
        action = window.findChild(QAction, row.id)
        assert row.hint == action.shortcut().toString(
            QKeySequence.SequenceFormat.NativeText
        ), row.id


def test_the_save_tooltip_shows_the_registry_shortcut(window):
    tip = window.save_btn.toolTip()
    assert f"({shortcut_label('save_project')})" in tip
    assert "[" not in tip
    assert "Cmd+S" not in tip  # no hand-written key
