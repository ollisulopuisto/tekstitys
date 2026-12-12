"""The theme engine: Selkeä's tokens, the system accent, and what uses it."""

import re
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QPushButton

from app import theme
from app.views.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "pyside" / "app"

# The eight accent colours macOS offers (multicolour is the blue one).
MAC_ACCENTS = {
    "blue": "#007aff",
    "purple": "#a550a7",
    "pink": "#f74f9e",
    "red": "#ff5257",
    "orange": "#f7821b",
    "yellow": "#ffc600",
    "green": "#62ba46",
    "graphite": "#989898",
}


@pytest.fixture
def system_accent(qapp):
    """Set the application's accent colour, as the person would in System
    Settings, and put everything back afterwards."""
    original = QPalette(qapp.palette())

    def set_accent(color: str) -> None:
        palette = QPalette(qapp.palette())
        palette.setColor(QPalette.ColorRole.Accent, QColor(color))
        qapp.setPalette(palette)
        theme.refresh()

    yield set_accent
    qapp.setPalette(original)
    theme.refresh()


def test_the_accent_follows_the_system_palette(system_accent):
    system_accent("#ff5257")
    assert theme.token("accent") == "#ff5257"


def test_a_missing_system_accent_falls_back_to_teal():
    assert theme.resolve_accent(None) == "#3dc9b3"
    assert theme.resolve_accent(QColor()) == "#3dc9b3"


def test_styled_widgets_are_restyled_when_the_accent_changes(system_accent, qtbot):
    button = QPushButton()
    qtbot.addWidget(button)
    theme.style(button, "QPushButton { background: $accent; }")
    system_accent("#62ba46")
    assert "#62ba46" in button.styleSheet()
    system_accent("#f74f9e")
    assert "#f74f9e" in button.styleSheet()
    assert "#62ba46" not in button.styleSheet()


@pytest.mark.parametrize("name", MAC_ACCENTS)
def test_text_on_an_accent_fill_passes_contrast(name, system_accent):
    system_accent(MAC_ACCENTS[name])
    assert theme.contrast(theme.token("text_on_accent"), theme.token("accent")) >= 4.5


@pytest.mark.parametrize("name", MAC_ACCENTS)
def test_accent_text_passes_contrast_on_the_subtle_fill_and_the_panel(
    name, system_accent
):
    system_accent(MAC_ACCENTS[name])
    text = theme.token("accent_text")
    assert theme.contrast(text, theme.token("accent_subtle")) >= 4.5
    assert theme.contrast(text, theme.token("surface_panel")) >= 4.5


def test_every_text_pair_passes_contrast_in_both_schemes():
    pairs = [
        ("text", "surface_app"),
        ("text", "surface_panel"),
        ("text", "surface_raised"),
        ("text_secondary", "surface_panel"),
        ("text_tertiary", "surface_panel"),
        ("danger_text", "surface_panel"),
        ("warn_text", "surface_panel"),
    ]
    for scheme in ("dark", "light"):
        tokens = theme.build(scheme, theme.FALLBACK_ACCENT)
        for fore, back in pairs:
            assert theme.contrast(tokens[fore], tokens[back]) >= 4.5, (scheme, fore)


def test_selection_states_use_the_subtle_fill_not_a_solid_accent(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    css = window.styleSheet()
    subtle, accent = theme.token("accent_subtle"), theme.token("accent")
    assert re.search(
        rf"QTabBar::tab:selected\s*\{{[^}}]*background:\s*{subtle}", css
    ), "selected tab"
    assert f"selection-background-color: {subtle}" in css
    assert f"selection-background-color: {accent}" not in css
    assert f"background-color: {subtle}" in window.menuBar().styleSheet()


def test_a_solid_accent_fill_belongs_to_the_primary_button_alone(qtbot):
    from app.views.tile_buttons import TILE_QSS

    solid = re.findall(r"([^{}]*)\{[^}]*background-color:\s*\$accent\b", TILE_QSS)
    assert [s.strip() for s in solid] == [
        "QToolButton#primary",
        "QToolButton#primary:hover",
    ]


def test_corners_come_from_the_scale_not_from_literals():
    assert theme.RADIUS == {"xs": 2, "sm": 4, "md": 6, "lg": 10}
    offenders = [
        f"{path.name}:{n}"
        for path in APP.rglob("*.py")
        if path.name not in ("theme.py", "selkea_tokens.py")
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if re.search(r"border-radius:\s*\d+px", line)
    ]
    assert offenders == []


def test_the_generated_tokens_match_the_selkea_source():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import gen_selkea_tokens
    finally:
        sys.path.pop(0)
    generated = gen_selkea_tokens.generate(ROOT / "pyside" / "selkea" / "tokens.json")
    assert (APP / "selkea_tokens.py").read_text() == generated
