#!/usr/bin/env python3
"""Test versions: a build of `main` for those who chose "Offer test versions too".

    early_version.py stamp BASE NUMBER          before the build
    early_version.py name NEW                   its number and its name
    early_version.py feed CURRENT NEW OUT       after it is published

BASE is the release people have now (`v26.12.26.1`). The test version is numbered
after it, `26.12.26.1.57`, so Sparkle puts it above that release and below every
later one. Only the build's own copy of CHANGELOG.md is changed: from its first
heading come the version, the update window's notes and What's New.
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "pyside")]

from sparkle_appcast import SPARKLE_NS, notes_for  # noqa: E402

_VERSION = f"{{{SPARKLE_NS}}}version"
_CHANNEL = f"{{{SPARKLE_NS}}}channel"


def stamp(changelog: str, base: str, number: int, day: str) -> str:
    """The changelog with all that is newer than `base` under one heading."""
    heading = re.search(rf"^## \[{re.escape(base)}\]", changelog, re.MULTILINE)
    if not re.fullmatch(r"v\d\d\.\d\d\.\d\d\.\d+", base) or not heading:
        raise SystemExit(f"CHANGELOG.md has no release {base!r} to build on")
    newer = changelog[: heading.start()]
    first = re.search(r"^## ", newer, re.MULTILINE)
    news = newer[first.start() :] if first else ""
    news = re.sub(r"^## .*\n", "", news, flags=re.MULTILINE).strip("\n")
    version = f"{base}.{number}"
    text = (
        f"# Changelog\n\n## [{version}] - {day}\n\n{news}\n\n"
        f"{changelog[heading.start() :]}"
    )
    if not notes_for(text, version.removeprefix("v")):
        raise SystemExit(f"CHANGELOG.md has nothing new since {base}")
    return text


def _order(item: ET.Element) -> tuple[int, ...]:
    return tuple(int(part) for part in item.findtext(_VERSION, "").split("."))


def offer(current: str, new: str) -> str:
    """The `current` feed with the test version of `new` in it. The release stays as
    it is, and an older test version makes room."""
    ET.register_namespace("sparkle", SPARKLE_NS)
    feed = ET.fromstring(current)
    channel = feed.find("channel")
    items = channel.findall("item")
    releases = [item for item in items if item.find(_CHANNEL) is None]
    tests = [item for item in items if item.find(_CHANNEL) is not None]
    item = ET.fromstring(new).find("channel/item")
    if item.find(_CHANNEL) is None:
        raise SystemExit("The new version is not marked as a test version")
    if not releases:
        raise SystemExit("The feed has no release in it")
    if _order(item)[:-1] != max(map(_order, releases)):
        raise SystemExit("Another release is out now: build the test version again")
    if any(_order(item) < _order(old) for old in tests):
        raise SystemExit("A newer test version is already offered")
    for old in tests:
        channel.remove(old)
    channel.append(item)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(feed, "unicode")


def main(argv: list[str]) -> int:
    if argv[1] == "stamp":
        path = ROOT / "CHANGELOG.md"
        text = path.read_text(encoding="utf-8")
        path.write_text(
            stamp(text, argv[2], int(argv[3]), date.today().isoformat()),
            encoding="utf-8",
        )
    elif argv[1] == "name":
        item = ET.parse(argv[2]).find("channel/item")
        name = item.findtext(f"{{{SPARKLE_NS}}}shortVersionString", "")
        print(item.findtext(_VERSION), name)
    elif argv[1] == "feed":
        current, new = (Path(a).read_text(encoding="utf-8") for a in argv[2:4])
        Path(argv[4]).write_text(offer(current, new), encoding="utf-8")
    else:
        raise SystemExit(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
