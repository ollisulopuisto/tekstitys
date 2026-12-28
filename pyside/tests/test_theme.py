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
    assert theme.token("accent_fill") == "#ff5257"


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_without_a_system_accent_the_scheme_keeps_selkeas_own_teal(scheme):
    assert theme.resolve_accent(None) is None
    assert theme.resolve_accent(QColor()) is None
    tokens = theme.build(scheme, None)
    own = theme.COLORS[scheme]
    for name in own:
        assert tokens[name] == own[name], name


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_teal_in_gives_teal_back(scheme):
    """The accent mapping keeps the tokens' lightness, so the accent the tokens
    were drawn with must come out as it went in."""
    own = theme.COLORS[scheme]
    tokens = theme.build(scheme, own["accent"])
    for name in ("accent", "accent_text", "accent_subtle", "focus_ring"):
        got, want = QColor(tokens[name]), QColor(own[name])
        for channel in ("red", "green", "blue"):
            assert abs(getattr(got, channel)() - getattr(want, channel)()) <= 2, name


@pytest.mark.parametrize("scheme", ["dark", "light"])
@pytest.mark.parametrize("name", MAC_ACCENTS)
def test_a_filled_button_is_the_system_accent_unchanged(scheme, name):
    accent = MAC_ACCENTS[name]
    tokens = theme.build(scheme, accent)
    assert tokens["accent_fill"] == accent
    best = max(("#000000", "#ffffff"), key=lambda c: theme.contrast(c, accent))
    assert tokens["text_on_accent_fill"] == best
    ink = tokens["text_on_accent_fill"]
    for state in ("accent_fill_hover", "accent_fill_pressed"):
        assert theme.contrast(ink, tokens[state]) >= theme.contrast(ink, accent)


@pytest.mark.parametrize("scheme", ["dark", "light"])
@pytest.mark.parametrize("name", MAC_ACCENTS)
def test_accent_edges_and_focus_rings_can_be_seen(scheme, name):
    tokens = theme.build(scheme, MAC_ACCENTS[name])
    for mark in ("accent", "focus_ring"):
        for surface in ("surface_app", "surface_panel"):
            assert theme.contrast(tokens[mark], tokens[surface]) >= 3, (mark, surface)


def test_styled_widgets_are_restyled_when_the_accent_changes(system_accent, qtbot):
    button = QPushButton()
    qtbot.addWidget(button)
    theme.style(button, "QPushButton { background: $accent_fill; }")
    system_accent("#62ba46")
    assert "#62ba46" in button.styleSheet()
    system_accent("#f74f9e")
    assert "#f74f9e" in button.styleSheet()
    assert "#62ba46" not in button.styleSheet()


@pytest.mark.parametrize("name", MAC_ACCENTS)
def test_text_on_an_accent_fill_passes_contrast(name, system_accent):
    system_accent(MAC_ACCENTS[name])
    assert (
        theme.contrast(theme.token("text_on_accent_fill"), theme.token("accent_fill"))
        >= 4.5
    )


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
        tokens = theme.build(scheme, None)
        for fore, back in pairs:
            assert theme.contrast(tokens[fore], tokens[back]) >= 4.5, (scheme, fore)
        # The subtle fill follows the Mac's accent, so every accent is looked at.
        for accent in (None, *MAC_ACCENTS.values()):
            tokens = theme.build(scheme, accent)
            for fore in ("text", "text_secondary", "danger_text"):
                ratio = theme.contrast(tokens[fore], tokens["accent_subtle"])
                assert ratio >= 4.5, (scheme, fore, accent)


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

    solid = re.findall(
        r"([^{}]*)\{[^}]*background-color:\s*\$accent(?:_fill)?\b", TILE_QSS
    )
    assert [s.strip() for s in solid] == ["QToolButton#primary"]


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


@pytest.fixture
def system_scheme(qapp):
    """Make the system light or dark, as Qt reports it through the palette's
    window colour (the offscreen platform has no colour scheme of its own)."""
    original = QPalette(qapp.palette())

    def set_scheme(name: str) -> None:
        palette = QPalette(qapp.palette())
        window = "#f2f2f2" if name == "light" else "#1e1e1e"
        palette.setColor(QPalette.ColorRole.Window, QColor(window))
        qapp.setPalette(palette)
        theme.refresh()

    yield set_scheme
    qapp.setPalette(original)
    theme.refresh()


