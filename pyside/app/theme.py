"""The theme engine: Selkeä's tokens, the system accent, and live restyling.

Colours come from Selkeä (selkea_tokens.py, generated from its tokens.json).
The accent is the system's: Qt's QPalette.Accent, which follows the person's
choice in System Settings, with Selkeä's teal as the fallback. Everything
derived from it (hover, text, the subtle selection fill, the text on a solid
accent fill) is computed here and checked for contrast in the tests.

Stylesheets are templates with `$token` names. `style(widget, template)`
applies one and re-applies it when the theme changes.
"""

import weakref
from string import Template

import shiboken6
from PySide6.QtCore import QEvent, QObject, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette

from app.selkea_tokens import COLORS, RADIUS

FALLBACK_ACCENT = "#3dc9b3"  # Selkeä's teal, for a platform with no accent
SCHEME = "dark"
SUBTLE_OPACITY = 0.22  # the accent over the surface, for selected rows

__all__ = [
    "FALLBACK_ACCENT",
    "RADIUS",
    "build",
    "contrast",
    "install",
    "px",
    "qss",
    "refresh",
    "resolve_accent",
    "signals",
    "style",
    "token",
    "tokens",
]


def _rgb(color: str) -> tuple[int, int, int]:
    value = QColor(color)
    return value.red(), value.green(), value.blue()


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(round(max(0, min(255, c))) for c in rgb))


def mix(base: str, other: str, amount: float) -> str:
    """`base` with `amount` (0..1) of `other` laid over it."""
    a, b = _rgb(base), _rgb(other)
    return _hex(tuple(x + (y - x) * amount for x, y in zip(a, b)))


def _luminance(color: str) -> float:
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two colours."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def resolve_accent(color: QColor | None) -> str:
    """The system accent as #rrggbb, or Selkeä's teal when there is none."""
    if color is None or not color.isValid():
        return FALLBACK_ACCENT
    return color.name()


def _on_accent(fills: list[str], dark_text: str) -> str:
    """Text for a solid accent fill: the platform's light or dark ink,
    whichever reads on every state of the fill."""
    for candidate in ("#ffffff", dark_text, "#000000"):
        if all(contrast(candidate, fill) >= 4.5 for fill in fills):
            return candidate
    return max(("#ffffff", "#000000"), key=lambda c: min(contrast(c, f) for f in fills))


def _accent_text(accent: str, surfaces: list[str], toward: str) -> str:
    """The accent, moved toward the text colour until it reads on `surfaces`."""
    for step in range(0, 21):
        candidate = mix(accent, toward, step / 20)
        if all(contrast(candidate, s) >= 4.5 for s in surfaces):
            return candidate
    return toward


def build(scheme: str, accent: str) -> dict[str, str]:
    """Every token for `scheme`, with the accent family derived from `accent`."""
    tokens = dict(COLORS[scheme])
    dark = scheme == "dark"
    panel = tokens["surface_panel"]
    subtle = mix(panel, accent, SUBTLE_OPACITY)
    hover = mix(accent, "#ffffff" if dark else "#000000", 0.14)
    deep = mix(accent, "#000000", 0.2)
    ink = tokens["text"]
    text = _accent_text(accent, [subtle, panel], ink)
    dark_ink = COLORS["dark"]["text_on_accent"]
    tokens.update(
        accent=accent,
        accent_hover=hover,
        accent_deep=deep,
        accent_subtle=subtle,
        accent_text=text,
        focus_ring=text,
        text_on_accent=_on_accent([accent, hover, deep], dark_ink),
    )
    return tokens


class _Signals(QObject):
    changed = Signal()


signals = _Signals()
_tokens: dict[str, str] = build(SCHEME, FALLBACK_ACCENT)
_styled: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def px(name: str) -> str:
    """A corner radius from the scale, as CSS: px("md") is "6px"."""
    return f"{RADIUS[name]}px"


def tokens() -> dict[str, str]:
    return dict(_tokens)


def token(name: str) -> str:
    return _tokens[name]


def qss(template: str) -> str:
    """Fill the `$token` names of a stylesheet with the current theme."""
    values = dict(_tokens)
    values.update({f"radius_{k}": f"{v}px" for k, v in RADIUS.items()})
    values["radius_pill"] = "999px"
    return Template(template).safe_substitute(values)


def style(widget, template: str) -> None:
    """Style `widget` from a template, now and whenever the theme changes."""
    _styled[widget] = template
    widget.setStyleSheet(qss(template))


def _system_accent() -> QColor | None:
    app = QGuiApplication.instance()
    if app is None or not hasattr(QPalette.ColorRole, "Accent"):
        return None
    return app.palette().color(QPalette.ColorRole.Accent)


def refresh() -> bool:
    """Read the system's accent again; restyle everything if it changed."""
    global _tokens
    new = build(SCHEME, resolve_accent(_system_accent()))
    if new == _tokens:
        return False
    _tokens = new
    for widget, template in list(_styled.items()):
        if shiboken6.isValid(widget):  # a widget can die before its wrapper
            widget.setStyleSheet(qss(template))
    signals.changed.emit()
    return True


class _Watcher(QObject):
    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.ApplicationPaletteChange:
            refresh()
        return False


_watcher: _Watcher | None = None


def install(app) -> None:
    """Follow the system: call once, after the QApplication exists."""
    global _watcher
    refresh()
    if _watcher is None:
        _watcher = _Watcher(app)
        app.installEventFilter(_watcher)
