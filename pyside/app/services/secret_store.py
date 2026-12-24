"""Where secrets are kept: for now in the settings, in plain text."""

import sys  # noqa: F401

from PySide6.QtCore import QSettings

PORTAL_TOKEN = "portal/token"


class StoreError(RuntimeError):
    pass


class PlainSettings:
    def read(self, name: str) -> str:
        return str(QSettings().value(name, "", type=str) or "")

    def write(self, name: str, value: str) -> None:
        QSettings().setValue(name, value)


Keychain = PlainSettings
_backend = PlainSettings


def backend_for(platform: str):
    return PlainSettings


def read(name: str) -> str:
    return PlainSettings().read(name)


def write(name: str, value: str) -> None:
    PlainSettings().write(name, value)


def move_from_settings() -> None:
    pass