@pytest.mark.parametrize("scheme", ["dark", "light"])
@pytest.mark.parametrize("name", MAC_ACCENTS)
def test_accent_colours_pass_contrast_in_both_schemes(scheme, name):
    tokens = theme.build(scheme, MAC_ACCENTS[name])
    assert theme.contrast(tokens["text_on_accent_fill"], tokens["accent_fill"]) >= 4.5
    assert theme.contrast(tokens["accent_text"], tokens["accent_subtle"]) >= 4.5
    assert theme.contrast(tokens["accent_text"], tokens["surface_panel"]) >= 4.5
    assert theme.contrast(tokens["text"], tokens["accent_subtle"]) >= 4.5


def test_the_scheme_follows_the_system(system_scheme):
    system_scheme("light")
    assert theme.scheme() == "light"
    assert theme.token("surface_panel") == theme.COLORS["light"]["surface_panel"]
    system_scheme("dark")
    assert theme.scheme() == "dark"
    assert theme.token("surface_panel") == theme.COLORS["dark"]["surface_panel"]


def test_styled_widgets_are_restyled_when_the_scheme_changes(system_scheme, qtbot):
    button = QPushButton()
    qtbot.addWidget(button)
    system_scheme("dark")
    theme.style(button, "QPushButton { background: $surface_panel; }")
    dark = button.styleSheet()
    system_scheme("light")
    assert button.styleSheet() != dark
    assert theme.COLORS["light"]["surface_panel"] in button.styleSheet()


def test_a_scheme_change_is_announced_once(system_scheme, qtbot):
    system_scheme("dark")
    with qtbot.waitSignal(theme.signals.changed, timeout=1000):
        system_scheme("light")


def test_the_main_window_follows_the_scheme(system_scheme, qtbot):
    system_scheme("light")
    window = MainWindow()
    qtbot.addWidget(window)
    light = theme.COLORS["light"]
    assert light["surface_app"] in window.styleSheet()
    system_scheme("dark")
    assert theme.COLORS["dark"]["surface_app"] in window.styleSheet()
    assert light["surface_app"] not in window.styleSheet()


def test_a_length_flag_follows_the_scheme(system_scheme, qtbot):
    """A colour set on a table cell is not in a stylesheet, so nothing restyles
    it for free."""
    from app.models.captions import CaptionSegment
    from app.views.caption_panel import COL_DURATION

    system_scheme("dark")
    window = MainWindow()
    qtbot.addWidget(window)
    window.set_caption_segments(
        [CaptionSegment(start_ms=0, end_ms=200, text="far too many words for this")]
    )
    cell = window.caption_panel.cue_table.item(0, COL_DURATION)
    for scheme in ("dark", "light"):
        system_scheme(scheme)
        shown = cell.foreground().color().name()
        assert shown == theme.COLORS[scheme]["danger_text"]


def test_nothing_deleted_is_left_listening_to_the_theme():
    """Qt drops a connection to a widget's own method when the widget goes. A
    lambda stays, runs on the dead widget and stops the rest from restyling."""
    offenders = [
        f"{path.relative_to(APP)}:{n}"
        for path, n, line in _app_lines()
        if re.search(r"signals\.changed\.connect\(\s*lambda", line)
    ]
    assert offenders == []


# The neutrals the app used before Selkeä's tokens, plus two stray greys.
OLD_NEUTRALS = re.compile(
    r"#(?:0f0f11|18181b|1c1c1f|1f1f23|27272a|3f3f46|52525b|71717a|a1a1aa|"
    r"e4e4e7|f4f4f5|888888)\b",
    re.IGNORECASE,
)


def test_chrome_colours_are_tokens_not_literals():
    offenders = [
        f"{path.relative_to(APP)}:{n}"
        for path in APP.rglob("*.py")
        if path.name not in {"selkea_tokens.py", "captions.py"}
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if OLD_NEUTRALS.search(line)
    ]
    assert not offenders, offenders


