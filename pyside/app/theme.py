"""The app's accent colour, defined once.

Stylesheets use the `$accent...` tokens and pass through qss(); painted code
imports the constants. Changing the accent means editing this file only.
"""

from string import Template

ACCENT = "#6366f1"  # lit state: focus ring, progress, slider
ACCENT_STRONG = "#4f46e5"  # solid fills: primary button, selected row or tab
ACCENT_DEEP = "#4338ca"  # pressed
ACCENT_SOFT = "#818cf8"  # text and borders on dark
ACCENT_LIGHT = "#a5b4fc"  # hover border
ACCENT_TINT = "#312e81"  # checked background
ACCENT_TINT_HOVER = "#3730a3"

_TOKENS = {
    "accent": ACCENT,
    "accent_strong": ACCENT_STRONG,
    "accent_deep": ACCENT_DEEP,
    "accent_soft": ACCENT_SOFT,
    "accent_light": ACCENT_LIGHT,
    "accent_tint": ACCENT_TINT,
    "accent_tint_hover": ACCENT_TINT_HOVER,
}


def qss(text: str) -> str:
    """Fill the `$accent...` tokens of a stylesheet."""
    return Template(text).safe_substitute(_TOKENS)
