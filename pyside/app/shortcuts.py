"""The menu's commands: one id, label and default shortcut each.

The menu bar is built from this table, the command palette reads the menu's
actions (so its hints follow), and tooltips that name a shortcut ask
`shortcut_label`. Nothing else restates a key. Tests refer to commands by id;
`tests/test_shortcuts.py` is the one place that pins the keys chosen.
"""

from dataclasses import dataclass

from PySide6.QtGui import QKeySequence

_STD = QKeySequence.StandardKey


@dataclass(frozen=True)
class Command:
    id: str
    text: str
    key: object  # QKeySequence.StandardKey, a "Ctrl+X" string, or None


COMMANDS: dict[str, Command] = {
    c.id: c
    for c in (
        Command("open_video", "Open Video…", _STD.Open),
        Command("save_project", "Save Project", _STD.Save),
        Command("quit", "Quit Tekstitys", _STD.Quit),
        Command("cut", "Cut", _STD.Cut),
        Command("copy", "Copy", _STD.Copy),
        Command("paste", "Paste", _STD.Paste),
        Command("select_all", "Select All", _STD.SelectAll),
        Command("undo_project", "Undo Project Edit", _STD.Undo),
        Command("redo_project", "Redo Project Edit", _STD.Redo),
        Command("session_branches", "Session Branches…", None),
        Command("add_caption", "Add Caption", "Ctrl+Shift+N"),
        Command("output_settings", "Output Settings…", None),
        Command("render_video", "Render Video…", "Ctrl+R"),
        Command("extract_thumbnail", "Extract Thumbnail", "Ctrl+Shift+T"),
        Command("broll_reel", "B-roll Reel…", "Ctrl+Shift+B"),
        Command("zoom_in", "Zoom In", _STD.ZoomIn),
        Command("zoom_out", "Zoom Out", _STD.ZoomOut),
        Command("fit_timeline", "Fit Timeline", "Ctrl+0"),
        Command("command_palette", "Command Palette…", "Ctrl+K"),
        Command("transcribe", "Transcribe", "Ctrl+T"),
        Command("auto_dodge", "Auto Dodge", "Ctrl+Shift+D"),
        Command("fix_syllables", "Fix Syllables", None),
        Command("group_words", "Group Words", None),
        Command("fix_orphans", "Fix Orphans", None),
        Command("transcription_settings", "Transcription Settings…", _STD.Preferences),
        Command("minimize", "Minimize", "Ctrl+M"),
        Command("zoom_window", "Zoom", None),
        Command("close_window", "Close Window", _STD.Close),
        Command("about", "About Tekstitys", None),
        Command("whats_new", "What's New…", None),
    )
}


def shortcut_label(command_id: str) -> str:
    """The command's shortcut as the platform writes it (⌘S, Ctrl+S); '' if none."""
    key = COMMANDS[command_id].key
    if key is None:
        return ""
    return QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)
