"""The one place that pins the keys chosen for the app, on purpose.

Everything else refers to commands by id (app/shortcuts.py). Rebinding a key
means editing the registry and this table; no other test names a key.
"""

import pytest
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractButton, QCheckBox

from app import labels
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
# Plain keys, as in video editors: they work in the window while nobody types.
PLAIN = {
    "play_pause": "Space",
    "back_one_second": "Left",
    "forward_one_second": "Right",
    "previous_frame": "-",
    "next_frame": "+",
    "slower": "[",
    "faster": "]",
    "trim_start": "I",
    "trim_end": "O",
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
    "settings": QKeySequence.StandardKey.Preferences,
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
        assert action.text() == labels.label(COMMANDS[action.objectName()].text)


def test_every_registered_command_is_in_the_menu(window):
    in_menu = {a.objectName() for a in _menu_actions(window)}
    assert in_menu == set(COMMANDS)


def test_palette_hints_are_the_registrys_own_shortcuts(window):
    rows = [r for r in action_rows(window._menu_actions)]
    assert rows
    for row in rows:
        assert row.hint == shortcut_label(row.id), row.id


def test_every_plain_key_in_the_window_belongs_to_a_command(window):
    """A key nobody can look up is a hidden command."""
    keys = {s.key().toString() for s in window.findChildren(QShortcut)}
    assert keys == set(PLAIN.values())
    named = {c.id: c.plain_key for c in COMMANDS.values() if c.plain_key}
    assert named == PLAIN


def test_a_plain_key_is_not_bound_in_the_menu(window):
    """A Mac's menu bar serves every window of the app and would take the key
    from a text field or another window. The window's own shortcut does not."""
    for command_id in PLAIN:
        action = window.findChild(QAction, command_id)
        assert action.shortcut().isEmpty(), command_id


def test_no_two_commands_share_a_key():
    keys = [shortcut_label(command_id) for command_id in COMMANDS]
    keys = [key for key in keys if key]
    assert len(keys) == len(set(keys))


# Buttons that are not commands of the window: they set a value where they
# stand, or act on the picture their own tab shows.
NOT_COMMANDS = {
    "caption_panel": {
        "btn_top",
        "btn_middle",
        "btn_bottom",
        "btn_apply_all",
        "btn_safe_tiktok",
        "btn_safe_reels",
        "btn_safe_shorts",
        "btn_save_preset",
        "btn_delete_preset",
        "btn_font",
        "btn_text_color",
        "btn_hi_color",
        "btn_progress_color",
        "btn_track_color",
        "btn_orukeet_settings",
    },
    "thumbnail_panel": {"capture_btn", "save_btn", "suggest_btn"},
    # Its menu holds the commands. The other two are in the Output panel.
    "window": {"review_btn", "bumpers_btn", "bug_btn", "broll_cancel_btn"},
    "player": {"speed_btn"},  # steps through what Faster and Slower set
}


def test_every_command_button_is_a_registered_command(window):
    """A new button must be a menu command, or be named above with a reason."""
    owners = {
        "caption_panel": window.caption_panel,
        "thumbnail_panel": window.thumbnail_panel,
        "window": window,
        "player": window.player,
    }
    missing = [
        f"{owner}.{name}"
        for owner, widget in owners.items()
        for name, button in vars(widget).items()
        if isinstance(button, QAbstractButton)
        and not isinstance(button, QCheckBox)
        and name not in NOT_COMMANDS[owner]
        and button.property("command") not in COMMANDS
    ]
    assert missing == []


def test_the_review_button_and_the_file_menu_share_their_actions(window):
    menu = window.review_btn.menu()
    actions = [a for a in menu.actions() if not a.isSeparator()]
    assert [a.objectName() for a in actions] == [
        "export_for_review",
        "import_reviewed",
        "publish_to_portal",
        "import_from_portal",
        "open_review_page",
    ]
    assert set(actions) <= set(_menu_actions(window))


def test_the_save_tooltip_shows_the_registry_shortcut(window):
    tip = window.save_btn.toolTip()
    assert f"({shortcut_label('save_project')})" in tip
    assert "[" not in tip
    assert "Cmd+S" not in tip  # no hand-written key


def test_every_command_has_a_one_sentence_hint_of_at_most_80_characters():
    for command in COMMANDS.values():
        hint = command.hint
        assert hint, command.id
        assert len(hint) <= 80, (command.id, len(hint))
        assert "\n" not in hint and hint.endswith("."), command.id
        assert ". " not in hint, f"{command.id}: more than one sentence"


def test_command_names_are_stored_in_sentence_case():
    proper = {"Tekstitys", "B-roll", "What's"}
    for command in COMMANDS.values():
        words = command.text.split()
        for word in words[1:]:
            assert word.islower() or word.strip("…") in proper or not word.isalpha(), (
                command.id,
                word,
            )


def test_a_tooltip_is_the_name_the_key_in_parentheses_then_the_hint():
    from app.shortcuts import tooltip

    key = shortcut_label("save_project")
    assert (
        tooltip("save_project")
        == f"Save project ({key})\n{COMMANDS['save_project'].hint}"
    )
    # No key, no parentheses; a trailing ellipsis belongs to menus, not tooltips.
    assert tooltip("session_branches") == (
        f"Session branches\n{COMMANDS['session_branches'].hint}"
    )
