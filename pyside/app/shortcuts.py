"""The menu's commands: one id, name, hint and default shortcut each.
Names are stored in sentence case; `app.labels` shows them as the platform does.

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
    hint: str = ""  # one sentence, shown under the name in tooltips and the palette
    # A key without a modifier (Space, I). A QShortcut of the window handles it,
    # not the menu: a Mac's menu bar serves every window of the app, so a plain
    # key there would act from another window too.
    plain_key: str = ""


COMMANDS: dict[str, Command] = {
    c.id: c
    for c in (
        Command("open_video", "Open video…", _STD.Open, "Choose a video to caption."),
        Command(
            "save_project",
            "Save project",
            _STD.Save,
            "Write the captions next to the video.",
        ),
        Command(
            "import_transcript",
            "Import transcript…",
            None,
            "Use an SRT, WebVTT or Whisper file instead of transcribing.",
        ),
        Command(
            "export_for_review",
            "Export for review…",
            None,
            "Save a file a client can check on the review page.",
        ),
        Command(
            "import_reviewed",
            "Import reviewed captions…",
            None,
            "Take in the corrections from a client's file.",
        ),
        Command(
            "publish_to_portal",
            "Publish to portal…",
            None,
            "Send the captions to the review portal for a client.",
        ),
        Command(
            "import_from_portal",
            "Import from portal",
            None,
            "Take in the corrections made in the review portal.",
        ),
        Command(
            "open_review_page",
            "Open review page",
            None,
            "Open the page where a client checks the captions.",
        ),
        Command("quit", "Quit Tekstitys", _STD.Quit, "Close the app."),
        Command("cut", "Cut", _STD.Cut, "Move the selected text to the clipboard."),
        Command("copy", "Copy", _STD.Copy, "Copy the selected text to the clipboard."),
        Command("paste", "Paste", _STD.Paste, "Insert the clipboard's text."),
        Command(
            "select_all",
            "Select all",
            _STD.SelectAll,
            "Select all the text in the field.",
        ),
        Command(
            "undo_project",
            "Undo project edit",
            _STD.Undo,
            "Take back the last change to the captions.",
        ),
        Command(
            "redo_project",
            "Redo project edit",
            _STD.Redo,
            "Bring back the change you undid.",
        ),
        Command(
            "session_branches",
            "Session branches…",
            None,
            "Return to an earlier version of this session's edits.",
        ),
        Command(
            "add_caption",
            "Add caption",
            "Ctrl+Shift+N",
            "Add an empty caption at the playhead.",
        ),
        Command(
            "play_pause",
            "Play or pause",
            None,
            "Start the video at the playhead, or hold it there.",
            plain_key="Space",
        ),
        Command("stop", "Stop", None, "Pause and go back to the start of the trim."),
        Command(
            "back_one_second",
            "Back one second",
            None,
            "Move the playhead one second back.",
            plain_key="Left",
        ),
        Command(
            "forward_one_second",
            "Forward one second",
            None,
            "Move the playhead one second on.",
            plain_key="Right",
        ),
        Command(
            "previous_frame",
            "Previous frame",
            None,
            "Pause and show the frame before this one.",
            plain_key="-",
        ),
        Command(
            "next_frame",
            "Next frame",
            None,
            "Pause and show the frame after this one.",
            plain_key="+",
        ),
        Command(
            "slower", "Slower", None, "Play the video one step slower.", plain_key="["
        ),
        Command(
            "faster", "Faster", None, "Play the video one step faster.", plain_key="]"
        ),
        Command(
            "trim_start",
            "Trim start",
            None,
            "The video starts at the playhead.",
            plain_key="I",
        ),
        Command(
            "trim_end",
            "Trim end",
            None,
            "The video ends at the playhead.",
            plain_key="O",
        ),
        Command(
            "new_clip",
            "New clip",
            None,
            "Mark another clip of the same video, from the playhead on.",
        ),
        Command("next_clip", "Next clip", None, "Open the next clip's tab."),
        Command("rename_clip", "Rename clip…", None, "Give the open clip a name."),
        Command(
            "remove_clip",
            "Remove clip",
            None,
            "Forget the open clip, but keep its captions.",
        ),
        Command(
            "render_all_clips",
            "Render all clips",
            None,
            "Make a video file of each clip, one after another.",
        ),
        Command(
            "output_settings",
            "Output settings…",
            None,
            "Choose the size and format of the rendered video.",
        ),
        Command(
            "render_video",
            "Render video…",
            "Ctrl+R",
            "Burn the captions into a new video file.",
        ),
        Command(
            "extract_thumbnail",
            "Extract thumbnail",
            "Ctrl+Shift+T",
            "Save the current frame as a thumbnail image.",
        ),
        Command(
            "broll_reel",
            "B-roll reel…",
            "Ctrl+Shift+B",
            "Pick footage to cut away to over the episode.",
        ),
        Command(
            "zoom_in",
            "Zoom in",
            _STD.ZoomIn,
            "Show less of the timeline, in more detail.",
        ),
        Command("zoom_out", "Zoom out", _STD.ZoomOut, "Show more of the timeline."),
        Command(
            "fit_timeline",
            "Fit timeline",
            "Ctrl+0",
            "Zoom the timeline to show the whole video.",
        ),
        Command(
            "command_palette",
            "Command palette…",
            "Ctrl+K",
            "Search captions and commands.",
        ),
        Command(
            "transcribe",
            "Transcribe",
            "Ctrl+T",
            "Write captions from the video's speech.",
        ),
        Command(
            "auto_dodge",
            "Auto dodge",
            "Ctrl+Shift+D",
            "Move captions off the speaker's face.",
        ),
        Command(
            "fix_syllables",
            "Fix syllables",
            None,
            "Join word fragments the transcript split apart.",
        ),
        Command(
            "group_words",
            "Group words",
            None,
            "Combine single words into readable captions.",
        ),
        Command(
            "fix_orphans",
            "Fix orphans",
            None,
            "Keep lone words and trailing conjunctions from ending a caption.",
        ),
        Command(
            "caption_start",
            "Start caption here",
            None,
            "Set the selected caption's start to the playhead.",
        ),
        Command(
            "caption_end",
            "End caption here",
            None,
            "Set the selected caption's end to the playhead.",
        ),
        Command(
            "word_to_previous",
            "Move first word to previous caption",
            None,
            "Take the selected caption's first word to the caption before.",
        ),
        Command(
            "word_to_next",
            "Move last word to next caption",
            None,
            "Take the selected caption's last word to the caption after.",
        ),
        Command(
            "delete_empty",
            "Delete empty caption",
            None,
            "Remove the selected caption once it has no words left.",
        ),
        Command(
            "settings",
            "Settings…",
            _STD.Preferences,
            "Choose the speech model, the review portal and updates.",
        ),
        Command("minimize", "Minimize", "Ctrl+M", "Send this window to the Dock."),
        Command(
            "zoom_window",
            "Zoom",
            None,
            "Make the window fill the screen, or restore it.",
        ),
        Command("close_window", "Close window", _STD.Close, "Close this window."),
        Command(
            "about",
            "About Tekstitys",
            None,
            "Show the version and what the app is for.",
        ),
        Command("whats_new", "What's new…", None, "Read what changed in this version."),
        Command(
            "check_for_updates",
            "Check for updates…",
            None,
            "Look for a newer version and install it.",
        ),
        Command(
            "test_versions",
            "Offer test versions too",
            None,
            "Let Check for updates find versions that are not released yet.",
        ),
    )
}


def shortcut_label(command_id: str) -> str:
    """The command's shortcut as the platform writes it (⌘S, Ctrl+S); '' if none."""
    command = COMMANDS[command_id]
    key = command.key or command.plain_key
    if not key:
        return ""
    return QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)


def tooltip(command_id: str) -> str:
    """`Save project (⌘S)` over the hint; the name without its ellipsis."""
    command = COMMANDS[command_id]
    name = command.text.rstrip("…")
    key = shortcut_label(command_id)
    return f"{name} ({key})\n{command.hint}" if key else f"{name}\n{command.hint}"


def bind_button(button, command_id: str) -> None:
    """Mark the button as the command's, so a test can tell when a button does
    something no menu offers."""
    assert command_id in COMMANDS, command_id
    button.setProperty("command", command_id)
