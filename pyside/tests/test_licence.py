"""The app's licence, and the credit CapSlap's licence asks for: its copyright
notice goes with every copy, so with the repository and with the packaged app."""

from pathlib import Path

from app.views.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[2]
NOTICES = (
    "Copyright (c) 2025 Nikita Kryzhanouski and CapSlap contributors",
    "Copyright (c) 2025-2026 Olli Sulopuisto",
)
CAPSLAP = "https://github.com/riseandignite/capslap"


def test_the_licence_keeps_both_notices():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License\n")
    for notice in NOTICES:
        assert notice in text
    assert "shall be included in all\ncopies" in text


def test_the_licence_is_in_the_packaged_app():
    spec = (ROOT / "pyside/tekstitys.spec").read_text(encoding="utf-8")
    assert '(str(repo_root / "LICENSE"), "licenses")' in spec


def test_the_readme_and_about_credit_capslap(qtbot, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    assert CAPSLAP in (ROOT / "README.md").read_text(encoding="utf-8")
    shown = []
    monkeypatch.setattr(
        QMessageBox,
        "about",
        staticmethod(lambda _parent, _title, text: shown.append(text)),
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window._show_about()
    assert CAPSLAP in shown[0]
