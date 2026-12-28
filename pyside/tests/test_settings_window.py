"""Settings is Selkeä's window of panes: one topic at a time, beside the work,
and every change holds at once."""

import threading
from concurrent.futures import Future

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
)

from app import labels, motion, theme
from app.models.captions import DEFAULT_MAX_CAPTION_WORDS
from app.portal_client import PortalError
from app.services import render_settings, secret_store
from app.views.main_window import MainWindow
from app.views.settings_window import SettingsWindow

PANES = ["General", "Transcription", "Video", "Accounts"]


class FakeCore:
    """Answers at once, unless the test holds the future."""

    def __init__(self, **answers):
        self.answers = {"checkOrukeetInstalled": True, "checkWhisperModel": True}
        self.answers.update(answers)
        self.calls = []

    def call(self, method, params):
        self.calls.append((method, params))
        answer = self.answers.get(method)
        if isinstance(answer, Future):
            return answer
        future = Future()
        if isinstance(answer, Exception):
            future.set_exception(answer)
        else:
            future.set_result(answer)
        return future


class FakeUpdater:
    def __init__(self, automatic=True):
        self.value = automatic

    def automatic(self):
        return self.value

    def set_automatic(self, on):
        self.value = on


@pytest.fixture
def make(qtbot):
    def build(core=None, updater=None):
        window = SettingsWindow(core or FakeCore(), updater=updater or FakeUpdater())
        qtbot.addWidget(window)
        return window

    return build


def test_the_panes_are_topics_in_selkeas_order(make):
    window = make()
    assert [b.text() for b in window.pane_buttons] == PANES


def test_one_pane_shows_and_names_the_window(make, monkeypatch):
    monkeypatch.setattr(labels, "on_mac", lambda: True)
    window = make()
    window.show()
    for name in PANES:
        window.open_pane(name)
        assert [n for n in PANES if window.panes[n].isVisible()] == [name]
        assert window.windowTitle() == name
        assert [b.text() for b in window.pane_buttons if b.isChecked()] == [name]
    monkeypatch.setattr(labels, "on_mac", lambda: False)
    window.open_pane("General")
    assert window.windowTitle() == "Settings – General"


def test_settings_stays_beside_the_work_and_has_nothing_to_confirm(make):
    window = make()
    window.open_pane("General")
    assert window.isVisible() and not window.isModal()
    texts = {b.text().strip("&").lower() for b in window.findChildren(QPushButton)}
    assert not texts & {"ok", "apply", "cancel", "save", "close"}


def test_settings_reopens_on_the_last_pane(make):
    make().open_pane("Accounts")
    window = make()
    window.open_pane()
    assert window.windowTitle().endswith("Accounts")


def test_keys_choose_a_pane(make, qtbot):
    window = make()
    window.open_pane("General")
    qtbot.waitUntil(window.isActiveWindow)
    qtbot.keyClick(window, Qt.Key.Key_4, Qt.KeyboardModifier.ControlModifier)
    assert window.windowTitle().endswith("Accounts")
    window.pane_buttons[3].setFocus()
    qtbot.keyClick(window.pane_buttons[3], Qt.Key.Key_Left)
    assert window.windowTitle().endswith("Video")


FIELDS = (QCheckBox, QRadioButton, QComboBox, QLineEdit, QSpinBox)


def _shown(window, kinds):
    return [
        w
        for kind in kinds
        for w in window.findChildren(kind)
        if w.isVisible() and not isinstance(w.parentWidget(), QSpinBox)
    ]


@pytest.mark.parametrize("name", PANES)
def test_every_field_starts_on_the_same_line(make, name):
    window = make()
    window.open_pane(name)
    lefts = {
        w.mapTo(window, QPoint(0, 0)).x()
        for w in _shown(window, FIELDS)
        if w is not window.search
    }
    assert len(lefts) == 1, lefts


@pytest.mark.parametrize("name", PANES)
def test_the_window_fits_its_pane_and_cuts_nothing(make, name):
    long = "The model could not be read from the disk. " * 6
    failing = FakeCore(
        checkOrukeetInstalled=RuntimeError(long), checkWhisperModel=RuntimeError(long)
    )
    for core in (FakeCore(), failing):
        window = make(core)
        window.open_pane(name)
        assert not window.findChildren(QScrollArea)
        assert window.width() == 640 and window.height() <= 560
        for w in _shown(window, (*FIELDS, QPushButton, QLabel)):
            corner = w.mapTo(window, w.rect().bottomRight())
            assert window.rect().contains(corner), w
        for button in _shown(window, (QPushButton,)):
            assert button.width() >= button.sizeHint().width(), button.text()
        for label in _shown(window, (QLabel,)):
            if label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width()), (
                    label.text()
                )


