"""Writing the app's own files so that nothing the user made is lost."""

import os
import tempfile
from pathlib import Path


def replace(target: Path, text: str, keep_old: bool = False) -> None:
    """Write the whole of `text`, or on an OSError leave the file as it was.

    `keep_old`: the file there now could not be read; it stays beside the new one.
    """
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if keep_old and target.exists():
            os.rename(target, _free_name(target))
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _free_name(damaged: Path) -> Path:
    """Where a damaged file goes: beside itself, over no other file."""
    number = 1
    while True:
        end = ".damaged" if number == 1 else f".damaged-{number}"
        name = damaged.with_name(damaged.name + end)
        if not name.exists():
            return name
        number += 1
