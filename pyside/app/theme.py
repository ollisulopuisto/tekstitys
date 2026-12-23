"""The theme engine: Selkeä's tokens, the system accent, and live restyling.

Colours come from Selkeä (selkea_tokens.py, generated from its tokens.json).
The accent is the system's: Qt's QPalette.Accent, which follows the person's
choice in System Settings, with Selkeä's teal as the fallback. A filled button
(`accent_fill`) is that colour unchanged, with black or white text. Every other
accent token keeps the lightness Selkeä tuned it to and takes only its hue and
strength from the system, so a yellow accent still reads on a light panel.

Stylesheets are templates with `$token` names. `style(widget, template)`
applies one and re-applies it when the theme changes.
"""

import math
import weakref
from string import Template

import shiboken6
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import QGraphicsDropShadowEffect

from app.selkea_tokens import COLORS, RADIUS

# The proofreading "style" mark. Spelling and grammar are danger and warn; blue
# is the app's own, one value per scheme.
PROOF_STYLE = {"light": "#1f5fbf", "dark": "#60a5fa"}

__all__ = [
    "COLORS",
    "scheme",
    "system_scheme",
    "RADIUS",
    "build",
    "contrast",
    "ink_on",
    "install",
    "px",
    "qss",
    "raise_up",
    "refresh",
    "resolve_accent",
    "rgba",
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


def rgba(color: str, opacity: float) -> str:
    """`color` at `opacity` (0..1), for a stylesheet. Never append the opacity to
    the hex: Qt reads eight digits as #AARRGGBB."""
    r, g, b = _rgb(color)
    return f"rgba({r}, {g}, {b}, {round(opacity * 255)})"


def ink_on(fill: str) -> str:
    """Black or white, whichever reads better on `fill`."""
    return max(("#000000", "#ffffff"), key=lambda c: contrast(c, fill))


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


def _oklch(color: str) -> tuple[float, float, float]:
    """#rrggbb as OKLCH: lightness 0..1, chroma, hue in radians."""

    def linear(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in _rgb(color))
    lc = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    mc = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    sc = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    light = 0.2104542553 * lc + 0.7936177850 * mc - 0.0040720468 * sc
    a = 1.9779984951 * lc - 2.4285922050 * mc + 0.4505937099 * sc
    b = 0.0259040371 * lc + 0.7827717662 * mc - 0.8086757660 * sc
    return light, math.hypot(a, b), math.atan2(b, a)


def _from_oklch(light: float, chroma: float, hue: float) -> str:
    """OKLCH as #rrggbb. A colour the screen cannot show loses chroma, never
    lightness, because the lightness is what holds the contrast."""

    def rgb(c: float) -> list[float]:
        a, b = c * math.cos(hue), c * math.sin(hue)
        lc = (light + 0.3963377774 * a + 0.2158037573 * b) ** 3
        mc = (light - 0.1055613458 * a - 0.0638541728 * b) ** 3
        sc = (light - 0.0894841775 * a - 1.2914855480 * b) ** 3
        return [
            4.0767416621 * lc - 3.3077115913 * mc + 0.2309699292 * sc,
            -1.2684380046 * lc + 2.6097574011 * mc - 0.3413193965 * sc,
            -0.0041960863 * lc - 0.7034186147 * mc + 1.7076147010 * sc,
        ]

    def shown(c: float) -> bool:
        return all(-0.0005 <= x <= 1.0005 for x in rgb(c))

    if not shown(chroma):
        low, high = 0.0, chroma
        for _ in range(20):
            middle = (low + high) / 2
            low, high = (middle, high) if shown(middle) else (low, middle)
        chroma = low

    def gamma(x: float) -> float:
        x = max(0.0, min(1.0, x))
        return 255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055)

    return _hex(tuple(gamma(x) for x in rgb(chroma)))


def resolve_accent(color: QColor | None) -> str | None:
    """The system accent as #rrggbb, or None on a platform that has none."""
    if color is None or not color.isValid():
        return None
    return color.name()


def _like(teal_token: str, teal: str, accent: str) -> str:
    """`teal_token` as it would be had it been drawn from `accent`: its own
    lightness, with hue and chroma moved from the teal's to the accent's."""
    light, chroma, hue = _oklch(teal_token)
    _, teal_chroma, teal_hue = _oklch(teal)
    _, accent_chroma, accent_hue = _oklch(accent)
    return _from_oklch(
        light, accent_chroma * chroma / teal_chroma, accent_hue + hue - teal_hue
    )