def test_words_per_caption_holds_at_once(make):
    window = make()
    assert window.max_words.value() == DEFAULT_MAX_CAPTION_WORDS
    assert (window.max_words.minimum(), window.max_words.maximum()) == (2, 20)
    window.max_words.setValue(9)
    assert QSettings().value("transcription/max_caption_words", type=int) == 9
    assert make().max_words.value() == 9


def test_the_update_check_can_be_turned_off(make):
    updater = FakeUpdater(True)
    window = make(updater=updater)
    assert window.auto_update.isChecked()
    window.auto_update.click()
    assert updater.value is False


def test_a_copy_that_cannot_update_says_so(make):
    window = make(updater=FakeUpdater(None))
    window.open_pane("General")
    assert not window.auto_update.isEnabled()
    assert "cannot update itself" in window.update_help.text()
    assert not window.test_versions.isEnabled()


def test_the_help_says_that_there_is_no_way_back_by_itself(make):
    window = make()
    assert not window.test_versions.isChecked()
    assert "stays until the next release" in window.test_help.text()


def test_a_model_is_downloaded_where_it_is_chosen(make):
    core = FakeCore(checkWhisperModel=False, downloadWhisperModel=None)
    window = make(core)
    window.whisper_model.setCurrentText("small")
    assert QSettings().value("transcription/whisper_model") == "small"
    assert "not downloaded" in window.whisper_status.text()
    window.whisper_button.click()
    assert ("downloadWhisperModel", {"model": "small"}) in core.calls
    assert "ready" in window.whisper_status.text()


def test_an_answer_for_another_model_is_not_shown(make):
    """Answers come in any order; the one for a model no longer chosen is late."""
    slow = Future()
    core = FakeCore(checkWhisperModel=slow)
    window = make(core)
    core.answers["checkWhisperModel"] = False
    window.whisper_model.setCurrentText("large")
    shown = window.whisper_status.text()
    assert "large" in shown
    slow.set_result(True)
    assert window.whisper_status.text() == shown


def test_an_answer_from_another_thread_reaches_the_window(make, qtbot):
    pending = Future()
    window = make(FakeCore(checkOrukeetInstalled=pending))
    threading.Thread(target=lambda: pending.set_result(False)).start()
    qtbot.waitUntil(lambda: "not downloaded" in window.orukeet_status.text())


def test_an_answer_after_the_window_is_gone_does_no_harm(qtbot):
    import shiboken6

    pending = Future()
    window = SettingsWindow(
        FakeCore(checkOrukeetInstalled=pending), updater=FakeUpdater()
    )
    shiboken6.delete(window)
    pending.set_result(True)
    assert pending.exception() is None


def test_the_portal_is_kept_as_it_is_typed(make, qtbot):
    window = make()
    window.open_pane("Accounts")
    qtbot.keyClicks(window.portal_url, "https://review.example.com ")
    qtbot.keyClicks(window.portal_token, "secret")
    assert QSettings().value("portal/url") == "https://review.example.com"
    assert secret_store.read(secret_store.PORTAL_TOKEN) == "secret"
    assert window.portal_token.echoMode() == QLineEdit.EchoMode.Password


def test_the_portal_connection_can_be_tested(make, qtbot, monkeypatch):
    from app.views import settings_window as module

    answers = [lambda: [{"title": "A"}], PortalError("wrong token")]

    class FakePortal:
        def __init__(self, *_args, **_kwargs):
            pass

        def series(self):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer()

    monkeypatch.setattr(module, "Portal", FakePortal)
    window = make()
    window.open_pane("Accounts")
    assert not window.portal_button.isEnabled()
    window.portal_url.setText("https://review.example.com")
    window.portal_token.setText("secret")
    window.portal_button.click()
    qtbot.waitUntil(lambda: "Connected" in window.portal_status.text())
    window.portal_button.click()
    qtbot.waitUntil(lambda: "wrong token" in window.portal_status.text())


# In the main window


