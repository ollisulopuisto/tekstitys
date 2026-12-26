"""What PyInstaller collects for Tekstitys.app that nothing in the app uses.

PyInstaller adds every plugin of a Qt module, and with a plugin the libraries it
needs; and Voikko twice. The app loads voikko/lib/libvoikko.1.dylib, and that one
finds its libraries in Frameworks itself, where PyInstaller points it: the ones
beside it are the second copy. rust/bin holds whisper's libraries from three
builds, of which whisper-cli loads one. scripts/ci/check_bundle_libraries.py checks in a
build that nothing refers to what is left out."""

import re

_QT = re.compile(
    r"Qt(Pdf|Quick|Qml|VirtualKeyboard|OpenGL)\w*(\.framework|\.abi3\.so)?"
)
_PLUGINS = {"libqpdf.dylib", "libqtvirtualkeyboardplugin.dylib"}
_OLD_WHISPER = re.compile(r"libggml(-[a-z]+)?\.dylib|libwhisper(\.1\.7\.6)?\.dylib")
_VOIKKO = "voikko/lib/libvoikko.1.dylib"


def left_out(name: str) -> bool:
    """`name` is a path in the bundle, as PyInstaller lists it."""
    parts = name.replace("\\", "/").split("/")
    return (
        any(_QT.fullmatch(part) for part in parts)
        or parts[-1] in _PLUGINS
        # Qt's own words in other languages; the app's text is English.
        or parts[:3] == ["PySide6", "Qt", "translations"]
        or _OLD_WHISPER.fullmatch(parts[-1]) is not None
        or parts == ["libvoikko.dylib"]
        or (parts[:2] == ["voikko", "lib"] and "/".join(parts) != _VOIKKO)
    )


def needed(collected: list) -> list:
    return [entry for entry in collected if not left_out(entry[0])]
