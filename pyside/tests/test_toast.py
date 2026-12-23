"""Messages follow Selkeä's Messages page: the app says what happened in a toast
and never stops the person with a box to click away."""

import ast
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QWidget

from app import theme
from app.views.main_window import MainWindow
from app.views.toast import Toast

APP = Path(__file__).resolve().parents[1] / "app"

# A dialog only where an answer is needed that undo cannot replace, or where
# there is something to read: the unsaved-changes question, a client's comments,
# and About.
DIALOGS = {
    ("main_window.py", "_confirm_unsaved", "question"),
    ("main_window.py", "_show_review_comments", "information"),
    ("main_window.py", "_show_about", "about"),
}


def _message_boxes():
    """(file, function, kind) of every QMessageBox.<kind>(...) call in the app."""
    for path in sorted(APP.rglob("*.py")):
        for function in ast.walk(ast.parse(path.read_text())):
            if not isinstance(function, ast.FunctionDef):
                continue
            for node in ast.walk(function):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "QMessageBox"
                ):
                    yield path.name, function.name, node.func.attr


def test_only_named_dialogs_stop_the_person():
    assert set(_message_boxes()) == DIALOGS


def _toast_texts():
    """The literal words of every toast the app can show."""
    for path in sorted(APP.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"say", "say_error"}
            ):
                words = [
                    part.value
                    for argument in node.args[:1]
                    for part in ast.walk(argument)
                    if isinstance(part, ast.Constant) and isinstance(part.value, str)
                ]
                yield f"{path.name}:{node.lineno}", " ".join(words)


def test_toasts_are_worded_as_selkea_says():
    texts = list(_toast_texts())
    assert len(texts) > 10
    for where, text in texts:
        assert "!" not in text, where
        assert "successfully" not in text.lower(), where
        assert "please" not in text.lower(), where


@pytest.fixture
def host(qtbot):
    widget = QWidget()
    widget.resize(900, 600)
    qtbot.addWidget(widget)
    widget.show()
    return widget


def test_a_toast_shows_its_text_and_goes_by_itself(host, qtbot):
    toast = Toast(host)
    toast.say("Open a video first.", duration_ms=50)
    assert toast.isVisible() and toast.text() == "Open a video first."
    assert not toast.is_error()
    qtbot.waitUntil(lambda: not toast.isVisible())


def test_an_error_stays_until_it_is_closed(host):
    toast = Toast(host)
    toast.say_error("Could not save.")
    assert toast.is_error()
    assert not toast.timer.isActive()
    toast.close_button.click()
    assert not toast.isVisible()


def test_a_message_shows_over_an_error_and_the_error_comes_back(host, qtbot):
    toast = Toast(host)
    toast.say_error("Could not save.")
    toast.say("Open a video first.", duration_ms=50)
    assert toast.text() == "Open a video first." and not toast.is_error()
    qtbot.waitUntil(lambda: toast.is_error())
    assert toast.isVisible() and toast.text() == "Could not save."
    assert not toast.timer.isActive()


@pytest.mark.parametrize(
    "sequence",
    [
        ["E1", "E2"],
        ["E1", "m1", "E2"],
        ["m1", "E1", "m2", "m3", "E2", "E3"],
        ["E1", "E2", "m1", "E3", "m2"],
    ],
)
def test_no_error_is_lost_whatever_comes_after_it(host, sequence):
    """Every error is shown until the person closes it, in the order they came."""
    toast = Toast(host)
    for text in sequence:
        (toast.say_error if text.startswith("E") else toast.say)(text)
    closed = []
    while toast.isVisible():
        if toast.is_error():
            closed.append(toast.text())
        toast.close_button.click()
    assert closed == [text for text in sequence if text.startswith("E")]


def test_an_error_keeps_its_own_action(host, qapp):
    whole = "ffmpeg:" + " invalid data" * 300
    toast = Toast(host)
    toast.say_error(whole)
    toast.say("Open a video first.", action=("Open video…", lambda: None))
    toast.action_button.click()
    assert toast.is_error()
    toast.action_button.click()
    assert qapp.clipboard().text() == whole and not toast.isVisible()


def test_the_same_error_twice_is_closed_once(host):
    toast = Toast(host)
    toast.say_error("Could not save.")
    toast.say_error("Could not save.")
    toast.close_button.click()
    assert not toast.isVisible()


def test_the_action_runs_once_and_closes_the_toast(host):
    runs = []
    toast = Toast(host)
    toast.say("Open a video first.", action=("Open video…", lambda: runs.append(1)))
    toast.action_button.click()
    assert runs == [1] and not toast.isVisible()
    toast.say("No action here.")
    assert not toast.action_button.isVisible()


@pytest.mark.parametrize("width", [420, 900, 1600])
@pytest.mark.parametrize("words", [3, 40, 2000])
def test_a_toast_stays_inside_its_window_and_shows_what_it_holds(host, width, words):
    host.resize(width, 600)
    toast = Toast(host)
    toast.say_error(" ".join(["captions"] * words))
    assert host.rect().contains(toast.geometry())
    label = toast.label
    assert label.height() >= label.heightForWidth(label.width())
    host.resize(width - 60, 500)
    assert host.rect().contains(toast.geometry())


def test_a_long_error_can_be_copied_whole(host, qapp):
    message = "ffmpeg:" + " invalid data" * 300
    toast = Toast(host)
    toast.say_error(message)
    assert len(toast.text()) < len(message)
    toast.action_button.click()
    assert qapp.clipboard().text() == message


def test_words_from_outside_are_shown_as_text_not_as_markup(host):
    toast = Toast(host)
    toast.say_error("<b>x</b><img src='http://example.com/a.png'>")
    from PySide6.QtCore import Qt

    assert toast.label.textFormat() == Qt.TextFormat.PlainText


def test_the_toast_is_above_the_rest_of_the_window(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.toast.say("Open a video first.")
    centre = window.toast.mapTo(window, window.toast.rect().center())
    found = window.childAt(QPoint(centre))
    assert found is window.toast or window.toast.isAncestorOf(found)
    assert window.toast.geometry().bottom() < window.status.geometry().top()


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_toast_text_and_error_mark_pass_contrast(scheme):
    tokens = theme.build(scheme, None)
    assert theme.contrast(tokens["text"], tokens["surface_raised"]) >= 4.5
    assert theme.contrast(tokens["danger"], tokens["surface_raised"]) >= 3


def test_a_missing_video_offers_to_open_one(qtbot, monkeypatch):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    opened = []
    monkeypatch.setattr(window.open_btn, "click", lambda: opened.append(1))
    window._on_render_video_requested()
    assert window.toast.text() == "Open a video first."
    window.toast.action_button.click()
    assert opened == [1]
