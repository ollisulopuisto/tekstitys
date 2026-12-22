"""Pins from the "LLM UI smells" review: controls carry no decorative glyphs,
tooltips do not name file formats, and the accent colour lives in one place."""

import re
from pathlib import Path

from app.views.main_window import MainWindow

APP = Path(__file__).resolve().parents[1] / "app"
# The Tailwind indigo family the app used as its accent.
INDIGO = re.compile(
    r"#(?:312e81|3730a3|4338ca|4f46e5|6366f1|818cf8|a5b4fc)\b", re.IGNORECASE
)


def test_delete_empty_uses_a_line_icon_not_an_emoji(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    button = window.caption_panel.btn_delete_empty
    assert button.text().lower() == "delete empty"
    assert not button.icon().isNull()


def test_delete_preset_is_an_icon_button_without_a_glyph_label(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    button = window.caption_panel.btn_delete_preset
    assert button.text() == ""
    assert not button.icon().isNull()


def test_custom_presets_are_not_prefixed_with_a_star(qtbot, monkeypatch):
    window = MainWindow()
    qtbot.addWidget(window)
    panel = window.caption_panel
    monkeypatch.setattr(panel.preset_manager, "list_presets", lambda: ["Mine"])
    panel._rebuild_template_combo()
    labels = [
        panel.combo_template.itemText(i) for i in range(panel.combo_template.count())
    ]
    assert "Mine" in labels
    assert not any("★" in label for label in labels)


def test_save_tooltips_do_not_name_the_file_format(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    for button in (window.save_btn, window.caption_panel.btn_save):
        tip = button.toolTip().lower()
        assert tip.startswith("save")
        assert "sidecar" not in tip and ".capslap" not in tip


def test_the_indigo_accent_is_defined_only_in_the_theme_module():
    offenders = [
        f"{path.relative_to(APP)}:{n}"
        for path in APP.rglob("*.py")
        if path.name != "theme.py"
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if INDIGO.search(line)
    ]
    assert offenders == []


def test_the_theme_module_names_the_accent():
    from app import theme

    assert theme.token("accent").startswith("#")


def test_no_stylesheet_keeps_an_unfilled_accent_token(qtbot):
    from PySide6.QtWidgets import QWidget

    window = MainWindow()
    qtbot.addWidget(window)
    widgets = [window, window.menuBar(), *window.findChildren(QWidget)]
    assert [w for w in widgets if "$accent" in w.styleSheet()] == []
