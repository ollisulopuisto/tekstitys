#!/usr/bin/env python3
"""Sign the release DMG for Sparkle and write appcast.xml next to it.

Run by the release workflow after the DMG is notarized and stapled (stapling
changes the file, so the signature must come last). The appcast is published
as a release asset; the app reads it through
`releases/latest/download/appcast.xml`.

Inert without the SPARKLE_ED_PRIVATE_KEY repository secret (the build warns:
that release will not reach installed apps). The app's public key is derived
from the same secret at build time (sparkle_public_key.py), so the two cannot
drift.
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DMG_NAME = "Tekstitys-macos-arm64.dmg"
SPARKLE_NS = "http://www.andymatuschak.org/xml-namespaces/sparkle"


def private_key(environ) -> str:
    """The signing key from the repository secret (owner-wide name first)."""
    return environ.get("SPARKLE_ED_PRIVATE_KEY") or environ.get(
        "SPARKLE_PRIVATE_KEY", ""
    )


def parse_sign_update(output: str) -> tuple[str, int]:
    """(signature, length) from `sign_update`'s `sparkle:edSignature="…" length="…"`."""
    sig = re.search(r'sparkle:edSignature="([^"]+)"', output)
    length = re.search(r'length="(\d+)"', output)
    if not sig or not length:
        raise ValueError(f"Unexpected sign_update output: {output!r}")
    return sig.group(1), int(length.group(1))


# A markdown heading: hashes, then a space or the end of the line (`#42` is text).
_HEADING = re.compile(r"#{1,6}(\s|$)")


def notes_for(changelog: str, version: str) -> list[str]:
    """The bullets under `## [vVERSION]`, each whole: a bullet wrapped over several
    lines is joined, and an indented sub-bullet is an item of its own. A blank line
    or a heading ends the bullet before it. Empty when that release has no section."""
    items: list[str] = []
    inside = False
    open_bullet = False  # the last line was a bullet or a wrapped line of one
    for line in changelog.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line.startswith(f"## [v{version}]")
            open_bullet = False
            continue
        if not inside:
            continue
        text = line.strip()
        if text.startswith("- "):
            items.append(text[2:])
            open_bullet = True
        elif text and not _HEADING.match(text) and open_bullet and line[0] in " \t":
            items[-1] += " " + text  # a wrapped line of the bullet above
        else:
            open_bullet = False
    return items


def _inline(text: str) -> str:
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


def require_notes(notes: list[str], version: str, is_tag: bool) -> None:
    """A release without notes would show an empty update dialog."""
    if is_tag and not notes:
        raise SystemExit(
            f"CHANGELOG.md has no entries under '## [v{version}]': move the "
            "Unreleased entries under that heading before tagging"
        )


def build_appcast(
    *,
    version: str,
    repo: str,
    length: int,
    signature: str,
    notes: list[str],
    pub_date: str,
    min_system: str,
) -> str:
    if not signature:
        raise ValueError("An appcast item without a signature would be rejected")
    url = f"https://github.com/{repo}/releases/download/v{version}/{DMG_NAME}"
    body = "".join(f"<li>{_inline(n)}</li>" for n in notes)
    # CDATA cannot contain "]]>"; the notes are already HTML-escaped, so it never
    # appears raw, but split it defensively if escaping ever changes.
    description = (f"<ul>{body}</ul>" if body else "").replace("]]>", "]]]]><![CDATA[>")
    return f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="{SPARKLE_NS}">
  <channel>
    <title>Tekstitys</title>
    <item>
      <title>Version {html.escape(version)}</title>
      <pubDate>{pub_date}</pubDate>
      <sparkle:version>{html.escape(version)}</sparkle:version>
      <sparkle:shortVersionString>{html.escape(version)}</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>{html.escape(min_system)}</sparkle:minimumSystemVersion>
      <description><![CDATA[{description}]]></description>
      <enclosure url="{html.escape(url)}" length="{length}" type="application/x-apple-diskimage" sparkle:edSignature="{html.escape(signature)}"/>
    </item>
  </channel>
</rss>
"""


def main(argv: list[str]) -> int:
    dmg, sign_update, out = (Path(a) for a in argv[1:4])
    key = private_key(os.environ)
    if not key:
        print("::warning::No SPARKLE_ED_PRIVATE_KEY secret: no appcast, no updates.")
        return 0
    sys.path.insert(0, str(ROOT / "scripts"))
    from bundle_version import bundle_version

    version = bundle_version(ROOT)
    # The key lives in a private temp file only while sign_update runs.
    fd, key_file = tempfile.mkstemp()
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(key)
        result = subprocess.run(
            [str(sign_update), "--ed-key-file", key_file, str(dmg)],
            capture_output=True,
            text=True,
            check=True,
        )
    finally:
        os.unlink(key_file)
    signature, length = parse_sign_update(result.stdout)
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    notes = notes_for(changelog, version)
    require_notes(notes, version, os.environ.get("GITHUB_REF_TYPE") == "tag")
    out.write_text(
        build_appcast(
            version=version,
            repo=os.environ.get("GITHUB_REPOSITORY", "ollisulopuisto/tekstitys"),
            length=length,
            signature=signature,
            notes=notes,
            pub_date=format_datetime(datetime.now(timezone.utc)),
            min_system="15.0",
        ),
        encoding="utf-8",
    )
    print(f"Wrote {out} for {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
