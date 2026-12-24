from app.fonts import get_categorized_fonts, init_app_fonts


def test_init_app_fonts(qapp):
    fonts = init_app_fonts()
    assert isinstance(fonts, list)
    assert len(fonts) > 0
    # Must contain key app fonts
    assert any("Montserrat" in f for f in fonts)
    assert any("Bangers" in f for f in fonts)


def test_get_categorized_fonts(qapp):
    categories = get_categorized_fonts()
    assert isinstance(categories, dict)
    # Check expected categories
    assert "Modern / Sans" in categories
    assert "Display / Impact" in categories
    assert "Fun / Comic" in categories
    assert "Serif / Elegant" in categories
    assert "Handwritten / Script" in categories

    # Check key fonts exist in proper categories
    assert any("Montserrat" in f for f in categories["Modern / Sans"])
    assert any("Bangers" in f for f in categories["Fun / Comic"])
    assert any("Permanent Marker" in f for f in categories["Handwritten / Script"])


def test_every_bundled_font_is_offered_in_the_category_it_belongs_to(qapp):
    from PySide6.QtGui import QFontDatabase

    from app.fonts import _fonts_dir

    bundled = set()
    for path in _fonts_dir().glob("*.ttf"):
        font = QFontDatabase.addApplicationFont(str(path))
        bundled |= set(QFontDatabase.applicationFontFamilies(font))
    assert bundled and set(init_app_fonts()) == bundled

    categories = get_categorized_fonts()
    assert {f for fonts in categories.values() for f in fonts} == bundled
    assert "Montserrat" not in categories["Fun / Comic"]
    assert "Playfair Display" not in categories["Display / Impact"]
