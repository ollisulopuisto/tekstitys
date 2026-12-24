"""Secrets are kept in the Keychain, not in the settings file.

tests/conftest.py swaps the real store for one in memory, and fails every test
that leaves something that looks like a secret in the settings."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings

from app.portal_client import PortalError
from app.services import secret_store
from app.services.secret_store import PORTAL_TOKEN, Keychain, StoreError
from app.views.portal_dialog import URL_KEY, portal_from_settings
from app.views.settings_window import SettingsWindow

ROOT = Path(__file__).resolve().parents[2]
NOT_FOUND, DENIED = -25300, -128


class FakeSecurity(SimpleNamespace):
    """The four calls of Apple's Security framework that the app uses."""

    def __init__(self):
        names = (
            "kSecClass kSecClassGenericPassword kSecAttrService kSecAttrAccount"
            " kSecAttrLabel kSecValueData kSecReturnData kSecMatchLimit"
            " kSecMatchLimitOne"
        )
        super().__init__(
            **{name: name for name in names.split()},
            errSecSuccess=0,
            errSecItemNotFound=NOT_FOUND,
        )
        self.items = {}
        self.refuses = 0

    def _key(self, query):
        assert query["kSecClass"] == "kSecClassGenericPassword"
        return query["kSecAttrService"], query["kSecAttrAccount"]

    def _status(self, query):
        return self.refuses or (0 if self._key(query) in self.items else NOT_FOUND)

    def SecItemCopyMatching(self, query, _):
        assert query["kSecReturnData"] is True
        status = self._status(query)
        return status, None if status else self.items[self._key(query)]

    def SecItemAdd(self, query, _):
        assert self._key(query) not in self.items
        if not self.refuses:
            self.items[self._key(query)] = query["kSecValueData"]
        return self.refuses, None

    def SecItemUpdate(self, query, changes):
        status = self._status(query)
        if not status:
            self.items[self._key(query)] = changes["kSecValueData"]
        return status

    def SecItemDelete(self, query):
        status = self._status(query)
        if not status:
            del self.items[self._key(query)]
        return status

    def SecCopyErrorMessageString(self, status, _):
        return f"status {status}"


@pytest.fixture
def security(monkeypatch):
    fake = FakeSecurity()
    monkeypatch.setitem(sys.modules, "Security", fake)
    monkeypatch.setattr(secret_store, "_backend", Keychain)
    return fake


def test_a_secret_is_kept_changed_and_removed(security):
    assert secret_store.read(PORTAL_TOKEN) == ""
    for value in ("first", "sää 🔑"):
        secret_store.write(PORTAL_TOKEN, value)
        assert secret_store.read(PORTAL_TOKEN) == value
        assert len(security.items) == 1
    for _ in range(2):  # removing what is not there is fine
        secret_store.write(PORTAL_TOKEN, "")
        assert secret_store.read(PORTAL_TOKEN) == "" and not security.items


def test_a_token_from_an_older_version_moves_out_of_the_settings(security):
    QSettings().setValue(PORTAL_TOKEN, "old")
    secret_store.move_from_settings()
    assert not QSettings().contains(PORTAL_TOKEN)
    assert secret_store.read(PORTAL_TOKEN) == "old"


def test_a_token_is_not_lost_when_the_keychain_refuses_it(security):
    QSettings().setValue(PORTAL_TOKEN, "old")
    security.refuses = DENIED
    secret_store.move_from_settings()  # no error at launch
    assert secret_store.read(PORTAL_TOKEN) == "old"
    security.refuses = 0
    assert secret_store.read(PORTAL_TOKEN) == "old"
    assert not QSettings().contains(PORTAL_TOKEN)


def test_a_refusal_is_said_and_nothing_is_written_elsewhere(security, qtbot):
    from test_settings_window import FakeCore, FakeUpdater

    security.refuses = DENIED
    with pytest.raises(StoreError, match="Keychain.*status -128"):
        secret_store.write(PORTAL_TOKEN, "x")
    QSettings().setValue(URL_KEY, "https://review.example.com")
    with pytest.raises(PortalError, match="Keychain"):
        portal_from_settings()

    window = SettingsWindow(FakeCore(), updater=FakeUpdater())
    qtbot.addWidget(window)
    window.open_pane("Accounts")
    assert "Keychain" in window.portal_status.text()
    window.portal_token.setText("typed")
    assert "Keychain" in window.portal_status.text()
    assert not QSettings().contains(PORTAL_TOKEN)


def test_a_token_that_could_not_be_read_is_not_deleted(security, qtbot):
    from test_settings_window import FakeCore, FakeUpdater

    secret_store.write(PORTAL_TOKEN, "kept")
    security.refuses = DENIED
    window = SettingsWindow(FakeCore(), updater=FakeUpdater())
    qtbot.addWidget(window)
    security.refuses = 0
    window.portal_url.setText("https://review.example.com")
    assert secret_store.read(PORTAL_TOKEN) == "kept"


def test_a_mac_uses_the_keychain():
    assert secret_store.backend_for("darwin") is Keychain


def test_the_real_keychain_is_tried_on_a_mac_and_in_the_signed_app():
    """The tests above use a stand-in; these two meet Apple's own."""
    workflows = ROOT / ".github/workflows"
    assert "scripts/keychain_ci_smoke.py" in (workflows / "macos-tests.yml").read_text()
    assert "--keychain-smoke" in (workflows / "release.yml").read_text()


def test_the_old_token_moves_when_the_app_starts(security, qapp, monkeypatch):
    """Not first when someone opens Settings or publishes."""
    from app import main

    class Started(Exception):
        pass

    def window():
        raise Started

    monkeypatch.setattr(main, "MainWindow", window)
    monkeypatch.setattr(main, "QApplication", lambda _argv: qapp)
    monkeypatch.setattr(main, "ensure_macos_app_name", lambda: None)
    monkeypatch.setattr(main, "_use_installed_default_font", lambda _app: None)
    monkeypatch.setattr(main.theme, "install", lambda _app: None)
    monkeypatch.setattr(sys, "argv", ["Tekstitys"])
    qapp.setOrganizationName("Tekstitys")
    qapp.setApplicationName("Tekstitys")
    QSettings().setValue(PORTAL_TOKEN, "old")
    with pytest.raises(Started):
        main.main()
    assert not QSettings().contains(PORTAL_TOKEN)
    assert list(security.items.values()) == [b"old"]


def test_a_token_is_tested_only_once_it_is_kept(security, qtbot, monkeypatch):
    """Publishing reads the kept token, so "Connected" must be about that one."""
    from test_settings_window import FakeCore, FakeUpdater

    from app.views import settings_window as module

    tested = []

    def portal(_url, token, **_):
        tested.append((token, secret_store.read(PORTAL_TOKEN)))
        return SimpleNamespace(series=lambda: [])

    monkeypatch.setattr(module, "Portal", portal)
    window = SettingsWindow(FakeCore(), updater=FakeUpdater())
    qtbot.addWidget(window)
    window.open_pane("Accounts")
    window.portal_url.setText("https://review.example.com")
    security.refuses = DENIED
    window.portal_token.setText("typed")
    window.portal_button.click()
    qtbot.wait(100)
    assert "Keychain" in window.portal_status.text() and tested == []

    # The same button tries again once the Keychain is open.
    security.refuses = 0
    window.portal_button.click()
    qtbot.waitUntil(lambda: "Connected" in window.portal_status.text())
    assert tested == [("typed", "typed")]
