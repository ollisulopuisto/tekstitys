"""Every font the app ships may be shipped, and its licence comes along."""

import struct
from pathlib import Path

import pytest

from app.models.captions import STYLE_PRESETS, CaptionStyle

ROOT = Path(__file__).resolve().parents[2]
LICENCES = ROOT / "rust/src/font-licenses"
FONTS = sorted((ROOT / "rust/src/fonts").glob("*.[to]tf"))
# What a font says of its licence (name 14), and the text that goes with it.
OPEN = {
    "scripts.sil.org/OFL": "OFL-1.1.txt",
    "openfontlicense.org": "OFL-1.1.txt",
    "www.apache.org/licenses/LICENSE-2.0": "Apache-2.0.txt",
}


def _tables(data: bytes) -> dict[str, tuple[int, int]]:
    count = struct.unpack(">H", data[4:6])[0]
    rows = (struct.unpack(">4sIII", data[12 + 16 * i :][:16]) for i in range(count))
    return {tag.decode("latin-1"): (offset, size) for tag, _, offset, size in rows}


def names(path: Path) -> dict[int, str]:
    data = path.read_bytes()
    start, _ = _tables(data)["name"]
    _, count, strings = struct.unpack(">HHH", data[start : start + 6])
    found = {}
    for i in range(count):
        platform, _, _, name, size, offset = struct.unpack(
            ">6H", data[start + 6 + 12 * i :][:12]
        )
        raw = data[start + strings + offset :][:size]
        if platform == 3:
            found.setdefault(name, raw.decode("utf-16-be"))
    return found


def test_there_are_fonts_to_check():
    assert len(FONTS) > 20


@pytest.mark.parametrize("path", FONTS, ids=lambda path: path.stem)
def test_a_font_is_open_and_its_notice_and_licence_are_shipped(path):
    said = names(path)
    url = said.get(14, "").split("://")[-1].rstrip("/")
    assert url in OPEN, f"{path.name} has no open licence: {said.get(0)}"
    assert (LICENCES / OPEN[url]).is_file()
    notices = (LICENCES / "FONTS.txt").read_text(encoding="utf-8")
    (row,) = [part for part in notices.split("\n\n") if part.startswith(path.name)]
    assert " ".join(said[0].split()) in row and OPEN[url] in row


@pytest.mark.parametrize("path", FONTS, ids=lambda path: path.stem)
def test_a_font_can_write_finnish(path, qapp):
    from PySide6.QtGui import QRawFont

    font = QRawFont(str(path), 20)
    assert [c for c in "ÅÄÖåäö" if not font.supportsCharacter(ord(c))] == []


def test_the_headline_font_of_vikasietotila_is_there():
    assert "Schibsted Grotesk" in {names(path).get(16) for path in FONTS}


def test_the_licences_are_in_the_packaged_app():
    spec = (ROOT / "pyside/tekstitys.spec").read_text(encoding="utf-8")
    assert '(str(rust_dir / "src" / "font-licenses"), "licenses/fonts")' in spec


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Komika Axis", "Bangers"),
        ("THE BOLD FONT", "Montserrat Black"),
        ("THE BOLD FONT (FREE VERSION)", "Montserrat Black"),
        ("Lato Black", "Lato Black"),
    ],
)
def test_a_saved_style_with_a_font_that_is_gone_gets_the_one_in_its_place(old, new):
    """Otherwise the captions would be measured and drawn in some other font."""
    style = {**CaptionStyle().to_dict(), "fontName": old}
    assert CaptionStyle.from_dict(style).font_name == new


def test_every_style_uses_a_font_that_is_shipped():
    shipped = {names(path).get(key) for path in FONTS for key in (1, 4, 16)}
    assert {style.font_name for style in STYLE_PRESETS.values()} <= shipped


def test_a_replaced_font_keeps_the_height_of_the_letters():
    """Bangers is drawn a fifth lower than Komika Axis at the same size."""
    old = {**CaptionStyle().to_dict(), "fontName": "Komika Axis", "fontSize": 65}
    style = CaptionStyle.from_dict(old)
    assert style.font_size == STYLE_PRESETS["karaoke"].font_size == 83
    assert CaptionStyle.from_dict(style.to_dict()).font_size == 83


def test_the_size_slider_reaches_the_largest_replaced_size(qtbot):
    """96 was the largest size; the slider would cut what it cannot show."""
    from app.views.caption_panel import CaptionPanelWidget

    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    old = {**CaptionStyle().to_dict(), "fontName": "Komika Axis", "fontSize": 96}
    assert panel.slider_font_size.maximum() >= CaptionStyle.from_dict(old).font_size
