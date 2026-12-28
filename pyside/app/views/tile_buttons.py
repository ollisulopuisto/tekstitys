"""Square tile buttons: an icon over a short label, coloured by state.

The colours follow what the button can do: a plain tile is quiet, a checked
one is lit, the primary action is solid, and a button that cannot act now
fades back into the panel.
"""

import hashlib
import weakref
import tempfile
from functools import lru_cache, partial
from pathlib import Path

import shiboken6
from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QSizePolicy, QToolButton

from app import labels

from app import theme


# 24×24 outline icons, stroked in the colour given to _svg().
_ICONS = {
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M5 3h11l3 3v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M7 3v5h8V3"/><path d="M7 21v-7h10v7"/>',
    "people": '<circle cx="9" cy="7" r="4"/><path d="M2 21v-2a4 4 0 0 1 4-4h6a4 4 0 0 1 4 4v2"/><path d="M16 3.1a4 4 0 0 1 0 7.8"/><path d="M22 21v-2a4 4 0 0 0-3-3.9"/>',
    "film": '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M7 3v18M17 3v18M2 8h5M2 16h5M17 8h5M17 16h5"/>',
    "layers": '<path d="M12 3 2 8l10 5 10-5-10-5z"/><path d="M2 13l10 5 10-5"/><path d="M2 18l10 5 10-5"/>',
    "tag": '<path d="M3 3h8l10 10-8 8L3 11z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="M21 15l-5-5L5 21"/>',
    "play": '<path d="M6 4l14 8-14 8z"/>',
    "pause": '<path d="M8 5v14M16 5v14"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="1.5"/>',
    "share": '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "mic": '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v5"/>',
    "wand": '<path d="M15 4l5 5L9 20H4v-5z"/><path d="M13 6l5 5"/>',
    "text": '<path d="M4 6V4h16v2M9 20h6M12 4v16"/>',
    "grid": '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>',
    "align": '<path d="M4 6h16M4 12h10M4 18h14"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/>',
    "chevron": '<path d="M6 9l6 6 6-6"/>',
    "chevron_up": '<path d="M6 15l6-6 6 6"/>',
    "check": '<path d="M5 12.5l5 5L19 7"/>',
    "dot": '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="1.3"/>',
    "dots": '<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>',
    "zoom_in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5M11 8v6M8 11h6"/>',
    "zoom_out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5M8 11h6"/>',
    "fit": '<path d="M3 9V3h6M21 9V3h-6M3 15v6h6M21 15v6h-6"/>',
}


def _svg(markup: str, color: str) -> bytes:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round">{markup}</svg>'
    ).encode()


def _render(markup: str, color: str, size: int = 24) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(_svg(markup, color)))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


@lru_cache(maxsize=None)
def _icon(name: str, normal: str, disabled: str, checked: str = "") -> QIcon:
    markup = _ICONS[name]
    out = QIcon()
    # A checked colour is for a pane button, whose icon is larger.
    size = 52 if checked else 24
    shown = _render(markup, normal, size)
    if checked:
        lit = _render(markup, checked, size)
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
            out.addPixmap(lit, mode, QIcon.State.On)
    out.addPixmap(shown, QIcon.Mode.Normal)
    out.addPixmap(shown, QIcon.Mode.Active)
    out.addPixmap(shown, QIcon.Mode.Selected)
    out.addPixmap(_render(markup, disabled), QIcon.Mode.Disabled)
    return out


def icon(name: str, checked: str = "") -> QIcon:
    """The named icon in the theme's text and disabled colours, and in the token
    `checked` while its button is."""
    lit = (theme.token(checked),) if checked else ()
    return _icon(name, theme.token("text"), theme.token("text_disabled"), *lit)


_icons: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def set_icon(button, name: str, checked: str = "") -> None:
    """Give `button` the named icon, redrawn whenever the theme changes."""
    _icons[button] = (name, checked)
    button.setIcon(icon(name, checked))


def _redraw_icons() -> None:
    for button, (name, checked) in list(_icons.items()):
        if shiboken6.isValid(button):
            button.setIcon(icon(name, checked))


