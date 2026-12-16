"""Apply direction A before signing/notarizing a DMG. macOS system tools only."""

from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Finder owns both real icons and their labels. None are painted into welcome.png.
APPLESCRIPT = """on run argv
    set rootPath to item 1 of argv
    set appName to item 2 of argv
    tell application "Finder"
        set rootFolder to POSIX file rootPath as alias
        open rootFolder
        set w to container window of rootFolder
        set current view of w to icon view
        set toolbar visible of w to false
        set statusbar visible of w to false
        set bounds of w to {80, 80, 855, 840}
        set opts to icon view options of w
        set arrangement of opts to not arranged
        set icon size of opts to 128
        set text size of opts to 16
        -- Preserve a matching colour if Finder uses it beyond the picture.
        -- The large picture, not this fallback, is the primary coverage method.
        set background color of opts to {5911, 6682, 8224}
        set picturePath to rootPath & "/.background/welcome.png"
        set background picture of opts to POSIX file picturePath
        set position of item appName of rootFolder to {199, 247}
        set position of item "Applications" of rootFolder to {576, 247}
        -- __EXTRA_POSITIONS__
        close w
        open rootFolder
        delay 2
        set bounds of container window of rootFolder to {80, 80, 855, 840}
        update rootFolder without registering applications
        delay 3
        close container window of rootFolder
    end tell
end run
"""


def run(*args: str) -> bytes:
    executables = {
        "hdiutil": "/usr/bin/hdiutil",
        "osascript": "/usr/bin/osascript",
        "sync": "/bin/sync",
    }
    command = [executables[args[0]], *args[1:]]
    # Fixed system executable, owned flags and paths, never a shell command.
    return subprocess.check_output(command, stderr=subprocess.STDOUT, timeout=600)  # noqa: S603


def _is_mounted(mounted: Path) -> bool:
    """Whether `hdiutil info` still lists a volume at this mount point.

    If hdiutil cannot say, assume it is mounted so the caller keeps failing."""
    try:
        info = plistlib.loads(run("hdiutil", "info", "-plist"))
    except (subprocess.CalledProcessError, plistlib.InvalidFileException, ValueError):
        return True
    return any(
        entity.get("mount-point") == str(mounted)
        for image in info.get("images", [])
        for entity in image.get("system-entities", [])
    )


def detach(mounted: Path, attempts: int = 3, delay: float = 2.0) -> None:
    """Detach the styling volume without forcing it.

    A runner once failed with "detach failed - No such file or directory": the
    mount was already gone, so there was nothing left to detach. That is not an
    error. A volume that is still mounted is retried a few times (it can be
    briefly busy after Finder), then the failure stands: a possibly busy disk is
    never force-detached."""
    for attempt in range(1, attempts + 1):
        try:
            run("hdiutil", "detach", str(mounted))
            return
        except subprocess.CalledProcessError:
            if not _is_mounted(mounted):
                print(f"{mounted} is already detached")
                return
            if attempt == attempts:
                raise
            time.sleep(delay)


# What hdiutil prints when the image is still held a moment after a detach.
_BUSY_MARKERS = (b"Resource temporarily unavailable", b"Resource busy")


def convert_when_free(
    *args: str,
    attempts: int = 7,
    delay: float = 3.0,
    max_delay: float = 60.0,
    partial: Path | None = None,
) -> bytes:
    """Run an `hdiutil convert`, retrying while the image is still busy.

    Right after `hdiutil detach` the writable image can be held for a while
    ("convert failed - Resource temporarily unavailable" on a runner). Five
    tries 3 s apart were not enough there (release run 49089059901), so the
    wait doubles from `delay` up to `max_delay`: about 2.5 minutes in all. Only
    that kind of failure is retried; any other error, or an image that stays
    busy past the last try, fails as before. `partial` is a half-written output
    removed before a retry."""
    for attempt in range(1, attempts + 1):
        try:
            return run(*args)
        except subprocess.CalledProcessError as exc:
            output = exc.output or b""
            if attempt == attempts or not any(m in output for m in _BUSY_MARKERS):
                raise
            print(f"hdiutil convert busy (attempt {attempt}/{attempts}); retrying")
            if partial is not None:
                partial.unlink(missing_ok=True)
            time.sleep(delay)
            delay = min(delay * 2, max_delay)
    raise AssertionError("unreachable")


