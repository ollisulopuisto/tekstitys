"""About Tekstitys: standard app-menu placement on macOS via AboutRole."""

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMessageBox

from app.views.main_window import MainWindow


def _find(window, command_id):
    for menu_action in window.menuBar().actions():
        menu = menu_action.menu()
        if menu is None:
            continue
        for action in menu.actions():
            if action.objectName() == command_id:
                return action
    raise AssertionError(f"menu command {command_id!r} not found")


def test_about_is_in_the_menus_with_the_about_role(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    action = _find(window, "about")
    # AboutRole is what moves it to the app menu on macOS.
    assert action.menuRole() == QAction.MenuRole.AboutRole


def test_about_dialog_names_the_app_and_version(qtbot, monkeypatch):
    shown = []
    monkeypatch.setattr(
        QMessageBox,
        "about",
        staticmethod(lambda _parent, title, text: shown.append((title, text))),
    )
    window = MainWindow()
    qtbot.addWidget(window)
    _find(window, "about").trigger()
    assert len(shown) == 1
    title, text = shown[0]
    assert title == "About Tekstitys"
    assert "Tekstitys" in text and "Version v" in text


def _fake_bundle(tmp_path, version, identifier="com.tekstitys.app"):
    """A minimal .app layout: Contents/MacOS next to Contents/Info.plist."""
    macos = tmp_path / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    import plistlib

    with (tmp_path / "Contents" / "Info.plist").open("wb") as handle:
        plistlib.dump(
            {"CFBundleIdentifier": identifier, "CFBundleShortVersionString": version},
            handle,
        )
    return str(macos)


def test_packaged_version_reads_the_bundle_metadata(tmp_path):
    from app.services import whatsnew

    macos = _fake_bundle(tmp_path, "26.11.20.1")
    assert whatsnew.packaged_version(macos) == "26.11.20.1"


def test_packaged_version_is_none_without_a_bundle(tmp_path):
    from app.services import whatsnew

    assert whatsnew.packaged_version(str(tmp_path)) is None


def test_about_prefers_the_packaged_version_over_the_changelog(
    qtbot, monkeypatch, tmp_path
):
    # Release CI can tag a version newer than the latest changelog heading;
    # About must show the version the user installed, not the changelog's.
    macos = _fake_bundle(tmp_path, "26.11.20.1")
    shown = []
    monkeypatch.setattr(
        QMessageBox,
        "about",
        staticmethod(lambda _parent, title, text: shown.append((title, text))),
    )
    window = MainWindow()
    qtbot.addWidget(window)
    # Patch after window creation so nothing else in startup sees the fake path.
    monkeypatch.setattr(QApplication, "applicationDirPath", staticmethod(lambda: macos))
    changelog_version = window._whats_new_entries()[0][0]
    _find(window, "about").trigger()
    assert len(shown) == 1
    text = shown[0][1]
    assert "v26.11.20.1" in text
    assert changelog_version not in text


def test_the_version_of_whatever_runs_the_app_is_not_the_apps(
    tmp_path, qtbot, monkeypatch
):
    """From source on a Mac, the program that runs is Python, in a bundle of its own:
    the app called itself version 3.15.3, and a test version's tests failed."""
    from app.services import whatsnew

    macos = _fake_bundle(tmp_path, "3.15.3", "org.python.python")
    window = MainWindow()
    qtbot.addWidget(window)
    monkeypatch.setattr(QApplication, "applicationDirPath", staticmethod(lambda: macos))
    assert whatsnew.packaged_version() is None
    for version in ("v26.12.26.1", "v26.12.26.1.57"):
        assert whatsnew.shown_name(version) == version
    said = []
    monkeypatch.setattr(
        QMessageBox, "about", staticmethod(lambda *args: said.append(args[2]))
    )
    monkeypatch.setattr(
        window, "_whats_new_entries", lambda: [("v26.12.26.1.57", ["new"])]
    )
    window._show_about()
    assert "Version v26.12.26.1.57<" in said[0]


def test_the_app_knows_its_own_bundle():
    """The name it looks for is the name it is packaged with, wherever that is written:
    a bundle with another name is one the app does not take for its own."""
    import re
    from pathlib import Path

    from app.services import whatsnew

    root = Path(__file__).resolve().parents[2]
    given = re.compile(
        r"""(?:["']CFBundleIdentifier["']\s*:|\bbundle_identifier\s*=)\s*["']([^"']+)"""
    )
    names = {
        path.relative_to(root).as_posix(): given.findall(path.read_text("utf-8"))
        for folder in (root / "scripts", root / "pyside")
        for path in [*folder.rglob("*.py"), *folder.rglob("*.spec")]
        if "tests" not in path.parts and ".venv" not in path.parts
    }
    names = {path: found for path, found in names.items() if found}
    # Both ways to make the app; a new one is checked without being listed here.
    assert {"pyside/tekstitys.spec", "scripts/create_app_bundle.py"} <= set(names)
    assert {name for found in names.values() for name in found} == {whatsnew.BUNDLE_ID}
