#!/usr/bin/env python3
"""Sign the release DMG for Sparkle and write appcast.xml next to it.

Run by the release workflow after the DMG is notarized and stapled (stapling
changes the file, so the signature must come last). The appcast is published
as a release asset; the app reads it through
`releases/latest/download/appcast.xml`.

Inert until packaging/sparkle/config.json carries a public key. Once it does,
a missing SPARKLE_ED_PRIVATE_KEY secret fails the build: a release that
installed apps could never verify must not ship quietly.
"""

from __future__ import annotations

import html
import json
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


def check_signing_ready(public_key: str, private_key: str) -> bool:
    """True when releases are to be signed; exits if they should be but cannot."""
    if not public_key:
        return False
    if not private_key:
        raise SystemExit(
            "packaging/sparkle/config.json has a public key but the "
            "SPARKLE_ED_PRIVATE_KEY secret is missing"
        )
    return True


def parse_sign_update(output: str) -> tuple[str, int]:
    """(signature, length) from `sign_update`'s `sparkle:edSignature="…" length="…"`."""
    sig = re.search(r'sparkle:edSignature="([^"]+)"', output)
    length = re.search(r'length="(\d+)"', output)
    if not sig or not length:
        raise ValueError(f"Unexpected sign_update output: {output!r}")
    return sig.group(1), int(length.group(1))


def notes_for(changelog: str, version: str) -> list[str]:
    """The bullets under `## [vVERSION]`; empty when that release has no section."""
    items: list[str] = []
    inside = False
    for line in changelog.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line.startswith(f"## [v{version}]")
        elif inside and line.strip().startswith("- "):
            items.append(line.strip()[2:])
    return items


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
    body = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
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
    config = json.loads((ROOT / "packaging/sparkle/config.json").read_text())
    private_key = os.environ.get("SPARKLE_ED_PRIVATE_KEY", "")
    if not check_signing_ready(config["public_ed_key"], private_key):
        print("No Sparkle public key configured: skipping the appcast.")
        return 0
    sys.path.insert(0, str(ROOT / "scripts"))
    from bundle_version import bundle_version

    version = bundle_version(ROOT)
    # The key lives in a private temp file only while sign_update runs.
    fd, key_file = tempfile.mkstemp()
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(private_key)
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
    out.write_text(
        build_appcast(
            version=version,
            repo=os.environ.get("GITHUB_REPOSITORY", "ollisulopuisto/tekstitys"),
            length=length,
            signature=signature,
            notes=notes_for(changelog, version),
            pub_date=format_datetime(datetime.now(timezone.utc)),
            min_system="15.0",
        ),
        encoding="utf-8",
    )
    print(f"Wrote {out} for {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
