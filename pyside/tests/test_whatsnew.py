import pytest
from app.services import whatsnew

SAMPLE = """# Changelog

## [Unreleased]

### Added

- unreleased work in progress

## [v26.10.31.1] - 2026-10-31

### Fixed

- Fixed a race
- Added a thing
  - nested detail

## [v26.10.30.2] - 2026-10-30

## [v26.10.30.1] - 2026-10-30

### Added

- Older change
"""


def test_parse_headings_and_bullets():
    entries = whatsnew.parse_changelog(SAMPLE)
    assert [v for v, _ in entries] == ["v26.10.31.1", "v26.10.30.2", "v26.10.30.1"]
    assert entries[0][1] == ["Fixed a race", "Added a thing", "nested detail"]
    assert entries[-1] == ("v26.10.30.1", ["Older change"])


def test_unreleased_is_not_a_version():
    entries = whatsnew.parse_changelog(SAMPLE)
    assert whatsnew.current_version(entries) == "v26.10.31.1"


def test_unseen_filters_older_and_empty():
    entries = whatsnew.parse_changelog(SAMPLE)
    unseen = whatsnew.unseen_entries(entries, "v26.10.30.2")
    assert unseen == [
        ("v26.10.31.1", ["Fixed a race", "Added a thing", "nested detail"])
    ]
    assert whatsnew.unseen_entries(entries, "v26.10.31.1") == []
    assert whatsnew.unseen_entries([], "") == []


def test_version_compare_is_numeric_per_segment():
    entries = [("v26.10.31.10", ["ten"]), ("v26.10.31.2", ["two"])]
    assert whatsnew.unseen_entries(entries, "v26.10.31.2") == [
        ("v26.10.31.10", ["ten"])
    ]


def test_changelog_path_finds_repo_root_and_parses():
    path = whatsnew.changelog_path()
    assert path is not None and path.name == "CHANGELOG.md"
    entries = whatsnew.parse_changelog(path.read_text(encoding="utf-8"))
    assert entries, "the real CHANGELOG.md must yield at least one entry"
    assert all(v.startswith("v") for v, _ in entries)


WRAPPED = """## [v26.12.22.1] - 2026-12-22
### Fixed
- The notes were cut off
  after the first line; see
  #112 and `**kwargs`.

## [v26.12.18.1] - 2026-12-18
- **Bold lead.** Older
  change
"""


def test_a_wrapped_bullet_keeps_all_its_lines():
    entries = whatsnew.parse_changelog(WRAPPED)
    assert entries[0][1] == [
        "The notes were cut off after the first line; see #112 and `**kwargs`."
    ]


def test_the_app_and_the_update_window_show_the_same_notes(qtbot):
    """One reader for both: the update window's was fixed (#112) while the app's
    own copy went on cutting every note short."""
    import sys

    from app.views.main_window import MainWindow

    path = whatsnew.changelog_path()
    sys.path.insert(0, str(path.parent / "scripts"))
    import sparkle_appcast

    text = path.read_text(encoding="utf-8")
    window = MainWindow()
    qtbot.addWidget(window)
    for source in (text, WRAPPED):
        for version, items in whatsnew.parse_changelog(source):
            assert sparkle_appcast.notes_for(source, version[1:]) == items
            shown = window._whats_new_html([(version, items)])
            for item in items:
                assert f"<li>{whatsnew.note_html(item)}</li>" in shown


def test_the_whole_history_fits_the_screen_and_scrolls(qtbot):
    """A message box grows with its text: the history made one 17,000 px tall,
    with its button off the screen."""
    from PySide6.QtWidgets import QDialogButtonBox, QTextBrowser

    from app.views.main_window import MainWindow
    from app.views.whats_new_dialog import WhatsNewDialog

    window = MainWindow()
    qtbot.addWidget(window)
    window.show_whats_new()
    dialog = window.findChildren(WhatsNewDialog)[-1]
    qtbot.waitUntil(dialog.isVisible)
    assert dialog.height() <= dialog.screen().availableGeometry().height()
    notes = dialog.findChild(QTextBrowser)
    assert notes.verticalScrollBar().maximum() > 0
    button = dialog.findChild(QDialogButtonBox)
    assert dialog.rect().contains(button.geometry())
    text = notes.toPlainText()
    for version, items in window._whats_new_entries():
        assert not items or version in text


def test_startup_shows_unseen_notes_once(qtbot):
    from PySide6.QtCore import QSettings

    from app.views.main_window import MainWindow
    from app.views.whats_new_dialog import WhatsNewDialog

    window = MainWindow()
    qtbot.addWidget(window)
    QSettings().remove(whatsnew.QSETTINGS_KEY)
    window._maybe_show_whats_new()
    first = len(window.findChildren(WhatsNewDialog))
    window._maybe_show_whats_new()
    assert first == 1
    assert len(window.findChildren(WhatsNewDialog)) == 1


@pytest.mark.parametrize(
    "note, shown",
    [
        ("a < b & c", "a &lt; b &amp; c"),
        ("**Bold** text", "<b>Bold</b> text"),
        ("run `x <y>` now", "run <code>x &lt;y&gt;</code> now"),
        ("`**as is**`", "<code>**as is**</code>"),
        ("**`one` and `two`**", "<b><code>one</code> and <code>two</code></b>"),
    ],
)
def test_a_notes_marks_become_html(note, shown):
    assert whatsnew.note_html(note) == shown


def test_a_test_version_is_named_and_the_release_after_it_is_news(qtbot, monkeypatch):
    """The number remembered must be one that every version can compare."""
    from PySide6.QtCore import QSettings

    from app.views.main_window import MainWindow

    release = ("v26.12.26.1", ["out already"])
    test = ("v26.12.26.1.57", ["new"])
    monkeypatch.setattr(whatsnew, "packaged_version", lambda: "26.12.26.1 test bc6fd10")
    window = MainWindow()
    qtbot.addWidget(window)
    opened = []
    monkeypatch.setattr(
        window,
        "_open_whats_new",
        lambda current, entries: opened.append((current, entries)),
    )
    QSettings().setValue(whatsnew.QSETTINGS_KEY, release[0])
    monkeypatch.setattr(window, "_whats_new_entries", lambda: [test, release])
    window._maybe_show_whats_new()
    window._maybe_show_whats_new()
    assert opened == [("v26.12.26.1 test bc6fd10", [test])]
    assert "<h3>v26.12.26.1 test bc6fd10</h3>" in window._whats_new_html([test])
    assert "<h3>v26.12.26.1</h3>" in window._whats_new_html([release])
    later = ("v26.12.28.1", ["later"])
    monkeypatch.setattr(window, "_whats_new_entries", lambda: [later, release])
    window._maybe_show_whats_new()
    assert opened[-1] == ("v26.12.28.1", [later])
