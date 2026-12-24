"""Stop a release whose app or disk image has grown by accident.

    check_bundle_size.py Tekstitys.app Tekstitys-macos-arm64.dmg

A large library that is in the app twice, or an image over the limit, fails.
Raise the limit only for something the app needs."""

import sys
from collections import defaultdict
from pathlib import Path

MB = 1_000_000
LARGE = 5 * MB
DMG_LIMIT = 165 * MB


def problems(app: Path, dmg: Path) -> list[str]:
    copies = defaultdict(list)
    for path in app.rglob("*"):
        if path.is_file() and not path.is_symlink() and path.stat().st_size >= LARGE:
            copies[path.name].append(str(path.relative_to(app)))
    found = [
        f"{name} is in the app {len(paths)} times: {', '.join(sorted(paths))}"
        for name, paths in sorted(copies.items())
        if len(paths) > 1
    ]
    size = dmg.stat().st_size
    if size > DMG_LIMIT:
        found.append(
            f"{dmg.name} is {size // MB} MB; the limit is {DMG_LIMIT // MB} MB"
        )
    return found


def main() -> int:
    app, dmg = (Path(arg) for arg in sys.argv[1:])
    files = [p for p in app.rglob("*") if p.is_file() and not p.is_symlink()]
    total = sum(p.stat().st_size for p in files)
    print(f"{app.name}: {total // MB} MB; {dmg.name}: {dmg.stat().st_size // MB} MB")
    for path in sorted(files, key=lambda p: -p.stat().st_size)[:15]:
        print(f"  {path.stat().st_size / MB:6.1f} MB  {path.relative_to(app)}")
    found = problems(app, dmg)
    for line in found:
        print(f"::error::{line}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
