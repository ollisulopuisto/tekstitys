"""Updates through Sparkle: the bridge is inert unless the bundle is configured,
and every release path that sets one Sparkle key sets the other."""

import json
from pathlib import Path

import pytest

from app.services import updates
from app.shortcuts import COMMANDS

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((ROOT / "packaging/sparkle/config.json").read_text())


class FakeController:
    instances: list = []

    @classmethod
    def alloc(cls):
        return cls()

    def initWithStartingUpdater_updaterDelegate_userDriverDelegate_(self, start, *_):
        self.started = start
        self.checks = 0
        FakeController.instances.append(self)
        return self

    def checkForUpdates_(self, sender):
        self.checks += 1


def test_no_updates_without_a_configured_bundle(tmp_path):
    # A dev checkout and a bundle with only half the keys both stay silent.
    assert not updates.configured({})
    assert not updates.configured({"SUFeedURL": "https://x/appcast.xml"})
    assert not updates.configured({"SUPublicEDKey": "abc"})
    assert updates.configured({"SUFeedURL": "https://x/a.xml", "SUPublicEDKey": "abc"})
    assert not updates.Updater(bundle=None, loader=lambda _: FakeController).available()


def test_updater_starts_sparkle_and_checks_on_request(tmp_path):
    FakeController.instances.clear()
    framework = tmp_path / "Contents/Frameworks/Sparkle.framework"
    framework.mkdir(parents=True)
    plist = tmp_path / "Contents/Info.plist"
    import plistlib

    plist.write_bytes(
        plistlib.dumps({"SUFeedURL": "https://x/a.xml", "SUPublicEDKey": "abc"})
    )
    seen = []

    def loader(path):
        seen.append(path)
        return FakeController

    updater = updates.Updater(bundle=tmp_path, loader=loader)
    assert updater.available()
    updater.start()
    updater.start()  # idempotent
    updater.check()
    assert seen == [framework]
    assert len(FakeController.instances) == 1
    assert FakeController.instances[0].started is True
    assert FakeController.instances[0].checks == 1


def test_a_sparkle_that_fails_to_load_turns_updates_off(tmp_path):
    framework = tmp_path / "Contents/Frameworks/Sparkle.framework"
    framework.mkdir(parents=True)
    import plistlib

    (tmp_path / "Contents/Info.plist").write_bytes(
        plistlib.dumps({"SUFeedURL": "https://x/a.xml", "SUPublicEDKey": "abc"})
    )

    def broken(_path):
        raise ImportError("no objc")

    updater = updates.Updater(bundle=tmp_path, loader=broken)
    updater.start()
    assert not updater.available()
    updater.check()  # must not raise


def test_there_is_a_check_for_updates_command():
    assert "check_for_updates" in COMMANDS


def test_the_menu_item_runs_the_check(qtbot, monkeypatch):
    from PySide6.QtGui import QAction

    from app.views.main_window import MainWindow

    calls = []
    monkeypatch.setattr(updates.shared(), "check", lambda: calls.append(1))
    window = MainWindow()
    qtbot.addWidget(window)
    window.findChild(QAction, "check_for_updates").trigger()
    assert calls == [1]


def test_config_points_at_this_repos_latest_release_appcast():
    assert CONFIG["feed_url"] == (
        "https://github.com/ollisulopuisto/tekstitys/releases/latest/download/appcast.xml"
    )


def test_public_key_is_empty_or_a_32_byte_ed25519_key():
    import base64

    key = CONFIG["public_ed_key"]
    if key:
        assert len(base64.b64decode(key, validate=True)) == 32


@pytest.mark.parametrize("field", ["sparkle_version", "sparkle_sha256"])
def test_sparkle_download_is_pinned(field):
    # The workflow downloads Sparkle: a version and its checksum, never "latest".
    value = CONFIG[field]
    if field == "sparkle_version":
        assert value.count(".") == 2
    else:
        assert len(value) == 64 and int(value, 16) >= 0


def test_the_spec_adds_both_sparkle_keys_or_neither():
    spec = (ROOT / "pyside/tekstitys.spec").read_text()
    assert "SUFeedURL" in spec and "SUPublicEDKey" in spec
    assert "sparkle_info" in spec  # one dict, spread in together
