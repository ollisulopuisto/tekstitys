from app.views.main_window import MainWindow


def _menu_actions(window):
    for menu_action in window.menuBar().actions():
        for action in menu_action.menu().actions():
            if not action.isSeparator():
                yield action


def _find(window, command_id):
    return next(a for a in _menu_actions(window) if a.objectName() == command_id)


def test_a_menu_item_presses_its_button_only_while_it_is_enabled(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    presses = []
    window.save_btn.clicked.connect(lambda: presses.append("save"))

    window.save_btn.setEnabled(False)
    _find(window, "save_project").trigger()
    assert presses == []

    window.save_btn.setEnabled(True)
    _find(window, "save_project").trigger()
    assert presses == ["save"]


def _menu(window, title):
    return next(a.menu() for a in window.menuBar().actions() if a.text() == title)


def test_window_menu_minimizes_and_closes_the_window(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    win = _menu(window, "Window")
    acts = {a.objectName(): a for a in win.actions() if not a.isSeparator()}
    assert "minimize" in acts, list(acts)
    assert "close_window" in acts, list(acts)
    assert not window.isMinimized()
    acts["minimize"].trigger()
    assert window.isMinimized()


def test_close_window_lives_under_window_not_file(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    file_ids = [a.objectName() for a in _menu(window, "File").actions()]
    assert "close_window" not in file_ids


def test_edit_menu_cut_copy_paste_select_all_on_the_focused_widget(qtbot):
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication, QLineEdit

    window = MainWindow()
    qtbot.addWidget(window)
    # Created before show(): a widget that is still hidden cannot take focus,
    # and focus then stays on whatever the window gave it to (the timeline).
    edit = QLineEdit(window)
    edit.setText("hello")
    window.show()
    window.activateWindow()
    edit.setFocus()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is edit)

    _find(window, "select_all").trigger()
    assert edit.selectedText() == "hello"
    _find(window, "copy").trigger()
    assert QGuiApplication.clipboard().text() == "hello"
    _find(window, "cut").trigger()
    assert edit.text() == ""
    _find(window, "paste").trigger()
    assert edit.text() == "hello"

    edit.clearFocus()
    # Focus may fall back to another widget instead of None; either way the
    # line edit must not change and nothing may crash.
    _find(window, "paste").trigger()
    assert edit.text() == "hello"


def test_window_menu_zoom_toggles_maximized(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    win = _menu(window, "Window")
    acts = {a.text(): a for a in win.actions() if not a.isSeparator()}
    assert "Zoom" in acts, list(acts)
    window.show()
    assert not window.isMaximized()
    acts["Zoom"].trigger()
    assert window.isMaximized()
    acts["Zoom"].trigger()
    assert not window.isMaximized()


def test_edit_menu_verbs_reach_the_caption_cell_editor(qtbot):
    """The caption field is a table cell editor, not a lone QLineEdit: the
    menu verbs must reach it there too (Olli's test-list item)."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication, QLineEdit

    from app.models.captions import CaptionSegment
    from app.views.caption_panel import COL_TEXT

    window = MainWindow()
    qtbot.addWidget(window)
    window.set_caption_segments(
        [CaptionSegment(start_ms=1000, end_ms=2000, text="hello world")]
    )
    window.show()
    window.activateWindow()

    table = window.caption_panel.cue_table
    item = table.item(0, COL_TEXT)
    table.scrollToItem(item)
    table.editItem(item)  # opens the delegate editor, like a double-click
    qtbot.waitUntil(lambda: isinstance(QApplication.focusWidget(), QLineEdit))
    editor = QApplication.focusWidget()

    _find(window, "select_all").trigger()
    assert editor.selectedText() == "hello world"
    _find(window, "copy").trigger()
    assert QGuiApplication.clipboard().text() == "hello world"
    _find(window, "cut").trigger()
    assert editor.text() == ""
    _find(window, "paste").trigger()
    assert editor.text() == "hello world"


def test_the_menu_bar_follows_the_hig_order(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    assert [a.text() for a in window.menuBar().actions()] == [
        "File",
        "Edit",
        "View",
        "Playback",
        "Video",
        "Captions",
        "Window",
        "Help",
    ]


def _captions(window):
    # No video here, so give the player a playhead that goes where it is sent.
    playhead = [0]

    def seek(ms):
        playhead[0] = ms
        window._on_position_changed(ms)

    window.player.media_player.position = lambda: playhead[0]
    window.player.seek_to_ms = seek
    window.set_caption_segments(
        [
            segment(0, 1000, "one two"),
            segment(1000, 2000, "three four"),
            segment(2000, 3000, "five six"),
        ]
    )
    window.caption_panel.cue_table.selectRow(1)


def segment(start, end, text):
    from app.models.captions import CaptionSegment, WordSpan

    words = text.split()
    step = (end - start) // len(words)
    return CaptionSegment(
        start_ms=start,
        end_ms=end,
        text=text,
        words=[
            WordSpan(
                text=word, start_ms=start + i * step, end_ms=start + (i + 1) * step
            )
            for i, word in enumerate(words)
        ],
    )


def test_the_caption_time_commands_use_the_playhead(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    _captions(window)
    window.player.media_player.position = lambda: 1200
    _find(window, "caption_start").trigger()
    assert window.project.segments[1].start_ms == 1200
    window.player.media_player.position = lambda: 1800
    _find(window, "caption_end").trigger()
    assert window.project.segments[1].end_ms == 1800


def _texts(window):
    return [s.text for s in window.project.segments]


def test_the_word_commands_move_words_of_the_selected_caption(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    _captions(window)
    _find(window, "word_to_previous").trigger()
    assert _texts(window) == ["one two three", "four", "five six"]
    _find(window, "word_to_next").trigger()
    assert _texts(window) == ["one two three", "", "four five six"]
    _find(window, "delete_empty").trigger()
    assert _texts(window) == ["one two three", "four five six"]


def test_the_playback_commands_drive_the_player(qtbot, monkeypatch):
    window = MainWindow()
    qtbot.addWidget(window)
    player = window.player
    _find(window, "faster").trigger()
    assert player.playback_rate == 1.25
    _find(window, "slower").trigger()
    assert player.playback_rate == 1.0
    seen = []
    monkeypatch.setattr(player, "seek_to_ms", seen.append)
    monkeypatch.setattr(player.media_player, "duration", lambda: 60_000)
    monkeypatch.setattr(player.media_player, "position", lambda: 10_000)
    for command_id in ("back_one_second", "forward_one_second"):
        _find(window, command_id).trigger()
    assert seen == [9_000, 11_000]
    seen.clear()
    for command_id in ("previous_frame", "next_frame", "stop"):
        _find(window, command_id).trigger()
    assert seen == [9_967, 10_033, 0]


def test_the_trim_commands_cut_at_the_playhead(qtbot, monkeypatch):
    window = MainWindow()
    qtbot.addWidget(window)
    window._on_duration_changed(60_000)
    monkeypatch.setattr(window.player.media_player, "position", lambda: 10_000)
    _find(window, "trim_start").trigger()
    monkeypatch.setattr(window.player.media_player, "position", lambda: 50_000)
    _find(window, "trim_end").trigger()
    assert window.timeline.trim_start_ms == 10_000
    assert window.timeline.trim_end_ms == 50_000


def test_review_commands_wait_for_a_video_like_their_button(qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr(
        MainWindow, "_on_export_for_review", lambda self: calls.append("export")
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window.review_btn.setEnabled(False)
    _find(window, "export_for_review").trigger()
    assert calls == []
    window.review_btn.setEnabled(True)
    _find(window, "export_for_review").trigger()
    assert calls == ["export"]


def test_menu_items_are_sentence_case_off_a_mac(qtbot, monkeypatch):
    from app import labels

    monkeypatch.setattr(labels, "on_mac", lambda: False)
    window = MainWindow()
    qtbot.addWidget(window)
    assert _find(window, "fit_timeline").text() == "Fit timeline"
    assert _find(window, "undo_project").text() == "Undo project edit"


def test_a_macs_english_menu_shows_title_case(qtbot, monkeypatch):
    from app import labels

    monkeypatch.setattr(labels, "on_mac", lambda: True)
    window = MainWindow()
    qtbot.addWidget(window)
    assert _find(window, "fit_timeline").text() == "Fit Timeline"
    assert _find(window, "open_video").text() == "Open Video…"
    assert _find(window, "undo_project").text() == "Undo Project Edit"


def test_buttons_follow_the_same_rule(qtbot, monkeypatch):
    from app import labels

    monkeypatch.setattr(labels, "on_mac", lambda: True)
    window = MainWindow()
    qtbot.addWidget(window)
    panel = window.caption_panel
    assert panel.btn_fix_orphans.text() == "Fix Orphans"
    assert panel.btn_delete_empty.text() == "Delete Empty"
    monkeypatch.setattr(labels, "on_mac", lambda: False)
    other = MainWindow()
    qtbot.addWidget(other)
    assert other.caption_panel.btn_fix_orphans.text() == "Fix orphans"
    assert other.caption_panel.btn_delete_empty.text() == "Delete empty"