@pytest.fixture
def main(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    return window


def _menu_item(window, command_id):
    return next(a for a in window._menu_actions if a.objectName() == command_id)


def test_the_menu_opens_one_settings_window(main):
    _menu_item(main, "settings").trigger()
    first = main.settings_window
    assert first.isVisible() and not first.isModal()
    first.close()
    _menu_item(main, "settings").trigger()
    assert main.settings_window is first and first.isVisible()


def test_the_panels_gear_opens_the_transcription_pane(main):
    main.caption_panel.btn_orukeet_settings.click()
    assert main.settings_window.windowTitle().endswith("Transcription")


def test_the_speech_engine_is_one_setting_in_two_places(main):
    main.open_settings("Transcription")
    settings, combo = (
        main.settings_window,
        main.caption_panel.combo_transcription_backend,
    )
    settings.engines["whisper"].click()
    assert combo.currentData() == "whisper"
    assert QSettings().value("transcription/backend") == "whisper"
    combo.setCurrentIndex(combo.findData("orukeet"))
    assert settings.engines["orukeet"].isChecked()


def test_publishing_without_a_portal_leads_to_accounts(main, tmp_path):
    from app.models.project import VideoMetadata

    main.project.video = VideoMetadata(path=str(tmp_path / "a.mp4"))
    main._on_publish_to_portal()
    assert "portal" in main.toast.text()
    main.toast.action_button.click()
    assert main.settings_window.windowTitle().endswith("Accounts")


def test_settings_closes_with_the_app(main):
    main.open_settings()
    main.close()
    assert not main.settings_window.isVisible()


def test_close_window_closes_the_window_in_front(main, monkeypatch):
    """On a Mac the menu's Close Window is the main window's own command."""
    main.open_settings()
    monkeypatch.setattr(main.settings_window, "isActiveWindow", lambda: True)
    _menu_item(main, "close_window").trigger()
    assert main.isVisible() and not main.settings_window.isVisible()


HALF_TYPED = ["h", "review.example.com", "https://", "ftp://x.example"]


@pytest.mark.parametrize("url", HALF_TYPED)
def test_a_half_typed_portal_address_is_explained_wherever_it_is_used(
    main, qtbot, tmp_path, url
):
    """The address is kept as it is typed, so every use meets unfinished ones."""
    from app.models.project import VideoMetadata

    main.open_settings("Accounts")
    main.settings_window.portal_url.setText(url)
    main.settings_window.portal_token.setText("secret")
    main.settings_window.portal_button.click()
    qtbot.waitUntil(
        lambda: "http or https" in main.settings_window.portal_status.text()
    )
    main.project.video = VideoMetadata(path=str(tmp_path / "a.mp4"))
    QSettings().setValue(main._portal_key(), 1)
    for use in (main._on_publish_to_portal, main._on_import_from_portal):
        main.toast.hide()
        use()
        assert main.toast.isVisible() and "http or https" in main.toast.text()
        assert main.toast.action_button.isVisible()


@pytest.mark.parametrize(
    "answer, said, button",
    [
        (True, "ready", "Verify files"),
        (False, "not downloaded", "Download"),
        (RuntimeError("core gone"), "core gone", "Download"),
    ],
)
def test_the_orukeet_model_says_what_was_found(make, answer, said, button):
    window = make(FakeCore(checkOrukeetInstalled=answer))
    assert said in window.orukeet_status.text()
    assert window.orukeet_button.text() == labels.label(button)
    assert window.orukeet_button.isEnabled()


# Selkeä, Settings: search across the panes


def _marked(window):
    return {
        row.label.text()
        for row in window.rows
        if row.isVisible() and row.property("match")
    }


def test_search_opens_the_first_pane_with_a_match_and_marks_it(make, qtbot):
    window = make()
    window.open_pane("General")
    qtbot.keyClicks(window.search, "WHISPER")
    assert window.windowTitle().endswith("Transcription")
    assert _marked(window) == {"Speech engine", "Whisper model"}
    window.search.clear()
    assert _marked(window) == set()
    assert window.windowTitle().endswith("Transcription")


def test_help_can_be_read_on_a_marked_row(make):
    """The fill of a match is darker than the panel, so faint help is not enough."""
    window = make()
    window.search.setText("orukeet")
    row = next(row for row in window.rows if row.property("match"))
    help_label = row.findChildren(QLabel)[-1]
    assert theme.token("text_secondary") in help_label.styleSheet()
    window.search.clear()
    assert theme.token("text_tertiary") in help_label.styleSheet()


def test_the_help_of_a_check_is_under_its_text(make):
    window = make()
    window.open_pane("General")
    box = window.auto_update
    text = box.mapTo(window, QPoint(0, 0)).x() + 14
    assert window.update_help.mapTo(window, QPoint(0, 0)).x() > text


def test_search_steps_through_the_panes_that_match(make, qtbot):
    window = make()
    window.open_pane("General")
    qtbot.keyClicks(window.search, "video")
    first = window.windowTitle()
    qtbot.keyClick(window.search, Qt.Key.Key_Down)
    second = window.windowTitle()
    assert first != second and _marked(window)
    qtbot.keyClick(window.search, Qt.Key.Key_Up)
    assert window.windowTitle() == first


def test_a_search_with_no_match_says_so_in_the_panes_place(make, qtbot):
    window = make()
    window.open_pane("General")
    qtbot.keyClicks(window.search, "zebra")
    assert window.no_match.isVisible()
    assert window.no_match.text() == "No setting matches “zebra”."
    assert not any(pane.isVisible() for pane in window.panes.values())
    qtbot.keyClick(window.search, Qt.Key.Key_Escape)
    assert window.search.text() == "" and not window.no_match.isVisible()
    shown = [name for name, pane in window.panes.items() if pane.isVisible()]
    assert len(shown) == 1 and window.windowTitle().endswith(shown[0])


def test_choosing_a_pane_ends_a_search_that_found_nothing(make, qtbot):
    window = make()
    window.open_pane("General")
    qtbot.keyClicks(window.search, "zebra")
    window.pane_buttons[0].click()
    assert window.panes["General"].isVisible() and not window.no_match.isVisible()


def test_every_setting_can_be_found_by_its_own_words(make):
    """A row that is not made with `_row` is not found, and not on the grid."""
    window = make()
    for name, pane in window.panes.items():
        fields = [w for kind in FIELDS for w in pane.findChildren(kind)]
        for field in fields:
            if isinstance(field.parentWidget(), QSpinBox):
                continue
            row = field.parentWidget()
            assert row in window.rows, (name, field)
            assert row.label.text() and window.matches(row, row.label.text())


# Selkeä, Settings and Forms: how it moves and looks


def test_the_height_follows_the_pane_and_ends_right(make, qtbot, monkeypatch):
    window = make()
    window.open_pane("Transcription")
    tall = window.height()
    window.open_pane("General")
    short = window.height()
    assert short < tall
    monkeypatch.setattr(motion, "reduced", lambda: False)
    window.open_pane("Transcription")
    assert window.height() < tall
    # The pane has its full size at once; only the window's edge moves.
    assert window.content.height() == tall
    qtbot.waitUntil(lambda: window.height() == tall)


@pytest.mark.parametrize("name", PANES)
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_no_field_has_the_platforms_own_colours(make, monkeypatch, name, scheme):
    """The number field was white in the dark scheme: it had no style."""
    monkeypatch.setattr(theme, "_scheme", scheme)
    monkeypatch.setattr(theme, "_tokens", theme.build(scheme, None))
    window = make()
    window.open_pane(name)
    raised = theme.token("surface_raised").lower()
    for field in _shown(window, (QLineEdit, QComboBox, QSpinBox)):
        if not field.isEnabled():
            continue
        image = field.grab().toImage()
        x, y = field.width() // 2, 4
        assert image.pixelColor(x, y).name() == raised, field


@pytest.mark.parametrize(
    "start, button, says",
    [
        ("installOrukeet", "orukeet_button", "Downloading…"),
        ("downloadWhisperModel", "whisper_button", "Downloading…"),
    ],
)
def test_a_working_button_says_so_and_keeps_its_width(make, start, button, says):
    held = Future()
    window = make(
        FakeCore(checkOrukeetInstalled=False, checkWhisperModel=False, **{start: held})
    )
    window.open_pane("Transcription")
    button = getattr(window, button)
    before, width = button.text(), button.width()
    button.click()
    assert button.text() == says and not button.isEnabled()
    assert button.width() == width
    held.set_exception(RuntimeError("no network"))
    assert button.text() == before and button.isEnabled()


def test_an_error_is_not_dressed_as_help(make):
    window = make(FakeCore(checkOrukeetInstalled=RuntimeError("disk")))
    window.open_pane("Transcription")
    red = theme.token("danger_text")
    assert red in window.orukeet_status.styleSheet()
    assert red not in window.whisper_status.styleSheet()
    window.core.answers["checkOrukeetInstalled"] = True
    window._check_orukeet()
    assert red not in window.orukeet_status.styleSheet()


# Video: what goes with every render


def test_the_clips_and_the_logo_are_chosen_in_settings(main, monkeypatch, tmp_path):
    from PySide6.QtGui import QPixmap

    logo = tmp_path / "logo.png"
    picture = QPixmap(40, 20)
    picture.fill(Qt.GlobalColor.red)
    picture.save(str(logo))
    clip = tmp_path / "ident.mov"
    clip.write_bytes(b"x")
    main.open_settings("Video")
    window = main.settings_window
    assert not window.logo_corner.isEnabled()

    monkeypatch.setattr(window, "_pick_file", lambda *_: str(clip))
    window.clip_rows["intro"].choose.click()
    assert render_settings.bumper_path("intro") == str(clip)
    assert "ident.mov" in window.clip_rows["intro"].status.text()
    assert "+ intro" in main.output_btn.text()
    window.clip_rows["intro"].remove.click()
    assert render_settings.bumper_path("intro") == ""
    assert not window.clip_rows["intro"].remove.isEnabled()

    monkeypatch.setattr(window, "_pick_file", lambda *_: str(logo))
    window.logo_row.choose.click()
    for combo, text in (
        (window.logo_corner, "Bottom left"),
        (window.logo_size, "Small"),
        (window.logo_opacity, "60"),
    ):
        combo.setCurrentText(text)
        combo.activated.emit(combo.currentIndex())  # as a click on the item does
    assert main.watermark_params() == {
        "path": str(logo),
        "corner": "bottom-left",
        "sizePct": 8.0,
        "opacity": 0.6,
    }
    assert main.player.canvas.watermark is not None
    window.logo_row.remove.click()
    assert main.watermark_params() is None and not window.logo_corner.isEnabled()


def test_not_choosing_a_file_changes_nothing(make, monkeypatch):
    render_settings.set_bumper("outro", "/clips/outro.mov")
    window = make()
    monkeypatch.setattr(window, "_pick_file", lambda *_: "")
    window.clip_rows["outro"].choose.click()
    assert render_settings.bumper_path("outro") == "/clips/outro.mov"


def test_a_chosen_file_that_is_gone_is_said(make):
    render_settings.set_bumper("intro", "/not/there.mov")
    window = make()
    window.open_pane("Video")
    status = window.clip_rows["intro"].status
    assert "there.mov is not there any more" in status.text()
    assert theme.token("danger_text") in status.styleSheet()


def test_the_output_panel_leads_to_the_video_pane(main):
    for button in (main.bumpers_btn, main.bug_btn):
        main._show_output_panel()
        button.click()
        assert not main.output_panel.isVisible()
        assert main.settings_window.windowTitle().endswith("Video")
        main.settings_window.close()


def test_stepping_a_search_from_a_pane_without_a_match_lands_on_a_match(make, qtbot):
    """Picking a pane the search does not touch must not break the arrow keys."""
    window = make()
    window.open_pane("General")
    qtbot.keyClicks(window.search, "whisper")
    assert window.windowTitle().endswith("Transcription")
    window.open_pane("Accounts")
    assert window.windowTitle().endswith("Accounts")
    qtbot.keyClick(window.search, Qt.Key.Key_Down)
    assert window.windowTitle().endswith("Transcription") and _marked(window)
    window.open_pane("Accounts")
    qtbot.keyClick(window.search, Qt.Key.Key_Up)
    assert window.windowTitle().endswith("Transcription") and _marked(window)


def test_stepping_a_search_from_a_pane_without_a_match_lands_on_the_ends(make, qtbot):
    """Two panes match: Down from elsewhere opens the first, Up the last."""
    window = make()
    window.open_pane("General")
    qtbot.keyClicks(window.search, "video")
    assert window.windowTitle().endswith("Video")
    window.open_pane("Transcription")
    qtbot.keyClick(window.search, Qt.Key.Key_Down)
    assert window.windowTitle().endswith("Video")
    window.open_pane("Transcription")
    qtbot.keyClick(window.search, Qt.Key.Key_Up)
    assert window.windowTitle().endswith("Accounts")