def restyle(
    image: Path,
    app_name: str,
    background: Path,
    extras: dict[str, tuple[int, int]] | None = None,
) -> None:
    if sys.platform != "darwin":
        raise RuntimeError("Finder DMG styling requires macOS; no image was changed")
    image = image.resolve(strict=True)
    background = background.resolve(strict=True)
    if Path(app_name).name != app_name or not app_name.endswith(".app"):
        raise ValueError("Expected the exact top-level .app filename")
    # A sibling temporary directory makes final replacement atomic. A failure at
    # any earlier stage leaves the original DMG intact, including its signature.
    with tempfile.TemporaryDirectory(prefix=".dmg-welcome-", dir=image.parent) as td:
        work = Path(td)
        writable = work / "writable.dmg"
        mounted = work / "mounted"
        mounted.mkdir()
        print(
            run(
                "hdiutil", "convert", str(image), "-format", "UDRW", "-o", str(writable)
            ).decode()
        )
        attached = False
        try:
            result = plistlib.loads(
                run(
                    "hdiutil",
                    "attach",
                    str(writable),
                    "-readwrite",
                    "-nobrowse",
                    "-noautoopen",
                    "-mountpoint",
                    str(mounted),
                    "-plist",
                )
            )
            attached = True
            if not any(
                e.get("mount-point") == str(mounted)
                for e in result.get("system-entities", [])
            ):
                raise RuntimeError("hdiutil did not mount the requested image")
            if not (mounted / app_name).is_dir():
                raise RuntimeError(f"Mounted image is missing {app_name}")
            applications = mounted / "Applications"
            if applications.is_symlink():
                if os.readlink(applications) != "/Applications":
                    raise RuntimeError("Unexpected Applications link target")
            elif applications.exists():
                raise RuntimeError(
                    "Applications exists but is not the expected symlink"
                )
            else:
                applications.symlink_to("/Applications")
            declared = extras or {}
            for name, (x, y) in declared.items():
                if (
                    '"' in name
                    or name.startswith(".")
                    or name in (app_name, "Applications")
                ):
                    raise ValueError(f"Bad layout payload name: {name!r}")
                if not (0 <= x <= 2000 and 0 <= y <= 2000):
                    raise ValueError(f"Layout position out of range for {name!r}")
            visible = [
                p.name
                for p in mounted.iterdir()
                if not p.name.startswith(".")
                and p.name not in (app_name, "Applications")
            ]
            unknown = [name for name in visible if name not in declared]
            if unknown:
                raise RuntimeError(
                    f"Unexpected visible payload files need an explicit layout: {unknown}"
                )
            missing = [name for name in declared if name not in visible]
            if missing:
                raise RuntimeError(
                    f"Layout-declared payload files missing from image: {missing}"
                )
            for name in declared:
                payload = mounted / name
                if payload.is_symlink() or not payload.is_file():
                    raise RuntimeError(
                        f"Refusing a non-file or symlinked payload: {name}"
                    )
            bg_dir = mounted / ".background"
            if bg_dir.is_symlink():
                raise RuntimeError("Refusing a symlinked background directory")
            bg_dir.mkdir(exist_ok=True)
            picture = bg_dir / "welcome.png"
            if picture.is_symlink():
                raise RuntimeError("Refusing a symlinked background image")
            shutil.copyfile(background, picture)
            extra_lines = "".join(
                f'        set position of item "{name}" of rootFolder to {{{x}, {y}}}\n'
                for name, (x, y) in declared.items()
            )
            script = work / "layout.applescript"
            script.write_text(
                APPLESCRIPT.replace("        -- __EXTRA_POSITIONS__\n", extra_lines)
            )
            print(run("osascript", str(script), str(mounted), app_name).decode())
            ds_store = mounted / ".DS_Store"
            if not ds_store.is_file() or ds_store.stat().st_size == 0:
                raise RuntimeError("Finder did not save the layout")
            run("sync")
            detach(mounted)
            attached = False
            final = work / "styled.dmg"
            print(
                convert_when_free(
                    "hdiutil",
                    "convert",
                    str(writable),
                    "-format",
                    "UDZO",
                    "-imagekey",
                    "zlib-level=9",
                    "-o",
                    str(final),
                    partial=final,
                ).decode()
            )
            print(run("hdiutil", "verify", str(final)).decode())
            os.replace(final, image)
        finally:
            if attached:
                # Do not force-detach a possibly busy disk. Failure is visible.
                detach(mounted, attempts=1)
    print(f"DMG welcome layout saved: {image.name}; sign/notarize only after this step")
    if (
        os.environ.get("DMG_WELCOME_CAPTURE_LOG") == "1"
        and os.environ.get("GITHUB_ACTIONS") == "true"
    ):
        # Evidence runs after atomic replacement, outside the packaging transaction.
        from capture import capture_image  # noqa: PLC0415 - optional CI evidence

        try:
            capture_image(image)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"DMG_WELCOME_CAPTURE_UNAVAILABLE: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("app_name")
    parser.add_argument("background", type=Path)
    parser.add_argument(
        "--extra",
        action="append",
        default=[],
        metavar="NAME=X,Y",
        help="Visible payload file with an explicit layout position; "
        "undeclared extras still fail closed.",
    )
    args = parser.parse_args()
    extras: dict[str, tuple[int, int]] = {}
    for spec in args.extra:
        name, sep, coords = spec.partition("=")
        try:
            x_text, y_text = coords.split(",")
            extras[name] = (int(x_text), int(y_text))
        except ValueError:
            parser.error(f"--extra expects NAME=X,Y, got {spec!r}")
        if not sep or not name:
            parser.error(f"--extra expects NAME=X,Y, got {spec!r}")
    try:
        restyle(args.image, args.app_name, args.background, extras)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            print(exc.output.decode(errors="replace"), file=sys.stderr)
        parser.exit(1, f"DMG styling failed: {exc}\n")


if __name__ == "__main__":
    main()