def _app_lines():
    for path in sorted(APP.rglob("*.py")):
        if path.name in {"theme.py", "selkea_tokens.py"}:
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            yield path, n, line


# Colours of the content, not of the app around it: the caption styles a person
# picks, the marks of the platforms' safe areas, and the black behind a picture.
CONTENT_COLOURS = {
    "captions.py": None,
    "video_canvas.py": {"#22d3ee", "#e879f9", "#fb923c"},
    "thumbnail_panel.py": {"#000000"},
}


def test_the_app_writes_no_colour_of_its_own():
    """Selkeä's "Tokens only" check. A literal does not follow light and dark,
    the accent, or a new version of the tokens."""
    offenders = []
    for path, n, line in _app_lines():
        allowed = CONTENT_COLOURS.get(path.name, set())
        if allowed is None:
            continue
        for found in re.findall(r"#[0-9a-fA-F]{6}\b", line):
            if found.lower() not in allowed:
                offenders.append(f"{path.relative_to(APP)}:{n} {found}")
    assert offenders == []


def test_no_stylesheet_adds_opacity_after_a_hex_colour():
    """Qt reads eight digits as #AARRGGBB, so `{colour}33` is another colour."""
    offenders = [
        f"{path.relative_to(APP)}:{n}"
        for path, n, line in _app_lines()
        if re.search(r"\{\w+\}[0-9a-fA-F]{2}\b|#[0-9a-fA-F]{8}\b", line)
    ]
    assert offenders == []


def test_no_stylesheet_uses_the_pill_radius():
    """Qt draws square corners when a radius is over half the element's size, so
    999px does the opposite of what it says. A round handle names its radius."""
    offenders = [
        f"{path.relative_to(APP)}:{n}"
        for path, n, line in _app_lines()
        if "radius_pill" in line
    ]
    assert offenders == []


def test_type_sizes_and_weights_come_from_the_compact_scale():
    """Selkeä's compact density: 11, 12, 14 and 18 px; weights 400, 500, 600."""
    offenders = []
    for path, n, line in _app_lines():
        for size in re.findall(r"font-size:\s*(\d+)px", line):
            if size not in {"11", "12", "14", "18"}:
                offenders.append(f"{path.relative_to(APP)}:{n} {size}px")
        for weight in re.findall(r"font-weight:\s*(\w+)", line):
            if weight not in {"400", "500", "600"}:
                offenders.append(f"{path.relative_to(APP)}:{n} {weight}")
    assert offenders == []


def test_painted_text_uses_the_system_font_at_a_size_on_the_scale():
    """A QFont made in painting code is in no style sheet, so the check above did
    not see the timeline's 8 px ruler. Such a font comes from theme.font()."""
    offenders = [
        f"{path.relative_to(APP)}:{n}"
        for path, n, line in _app_lines()
        if re.search(r"QFont\(\s*[\"']|setPointSize", line)
        and path.name != "captions.py"
    ]
    assert offenders == []
    for size in (11, 12, 14, 18):
        assert theme.font(size).pixelSize() == size
    with pytest.raises(ValueError):
        theme.font(10)


def test_buttons_have_the_button_radius():
    from app.views.tile_buttons import SMALL_QSS, TILE_QSS

    assert set(re.findall(r"border-radius:\s*\$(\w+)", TILE_QSS + SMALL_QSS)) == {
        "radius_sm"
    }


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_proofreading_marks_can_be_seen_and_told_apart(scheme):
    tokens = theme.build(scheme, None)
    marks = [tokens[f"proof_{c}"] for c in ("spelling", "grammar", "style")]
    assert len(set(marks)) == 3
    for mark in marks:
        assert theme.contrast(mark, tokens["surface_panel"]) >= 3


def test_a_painted_font_has_the_size_and_weight_asked_for(qapp):
    from PySide6.QtGui import QFont

    from app import theme

    font = theme.font(12, QFont.Weight.DemiBold)
    assert (font.pixelSize(), font.weight()) == (12, QFont.Weight.DemiBold)
