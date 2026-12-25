"""The packaged app holds what it uses, once, and the disk image is packed well."""

import importlib.util
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTENTS = ROOT / "scripts/bundle_contents.py"
CHECK = ROOT / "scripts/ci/check_bundle_size.py"
QT = "PySide6/Qt/"


class WhatIsLeftOut(unittest.TestCase):
    def left_out(self, name):
        return runpy.run_path(str(CONTENTS))["left_out"](name)

    def test_parts_nothing_uses_are_left_out(self):
        for name in (
            QT + "lib/QtPdf.framework/Versions/A/QtPdf",
            QT + "lib/QtQuick.framework/Versions/A/Resources/Info.plist",
            QT + "lib/QtQmlModels.framework/Versions/A/QtQmlModels",
            QT + "lib/QtVirtualKeyboardQml.framework/Versions/A/QtVirtualKeyboardQml",
            QT + "plugins/imageformats/libqpdf.dylib",
            QT + "plugins/platforminputcontexts/libqtvirtualkeyboardplugin.dylib",
            QT + "translations/qtbase_de.qm",
            "QtQuick",
            "libvoikko.dylib",
            "voikko/lib/libhfstospell.11.dylib",
            "voikko/lib/libicudata.79.dylib",
            # whisper-cli loads libwhisper.1 and the libraries with a .0.
            "rust/bin/lib/libinternal/libwhisper.dylib",
            "rust/bin/lib/libinternal/libwhisper.1.7.6.dylib",
            "rust/bin/lib/libinternal/libggml.dylib",
            "libggml-metal.dylib",
        ):
            with self.subTest(name=name):
                self.assertTrue(self.left_out(name))

    def test_parts_the_app_uses_stay(self):
        for name in (
            "voikko/lib/libvoikko.1.dylib",
            # The one in voikko/lib looks for these here, not beside itself.
            "libhfstospell.11.dylib",
            "libicuuc.79.dylib",
            "libicudata.79.dylib",
            "rust/bin/lib/libinternal/libwhisper.1.dylib",
            "rust/bin/lib/libinternal/libggml.0.dylib",
            "libggml-metal.0.dylib",
            QT + "lib/QtGui.framework/Versions/A/QtGui",
            QT + "lib/QtMultimedia.framework/Versions/A/QtMultimedia",
            QT + "plugins/multimedia/libffmpegmediaplugin.dylib",
            QT + "plugins/platforms/libqcocoa.dylib",
            QT + "plugins/imageformats/libqsvg.dylib",
            QT + "lib/libavcodec.61.dylib",
            "PySide6/QtSvg.abi3.so",
            "libavcodec.63.dylib",
        ):
            with self.subTest(name=name):
                self.assertFalse(self.left_out(name))

    def test_the_app_does_not_import_what_is_left_out(self):
        for path in (ROOT / "pyside/app").rglob("*.py"):
            for module in re.findall(r"PySide6\.(Qt\w+)", path.read_text("utf-8")):
                with self.subTest(path=path.name, module=module):
                    self.assertFalse(self.left_out(f"PySide6/{module}.abi3.so"))


class TheSpec(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "pyside/tekstitys.spec").read_text("utf-8")

    def test_nothing_is_packed_inside_an_executable(self):
        """A packed one cannot be packed better, or share a library."""
        exes = self.text.count("= EXE(")
        self.assertEqual(self.text.count("exclude_binaries=True"), exes)

    def test_every_part_goes_through_the_filter(self):
        for name in ("a", "cli_analysis", "worker_analysis"):
            for kind in ("binaries", "datas"):
                self.assertIn(f"needed({name}.{kind})", self.text)

    def test_the_tools_for_development_stay_out_of_the_speech_worker(self):
        for name in ("pytest", "_pytest", "pygments", "setuptools"):
            self.assertIn(f'"{name}"', self.text)


class TheDiskImage(unittest.TestCase):
    def test_it_is_packed_with_lzma(self):
        text = (ROOT / "packaging/dmg/restyle.py").read_text("utf-8")
        self.assertIn('"ULMO"', text)
        self.assertNotIn('"UDZO"', text)

    def test_the_release_checks_the_size_and_the_tools(self):
        text = (ROOT / ".github/workflows/release.yml").read_text("utf-8")
        self.assertIn("scripts/ci/check_bundle_size.py", text)
        for tool in ("ffmpeg", "ffprobe"):
            self.assertIn(f'"$BIN/{tool}" -version', text)
        self.assertIn("scripts/ci/worker_smoke.py", text)

    def test_the_release_follows_the_libraries_before_it_signs(self):
        text = (ROOT / ".github/workflows/release.yml").read_text("utf-8")
        check = text.index("scripts/ci/check_bundle_libraries.py")
        self.assertLess(check, text.index("- name: Import Developer ID certificate"))

    def test_the_sources_come_beside_the_image_and_not_in_it(self):
        """The GPL asks for the sources in the same place as the app: the release
        page, with a word on where they are."""
        text = (ROOT / ".github/workflows/release.yml").read_text("utf-8")
        name = "proofreading-corresponding-sources.tar.gz"
        self.assertNotIn(f"installer/{name}", text)
        upload = text.index("- name: Upload build artifact")
        publish = text.index("- name: Create GitHub Release")
        self.assertIn(f"pyside/dist/{name}", text[upload:publish])
        self.assertIn(f'test -s "artifacts/{name}"', text[upload:publish])
        self.assertIn(name, text[publish:])
        notice = ROOT / "scripts/voikko/ci_collect_macos.py"
        self.assertIn(name, notice.read_text("utf-8"))

    def check(self, make):
        spec = importlib.util.spec_from_file_location("check_bundle_size", CHECK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app, dmg = root / "A.app", root / "A.dmg"
            (app / "voikko").mkdir(parents=True)
            dmg.write_bytes(b"x")
            make(app, dmg, module)
            return module.problems(app, dmg)

    def test_a_small_app_passes(self):
        self.assertEqual(self.check(lambda app, dmg, module: None), [])

    def test_a_large_library_that_is_there_twice_is_found(self):
        def make(app, dmg, module):
            for path in (app / "big.dylib", app / "voikko/big.dylib"):
                with path.open("wb") as file:
                    file.truncate(module.LARGE)

        self.assertIn("big.dylib", " ".join(self.check(make)))

    def test_a_link_to_a_library_is_not_a_second_copy(self):
        def make(app, dmg, module):
            with (app / "big.dylib").open("wb") as file:
                file.truncate(module.LARGE)
            (app / "voikko/big.dylib").symlink_to(app / "big.dylib")

        self.assertEqual(self.check(make), [])

    def test_an_image_over_the_limit_is_found(self):
        def make(app, dmg, module):
            with dmg.open("wb") as file:
                file.truncate(module.DMG_LIMIT + 1)

        self.assertIn("MB", " ".join(self.check(make)))

    def test_the_check_runs_as_a_script(self):
        done = subprocess.run([sys.executable, str(CHECK)], capture_output=True)
        self.assertNotEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
