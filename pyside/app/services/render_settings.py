"""What goes with every render: the clips before and after it, and the logo.

Chosen once in Settings (Video) and kept between sessions. What is chosen for one
video, such as its format or no logo on it, is not here."""

from __future__ import annotations

from PySide6.QtCore import QSettings

# Ready-made clips joined before and after every render (a channel ident, "listen
# to the new episode"): which one, its QSettings key.
BUMPERS = {"intro": "render/intro_video", "outro": "render/outro_video"}
BUMPER_FILES = "Video (*.mp4 *.mov *.m4v *.mkv *.webm)"

# A logo ("bug") laid over the video in a corner, for sources without one.
BUG_PATH_KEY = "render/bug_path"
BUG_STYLE_KEYS = {
    "corner": ("render/bug_corner", "top-right"),
    "sizePct": ("render/bug_size", 12.0),
    "opacity": ("render/bug_opacity", 0.85),
}
BUG_CORNERS = [
    ("Top left", "top-left"),
    ("Top right", "top-right"),
    ("Bottom left", "bottom-left"),
    ("Bottom right", "bottom-right"),
]
BUG_SIZES = [("Small", 8.0), ("Medium", 12.0), ("Large", 16.0)]
BUG_OPACITIES = [("100", 1.0), ("85", 0.85), ("60", 0.6)]
BUG_FILES = "Images (*.png *.webp *.jpg *.jpeg)"


def bumper_path(which: str) -> str:
    """The intro or outro clip to join to renders; '' for none."""
    return str(QSettings().value(BUMPERS[which], "", type=str) or "")


def set_bumper(which: str, path: str) -> None:
    QSettings().setValue(BUMPERS[which], path)


def bug_path() -> str:
    """The logo's picture; '' for none."""
    return str(QSettings().value(BUG_PATH_KEY, "", type=str) or "")


def set_bug_path(path: str) -> None:
    QSettings().setValue(BUG_PATH_KEY, path)


def bug_style() -> dict:
    settings = QSettings()
    return {
        name: type(default)(settings.value(key, default))
        for name, (key, default) in BUG_STYLE_KEYS.items()
    }


def set_bug_style(name: str, value) -> None:
    QSettings().setValue(BUG_STYLE_KEYS[name][0], value)
