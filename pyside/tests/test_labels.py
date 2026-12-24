"""Names are stored in sentence case; a Mac's English menus and buttons show
them in Title Case, built from the rule in Selkeä's MAC.md."""

import pytest

from app import labels


@pytest.mark.parametrize(
    "stored, shown",
    [
        ("fit timeline", "Fit Timeline"),
        ("open video…", "Open Video…"),
        ("b-roll reel…", "B-roll Reel…"),
        ("what's new…", "What's New…"),
        ("save project", "Save Project"),
        ("go to the end of it", "Go to the End of It"),  # small words stay low
        ("back to front", "Back to Front"),
        ("the end", "The End"),  # first word is always capitalised
        ("show in macOS", "Show in macOS"),  # an inner capital is left alone
        ("sync iCloud", "Sync iCloud"),
        ("apply to all", "Apply to All"),
        ("fix orphans", "Fix Orphans"),
        ("◀ shift start", "◀ Shift Start"),
        ("shift end ▶", "Shift End ▶"),
        ("import from the portal", "Import from the Portal"),
        ("copy into a new project", "Copy into a New Project"),
        ("render with captions", "Render with Captions"),
        ("send via portal", "Send via Portal"),
        ("frames per second", "Frames per Second"),
        ("workspace: the edit", "Workspace: The Edit"),  # a new start after a colon
        ("shift by 10 ms", "Shift by 10 ms"),  # a unit after a number stays
        ("skip 1 s back", "Skip 1 s Back"),
        ("", ""),
    ],
)
def test_title_case_follows_the_selkea_rule(stored, shown):
    assert labels.title_case(stored) == shown


def test_a_label_is_title_case_on_a_mac_and_sentence_case_elsewhere(monkeypatch):
    monkeypatch.setattr(labels, "on_mac", lambda: True)
    assert labels.label("fix orphans") == "Fix Orphans"
    monkeypatch.setattr(labels, "on_mac", lambda: False)
    assert labels.label("fix orphans") == "fix orphans"


@pytest.mark.parametrize("platform, mac", [("darwin", True), ("linux", False)])
def test_title_case_is_for_a_mac(monkeypatch, platform, mac):
    monkeypatch.setattr(labels.sys, "platform", platform)
    assert labels.label("fit timeline") == ("Fit Timeline" if mac else "fit timeline")


def test_a_hyphen_or_apostrophe_does_not_start_a_new_word():
    assert labels.title_case("what's a b-roll reel") == "What's a B-roll Reel"