theme.signals.changed.connect(_redraw_icons)


@lru_cache(maxsize=None)
def _icon_file(name: str, color: str) -> str:
    """An icon as a file, for style sheets, which can only point at files.

    The file is named after its markup, so one left by an earlier run is
    reused as is and a changed icon gets a file of its own.
    """
    svg = _svg(_ICONS[name], color)
    digest = hashlib.sha1(svg).hexdigest()[:12]
    path = Path(tempfile.gettempdir()) / f"pycapslap_{name}_{digest}.png"
    if not path.is_file():
        _render(_ICONS[name], color, 16).save(str(path))
    return path.as_posix()


def chevron_url() -> str:
    """The drop-down arrow in the theme's secondary text colour."""
    return _icon_file("chevron", theme.token("text_secondary"))


def chevron_up_url() -> str:
    return _icon_file("chevron_up", theme.token("text_secondary"))


def check_url() -> str:
    """The tick of a checked box."""
    return _icon_file("check", theme.token("text_on_accent_fill"))


def dot_url() -> str:
    """The dot of a chosen radio button."""
    return _icon_file("dot", theme.token("text_on_accent_fill"))


# The look of a check and a radio button (apply it with theme.style).
CHECK_STYLE = """
QCheckBox, QRadioButton { color: $text; font-size: 12px; }
QCheckBox:disabled { color: $text_disabled; }
QCheckBox::indicator, QRadioButton::indicator { width: 14px; height: 14px;
    background-color: $surface_raised; border: 1px solid $border_strong; }
QCheckBox::indicator { border-radius: $radius_xs; }
QRadioButton::indicator { border-radius: $radius_handle; }
QCheckBox::indicator:checked { background-color: $accent_fill; border-color: $accent_fill;
    image: url($check_url); }
QRadioButton::indicator:checked { background-color: $accent_fill; border-color: $accent_fill;
    image: url($dot_url); }
QCheckBox::indicator:disabled { background-color: $surface_panel; border-color: $border_subtle; }
QCheckBox::indicator:focus, QRadioButton::indicator:focus { border-color: $focus_ring; }
"""

# A command always on screen is soft: a fill and no outline, so that it is not
# taken for a caption block. The outline is there but unseen, to keep the size
# when hovering or focus draws it.
TILE_QSS = """
QToolButton#tile {
    background-color: $surface_active; border: 1px solid transparent; border-radius: $radius_sm;
    color: $text; font-size: 11px; font-weight: 500; padding: 3px 4px;
}
QToolButton#tile:hover { background-color: $surface_hover; border-color: $text_secondary; }
QToolButton#tile:pressed { background-color: $surface_panel; }
QToolButton#tile:checked { background-color: $surface_active; border-color: $border_strong; }
QToolButton#tile:disabled { background-color: $surface_panel; border-color: transparent; color: $text_disabled; }
QToolButton#tile:focus { border-color: $focus_ring; }
QToolButton[popupMode="2"] { padding-right: 14px; }
QToolButton::menu-indicator { subcontrol-origin: padding; subcontrol-position: right center; right: 4px; width: 8px; }
QToolButton#primary {
    background-color: $accent_fill; border: 1px solid $accent_fill_hover; border-radius: $radius_sm;
    color: $text_on_accent_fill; font-size: 12px; font-weight: 600; padding: 3px 4px;
}
QToolButton#primary:hover { background-color: $accent_fill_hover; border-color: $accent_fill_hover; }
QToolButton#primary:pressed { background-color: $accent_fill_pressed; border-color: $accent_fill; }
QToolButton#primary:disabled { background-color: $surface_panel; border-color: transparent; color: $text_disabled; }
"""

