# What's New: turns CHANGELOG.md into dialog entries and decides when the
# dialog should open by itself. The changelog is the release history (the
# release workflow and bundle_version.py both treat its first `## [v...]`
# heading as the running build's version), so it is the one place this app
# documents what changed; the dialog surfaces it instead of inventing a
# second source.
from __future__ import annotations

import html
import plistlib
import re
from pathlib import Path

# Keep-a-Changelog calver, same shape bundle_version.py validates:
#   ## [v26.10.31.1] - 2026-10-31
# A test version's build adds its own number: v26.10.31.1.57.
_HEADING = re.compile(
    r"^## \[(v\d{2}\.\d{2}\.\d{2}\.\d+(?:\.\d+)?)\](?: - (\d{4}-\d{2}-\d{2}))?\s*$"
)

# A markdown heading: hashes, then a space or the end of the line (`#42` is text).
_ANY_HEADING = re.compile(r"#{1,6}(\s|$)")

# Remembered between launches so the dialog opens only when a version the
# user has not been shown yet appears (first launch of the current version
# also counts: they have never been shown any entry).
QSETTINGS_KEY = "whatsnew/lastSeen"

BUNDLE_ID = "com.tekstitys.app"  # as in tekstitys.spec


def changelog_path() -> Path | None:
    """Where CHANGELOG.md lives: beside the package in the PyInstaller
    bundle (added to the spec's datas), else at the repo root next to
    `pyside/`."""
    package = Path(__file__).resolve().parents[2]  # services/ -> app/ -> pyside
    for candidate in (package / "CHANGELOG.md", package.parent / "CHANGELOG.md"):
        if candidate.is_file():
            return candidate
    return None


def parse_changelog(text: str) -> list[tuple[str, list[str]]]:
    """[(version, [change, ...])] newest first, from `## [vYY.MM.DD.N]`
    headings. [Unreleased] and ### section headers are skipped; bullets are
    kept whole (a bullet wrapped over several indented lines is joined), nested
    bullets flattened; other lines are skipped, and a blank line or a heading
    ends the bullet before it. The Sparkle appcast reads its notes here too
    (scripts/sparkle_appcast.py)."""
    entries: list[tuple[str, list[str]]] = []
    version: str | None = None
    items: list[str] = []
    open_bullet = False  # the last line was a bullet or a wrapped line of one
    for line in text.splitlines():
        was_open, open_bullet = open_bullet, False
        heading = _HEADING.match(line)
        if heading:
            if version:
                entries.append((version, items))
            version, items = heading.group(1), []
        elif line.startswith("## "):
            # [Unreleased] or any other section: stop collecting into a
            # version until the next release heading.
            if version:
                entries.append((version, items))
            version, items = None, []
        elif version:
            stripped = line.strip()
            if stripped.startswith("- "):
                items.append(stripped[2:])
                open_bullet = True
            elif (
                was_open
                and stripped
                and line[0] in " \t"
                and not _ANY_HEADING.match(stripped)
            ):
                items[-1] += " " + stripped
                open_bullet = True
    if version:
        entries.append((version, items))
    return entries


def note_html(text: str) -> str:
    """Escape, then the two inline marks the changelog uses. Code spans are taken
    out first (their contents are literal, `**` included) and put back last, so
    bold around code nests and the tags are always balanced."""
    text = text.replace("\x00", "")  # the placeholder byte
    spans: list[str] = []

    def stash(match: re.Match) -> str:
        spans.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00{len(spans) - 1}\x00"

    text = re.sub(r"`([^`]+)`", stash, text)
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], text)


def current_version(entries: list[tuple[str, list[str]]]) -> str | None:
    """The running build's version: the newest changelog heading, the same
    source bundle_version.py uses for local builds."""
    return entries[0][0] if entries else None


def packaged_version(app_dir: str | None = None) -> str | None:
    """The version the bundle was packaged with (CFBundleShortVersionString),
    or None in development runs: no Info.plist there, or that of the Python that
    runs the app (on a Mac it is in a bundle of its own).

    Release CI can tag a version newer than the latest changelog heading, so
    the packaged metadata is the authoritative source for the installed build;
    the changelog is the fallback bundle_version.py itself uses for local
    builds. PyInstaller lays the bundle out as Contents/MacOS next to
    Contents/Info.plist; QApplication.applicationDirPath() points at MacOS.
    """
    if app_dir is None:
        from PySide6.QtWidgets import QApplication

        app_dir = QApplication.applicationDirPath()
    info = Path(app_dir).parent / "Info.plist"
    try:
        with info.open("rb") as handle:
            bundle = plistlib.load(handle)
    except (OSError, ValueError):
        return None
    if bundle.get("CFBundleIdentifier") != BUNDLE_ID:
        return None
    version = bundle.get("CFBundleShortVersionString")
    return version if isinstance(version, str) and version else None


def shown_name(version: str) -> str:
    """A version as people see it. Only the test version that runs now can be in the
    changelog, and its name is in the bundle ("26.12.26.1 test bc6fd10")."""
    if version.count(".") == 4 and (packaged := packaged_version()):
        return f"v{packaged}"
    return version


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.lstrip("v").split("."))


def unseen_entries(
    entries: list[tuple[str, list[str]]], last_seen: str
) -> list[tuple[str, list[str]]]:
    """Entries newer than `last_seen`, compared numerically per segment so
    v26.10.31.10 sorts after v26.10.31.2. An empty `last_seen` returns
    everything; empty sections are dropped so the dialog never shows a bare
    heading."""
    seen_key = _version_key(last_seen) if last_seen else None
    unseen = [
        (v, items)
        for v, items in entries
        if items and (seen_key is None or _version_key(v) > seen_key)
    ]
    return unseen