def _away(fill: str, ink: str, step: float) -> str:
    """`fill` moved `step` in lightness away from the text on it."""
    light, chroma, hue = _oklch(fill)
    direction = 1 if _luminance(ink) < 0.5 else -1
    return _from_oklch(max(0.0, min(1.0, light + direction * step)), chroma, hue)


def build(scheme: str, accent: str | None) -> dict[str, str]:
    """Every token for `scheme`, with the accent family derived from `accent`
    (None: Selkeä's own teal)."""
    own = COLORS[scheme]
    tokens = dict(own)
    if accent is not None:
        for name in ("accent", "accent_text", "accent_subtle", "focus_ring"):
            tokens[name] = _like(own[name], own["accent"], accent)
        ink = ink_on(accent)
        tokens.update(
            accent_fill=accent,
            text_on_accent_fill=ink,
            accent_fill_hover=_away(accent, ink, 0.05),
        )
    tokens.update(
        accent_fill_pressed=_away(
            tokens["accent_fill"], tokens["text_on_accent_fill"], 0.1
        ),
        proof_spelling=tokens["danger"],
        proof_grammar=tokens["warn"],
        proof_style=PROOF_STYLE[scheme],
    )
    return tokens


class _Signals(QObject):
    changed = Signal()


signals = _Signals()
_scheme = "dark"  # until the application exists and can say
_tokens: dict[str, str] = build(_scheme, None)
_styled: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
# Tokens that are computed, not looked up: name -> function returning a string.
dynamic: dict = {}


def scheme() -> str:
    """The scheme in use now: "dark" or "light"."""
    return _scheme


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
    values["radius_handle"] = "7px"  # half of a 14 px slider handle: a circle
    values.update({name: fn() for name, fn in dynamic.items()})
    return Template(template).safe_substitute(values)


def style(widget, template: str) -> None:
    """Style `widget` from a template, now and whenever the theme changes."""
    _styled[widget] = template
    widget.setStyleSheet(qss(template))


# Selkeä's compact type scale.
FONT_SIZES = (11, 12, 14, 18)


def font(size: int, weight=QFont.Weight.Normal) -> QFont:
    """The system font at a size on the scale, in pixels, for painting code.
    Points are not used: 8 pt is 8 px on a Mac and 11 px elsewhere."""
    if size not in FONT_SIZES:
        raise ValueError(f"{size} px is not on the type scale")
    out = QFont()
    out.setPixelSize(size)
    out.setWeight(weight)
    return out


def raise_up(widget) -> None:
    """Selkeä's shadow-raised, for what floats over the window. Call it as the
    widget is shown, so it has the shadow of the scheme it is shown in."""
    effect = widget.graphicsEffect()
    if not isinstance(effect, QGraphicsDropShadowEffect):
        effect = QGraphicsDropShadowEffect(widget)
        widget.setGraphicsEffect(effect)
    light = scheme() == "light"
    effect.setOffset(0, 6 if light else 8)
    effect.setBlurRadius(20 if light else 24)
    effect.setColor(QColor(16, 24, 28, 36) if light else QColor(0, 0, 0, 115))


def _system_accent() -> QColor | None:
    app = QGuiApplication.instance()
    if app is None or not hasattr(QPalette.ColorRole, "Accent"):
        return None
    return app.palette().color(QPalette.ColorRole.Accent)


def system_scheme() -> str:
    """ "light" or "dark" as the system has it; the window colour decides when
    the platform does not say."""
    app = QGuiApplication.instance()
    if app is None:
        return "dark"
    named = app.styleHints().colorScheme()
    if named == Qt.ColorScheme.Light:
        return "light"
    if named == Qt.ColorScheme.Dark:
        return "dark"
    window = app.palette().color(QPalette.ColorRole.Window)
    return "light" if window.lightness() > 127 else "dark"


def refresh() -> bool:
    """Read the system's scheme and accent again; restyle everything if either
    changed."""
    global _tokens, _scheme
    new_scheme = system_scheme()
    new = build(new_scheme, resolve_accent(_system_accent()))
    if new == _tokens and new_scheme == _scheme:
        return False
    _tokens, _scheme = new, new_scheme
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
        app.styleHints().colorSchemeChanged.connect(lambda *_: refresh())
