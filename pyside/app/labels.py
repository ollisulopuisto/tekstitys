"""Names are stored in sentence case; a Mac's English menus and buttons show
them in Title Case (Selkeä, MAC.md). Everything else stays sentence case:
tooltips, the palette, messages."""

import sys

_SMALL = {
    "a", "an", "the", "and", "but", "or", "nor", "for", "as", "at", "by",
    "in", "of", "on", "to", "from", "into", "onto", "with", "via", "per", "vs",
}  # fmt: skip
_UNITS = {"s", "ms", "min", "h", "px", "fps", "x"}


def on_mac() -> bool:
    return sys.platform == "darwin"


def title_case(text: str) -> str:
    """Capitalise every word except the small ones (unless first, last or after
    a colon). A word with a capital inside it (macOS, iCloud) and a unit after a
    number (10 ms) are left as written."""
    words = text.split(" ")
    real = [i for i, w in enumerate(words) if any(c.isalnum() for c in w)]
    if not real:
        return text
    first, last = real[0], real[-1]
    out = []
    for i, word in enumerate(words):
        core = "".join(c for c in word if c.isalnum() or c in "'-").lower()
        pos = next((k for k, c in enumerate(word) if c.isalpha()), None)
        if (
            pos is None
            or any(c.isupper() for c in word[pos + 1 :])
            or (i and core in _UNITS and words[i - 1].isdigit())
            or (
                core in _SMALL
                and i not in (first, last)
                and not words[i - 1].endswith(":")
            )
        ):
            out.append(word)
        else:
            out.append(word[:pos] + word[pos].upper() + word[pos + 1 :])
    return " ".join(out)


def label(text: str) -> str:
    """The text as this platform shows a menu item or button."""
    return title_case(text) if on_mac() else text