# Plain QPushButtons in the panels: the same quiet look as a tile, one size down.
SMALL_QSS = """
QPushButton { background-color: $surface_active; border: 1px solid transparent; border-radius: $radius_sm;
    color: $text; font-size: 11px; padding: 2px 8px; }
QPushButton:hover { background-color: $surface_hover; border-color: $text_secondary; }
QPushButton:pressed { background-color: $surface_panel; }
QPushButton:checked { background-color: $surface_active; border-color: $border_strong; }
QPushButton:disabled { background-color: $surface_panel; border-color: transparent; color: $text_disabled; }
QPushButton:focus { border-color: $focus_ring; }
"""

# A button on something that floats (a toast) keeps its outline.
SECONDARY_QSS = """
QPushButton { background-color: $surface_panel; border: 1px solid $border_strong; border-radius: $radius_sm;
    color: $text; font-size: 11px; padding: 2px 8px; }
QPushButton:hover { background-color: $surface_hover; }
QPushButton:pressed { background-color: $surface_active; }
QPushButton:focus { border-color: $focus_ring; }
"""

# Buttons that touch are one choice. What is on is neutral, not the accent: one
# of them is always on.
SEGMENT_QSS = """
QToolButton#segment {
    background-color: $surface_panel; border: 1px solid $border; color: $text_secondary;
    font-size: 11px; font-weight: 500; padding: 3px 12px;
}
QToolButton#segment:hover { background-color: $surface_hover; color: $text; }
QToolButton#segment:checked { background-color: $surface_active; border-color: $border_strong; color: $text; font-weight: 600; }
QToolButton#segment:focus { border-color: $focus_ring; }
"""

# One height for every control in a row: tiles, combo boxes, small buttons.
ROW_HEIGHT = 28


def tile(
    text: str,
    icon_name: str,
    tooltip: str = "",
    *,
    primary: bool = False,
    compact: bool = False,
    dense: bool = False,
) -> QToolButton:
    """An icon beside a short label, in a grid it stretches to fill.

    `compact` and `dense` are the short, one-row-high form; without either the
    tile is the tall form with the icon above the label.
    """
    button = QToolButton()
    button.setObjectName("primary" if primary else "tile")
    button.setText(labels.label(text))
    set_icon(button, icon_name)
    button.setToolTip(tooltip)
    # One style sheet per button: each one set is parsed and applied again.
    if compact or dense:
        # Less side padding: label widths decide how narrow a column can get,
        # and fonts differ between machines by a pixel or two.
        theme.style(button, TILE_QSS + "QToolButton#tile { padding: 2px 0px; }")
        button.setIconSize(QSize(16, 16))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        height = ROW_HEIGHT + 6 if primary else ROW_HEIGHT
        button.setMinimumSize(72 if compact else 96, height)
    else:
        theme.style(button, TILE_QSS + "QToolButton#tile { padding: 6px 4px 4px 4px; }")
        button.setIconSize(QSize(22, 22))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        button.setMinimumSize(96, 66)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return button


def segments(choices) -> list[QToolButton]:
    """Joined toggles for (text, tooltip) pairs: a choice of one. Put them in a
    row without spacing; only the ends of the row are rounded."""
    buttons = []
    last = len(choices) - 1
    for i, (text, tooltip) in enumerate(choices):
        button = QToolButton()
        button.setObjectName("segment")
        corners = ""
        if i == 0:
            corners += (
                "border-top-left-radius: $radius_sm; "
                "border-bottom-left-radius: $radius_sm; "
            )
        if i == last:
            corners += (
                "border-top-right-radius: $radius_sm; "
                "border-bottom-right-radius: $radius_sm; "
            )
        theme.style(button, SEGMENT_QSS + f"QToolButton#segment {{ {corners}}}")
        button.setText(labels.label(text))
        button.setCheckable(True)
        button.setToolTip(tooltip)
        button.setFixedHeight(ROW_HEIGHT)
        buttons.append(button)
    return buttons


# The top bar's tiles: same look as tile(), at the short height.
dense_tile = partial(tile, dense=True)


theme.dynamic["chevron_url"] = chevron_url
theme.dynamic["chevron_up_url"] = chevron_up_url
theme.dynamic["check_url"] = check_url
theme.dynamic["dot_url"] = dot_url
