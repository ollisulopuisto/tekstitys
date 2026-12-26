"""Follow every library reference in a packaged app, as macOS does at launch.

    check_bundle_libraries.py Tekstitys.app

A reference to a file that is not in the app fails: the part that needs it would
not start. What is left out of the app (scripts/bundle_contents.py) must therefore
be what nothing refers to; the names of the files alone do not tell that."""

import os
import struct
import sys
from collections.abc import Callable
from pathlib import Path

_MACHO, _FAT = b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"
_ARM64 = 0x0100000C
_RPATH = 0x8000001C
# LC_LOAD_DYLIB and LC_REEXPORT_DYLIB. A weak one (0x80000018) may be missing.
_NEEDED = {0xC, 0x8000001F}


def references(path: Path) -> tuple[list[str], list[str]] | None:
    """The libraries a file needs and where it looks for them (its rpaths); None
    when it is not a program or library for a Mac."""
    with path.open("rb") as file:
        magic = file.read(4)
        start = 0
        if magic == _FAT:
            (count,) = struct.unpack(">I", file.read(4))
            for _ in range(min(count, 16)):
                cpu, _, offset, _, _ = struct.unpack(">5I", file.read(20))
                if cpu == _ARM64:
                    start = offset
            file.seek(start)
            magic = file.read(4)
        if magic != _MACHO:
            return None
        file.seek(start + 16)
        count, size = struct.unpack("<2I", file.read(8))
        file.seek(start + 32)
        commands = file.read(size)
    needed, rpaths, at = [], [], 0
    for _ in range(count):
        command, length = struct.unpack_from("<2I", commands, at)
        if command in _NEEDED or command == _RPATH:
            (name,) = struct.unpack_from("<I", commands, at + 8)
            text = commands[at + name : at + length].split(b"\0")[0].decode()
            (rpaths if command == _RPATH else needed).append(text)
        at += length
    return needed, rpaths


def missing(
    app: Path, left_out: Callable[[str], bool] = lambda name: False
) -> list[str]:
    """What the app refers to and does not have. `left_out` tells which files (by
    their path in Frameworks or Resources) to act as if they were not there."""
    app = app.resolve()
    programs = app / "Contents/MacOS"

    def there(path: str) -> bool:
        if not os.path.exists(path):
            return False
        for name in {path, os.path.realpath(path)}:
            parts = os.path.relpath(name, app / "Contents").split(os.sep)
            if parts[0] in ("Frameworks", "Resources") and left_out(
                "/".join(parts[1:])
            ):
                return False
        return True

    found = []
    shared = [
        rpath
        for program in programs.iterdir()
        for rpath in (references(program) or ([], []))[1]
    ]
    for path in sorted(app.rglob("*")):
        if path.is_symlink() or not path.is_file() or not there(str(path)):
            continue
        read = references(path)
        if read is None:
            continue
        needed, rpaths = read

        def full(text: str, loader: Path = path.parent) -> str:
            text = text.replace("@loader_path", str(loader))
            return os.path.normpath(text.replace("@executable_path", str(programs)))

        for name in needed:
            if name.startswith("@rpath/"):
                places = [
                    full(f"{rpath}/{name.removeprefix('@rpath/')}")
                    for rpath in rpaths + shared
                ]
            elif name.startswith("@"):
                places = [full(name)]
            elif name.startswith(("/usr/lib/", "/System/")):
                continue
            else:
                places = []  # a file of the Mac that built the app
            if not any(map(there, places)):
                found.append(f"{path.relative_to(app)} needs {name}")
    return found


def main() -> int:
    found = missing(Path(sys.argv[1]))
    for line in found:
        print(f"::error::{line}")
    if not found:
        print("Every library the app refers to is in it.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
