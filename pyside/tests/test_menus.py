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
        "Video",
        "Captions",
        "Window",
        "Help",
    ]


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
