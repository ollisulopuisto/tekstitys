"""What PyInstaller collects for Tekstitys.app that nothing in the app uses.

PyInstaller adds every plugin of a Qt module, and with a plugin the libraries it
needs; and a second Voikko, as the name of the library is in our code. The app
loads its own Voikko from voikko/lib (see scripts/voikko)."""

import re

_QT = re.compile(
    r"Qt(Pdf|Quick|Qml|VirtualKeyboard|OpenGL)\w*(\.framework|\.abi3\.so)?"
)
_PLUGINS = {"libqpdf.dylib", "libqtvirtualkeyboardplugin.dylib"}
_SECOND_VOIKKO = re.compile(r"lib(voikko|hfstospell|icudata|icuuc)\b.*\.dylib")


def left_out(name: str) -> bool:
    """`name` is a path in the bundle, as PyInstaller lists it."""
    parts = name.replace("\\", "/").split("/")
    return (
        any(_QT.fullmatch(part) for part in parts)
        or parts[-1] in _PLUGINS
        # Qt's own words in other languages; the app's text is English.
        or parts[:3] == ["PySide6", "Qt", "translations"]
        or (len(parts) == 1 and _SECOND_VOIKKO.fullmatch(name) is not None)
    )


def needed(collected: list) -> list:
    return [entry for entry in collected if not left_out(entry[0])]
