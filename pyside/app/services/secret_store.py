"""Where secrets are kept: the Keychain on a Mac, never the settings file.

The settings file is plain text that backups and other programs read."""

import sys
from typing import Any

from PySide6.QtCore import QSettings

PORTAL_TOKEN = "portal/token"

SERVICE = "Tekstitys"
LABELS = {PORTAL_TOKEN: "Tekstitys review portal"}


class StoreError(RuntimeError):
    pass


class Keychain:
    """Generic passwords in the user's login keychain."""

    def __init__(self):
        import Security

        self._api: Any = Security

    def _query(self, name: str, **more: Any) -> dict:
        api = self._api
        return {
            api.kSecClass: api.kSecClassGenericPassword,
            api.kSecAttrService: SERVICE,
            api.kSecAttrAccount: name,
            **{getattr(api, key): value for key, value in more.items()},
        }

    def _fail(self, what: str, status: int) -> StoreError:
        why = self._api.SecCopyErrorMessageString(status, None) or status
        return StoreError(f"The Keychain did not {what} it: {why}")

    def read(self, name: str) -> str:
        status, data = self._api.SecItemCopyMatching(
            self._query(
                name, kSecReturnData=True, kSecMatchLimit=self._api.kSecMatchLimitOne
            ),
            None,
        )
        if status == self._api.errSecItemNotFound:
            return ""
        if status != self._api.errSecSuccess:
            raise self._fail("give", status)
        return bytes(data).decode("utf-8")

    def write(self, name: str, value: str) -> None:
        api, query = self._api, self._query(name)
        if not value:
            status = api.SecItemDelete(query)
            if status not in (api.errSecSuccess, api.errSecItemNotFound):
                raise self._fail("remove", status)
            return
        data = value.encode("utf-8")
        status = api.SecItemUpdate(query, {api.kSecValueData: data})
        if status == api.errSecItemNotFound:
            new = self._query(
                name, kSecValueData=data, kSecAttrLabel=LABELS.get(name, SERVICE)
            )
            status, _ = api.SecItemAdd(new, None)
        if status != api.errSecSuccess:
            raise self._fail("keep", status)


class PlainSettings:
    """For running from source on Linux or Windows; the app itself is for Macs."""

    def read(self, name: str) -> str:
        return str(QSettings().value(name, "", type=str) or "")

    def write(self, name: str, value: str) -> None:
        QSettings().setValue(name, value)


def backend_for(platform: str) -> type:
    return Keychain if platform == "darwin" else PlainSettings


_backend = backend_for(sys.platform)


def read(name: str) -> str:
    """The secret, or an empty string. Raises StoreError when it is refused."""
    store = _backend()
    if isinstance(store, PlainSettings):
        return store.read(name)
    # Versions up to 26.12.24.1 kept it in the settings. It leaves them only
    # once the new place has it.
    old = PlainSettings().read(name)
    if not old:
        return store.read(name)
    try:
        store.write(name, old)
    except StoreError:
        return old
    QSettings().remove(name)
    return old


def write(name: str, value: str) -> None:
    """Keep the secret; an empty one is removed. Raises StoreError when refused."""
    store = _backend()
    store.write(name, value)
    if not isinstance(store, PlainSettings):
        QSettings().remove(name)


def move_from_settings() -> None:
    """At launch: a token kept by an older version should not wait in plain text
    until someone happens to use it. Without one, the Keychain is not touched."""
    if PlainSettings().read(PORTAL_TOKEN):
        read(PORTAL_TOKEN)


def smoke() -> str:
    """Release check (`Tekstitys --keychain-smoke`): the packaged app has what it
    takes to ask the Keychain. It asks for something that is not there, so
    nothing is written and macOS does not ask for permission."""
    if Keychain().read("smoke/not-there"):
        raise RuntimeError("the Keychain has an item it should not have")
    return "The Keychain answers"
