"""Packaging regressions, runnable without Qt, PyInstaller or native binaries."""

import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
bundle_version = runpy.run_path(str(ROOT / "scripts" / "bundle_version.py"))[
    "bundle_version"
]


class BundleVersionTests(unittest.TestCase):
    def test_release_tag_overrides_older_changelog(self):
        self.assertEqual(
            bundle_version(
                ROOT,
                {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v26.10.30.2"},
            ),
            "26.10.30.2",
        )

    def test_local_build_uses_latest_release_not_unreleased(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "CHANGELOG.md").write_text(
                "## [Unreleased]\n\n## [v26.10.29.1] - 2026-10-29\n"
                "## [v26.10.28.1] - 2026-10-28\n"
            )
            self.assertEqual(bundle_version(root, {}), "26.10.29.1")
            self.assertEqual(
                bundle_version(root, {"GITHUB_REF_TYPE": "branch"}), "26.10.29.1"
            )

    def test_a_test_version_has_its_name_in_the_app_and_its_number_for_sparkle(self):
        with patch.dict("os.environ", {"GITHUB_SHA": "bc6fd10aaaa"}):
            plist = self.run_spec(voikko=True, version="26.12.26.1.57")["info_plist"]
        self.assertEqual(plist["CFBundleVersion"], "26.12.26.1.57")
        self.assertEqual(plist["CFBundleShortVersionString"], "26.12.26.1 test bc6fd10")

    def test_invalid_release_tags_fail_instead_of_falling_back(self):
        for tag in ("", "vbanana", "26.10.29.1", "v26.10.29.0", "v26.02.30.1"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                bundle_version(ROOT, {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": tag})

    def test_missing_changelog_version_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "CHANGELOG.md").write_text("## [Unreleased]\n")
            with self.assertRaises(ValueError):
                bundle_version(root, {})

    def run_spec(self, voikko: bool, version: str = "") -> dict:
        """Execute the real spec, as on a Mac, with inert packaging objects, and
        return what it gives BUNDLE. Nothing is built, no models are imported,
        and no native executable is run. The Finnish library is collected only
        on a Mac at release time, so whether it is there is given here."""

        class Analysis:
            def __init__(self, *args, **kwargs):
                for name in (
                    "pure",
                    "zipped_data",
                    "scripts",
                    "binaries",
                    "datas",
                    "zipfiles",
                ):
                    setattr(self, name, [])

        hooks = types.ModuleType("PyInstaller.utils.hooks")
        hooks.collect_all = lambda name: ([], [], [])
        bundle_calls = []

        def inert(*args, **kwargs):
            return None

        globals_ = {
            "SPECPATH": str(ROOT / "pyside"),
            "Analysis": Analysis,
            "PYZ": inert,
            "EXE": inert,
            "COLLECT": inert,
            "BUNDLE": lambda *args, **kwargs: bundle_calls.append(kwargs),
        }
        is_file = Path.is_file
        read_text = Path.read_text

        def changelog(path, *args, **kwargs):
            if version and path.name == "CHANGELOG.md":
                return f"## [v{version}] - 2026-12-28\n- new\n"
            return read_text(path, *args, **kwargs)

        def collected(path):
            if path.name == "libvoikko.1.dylib":
                return voikko
            return is_file(path)

        with (
            patch.dict(sys.modules, {"PyInstaller.utils.hooks": hooks}),
            patch.object(Path, "is_file", collected),
            patch.object(Path, "read_text", changelog),
            patch.object(sys, "platform", "darwin"),
            patch.dict(
                "os.environ",
                {"GITHUB_REF_TYPE": "branch"}
                if version
                else {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v26.10.30.2"},
            ),
        ):
            runpy.run_path(str(ROOT / "pyside" / "tekstitys.spec"), globals_)
        self.assertEqual(len(bundle_calls), 1)
        return bundle_calls[0]

    def test_a_mac_build_without_the_finnish_library_stops(self):
        with self.assertRaisesRegex(SystemExit, "ci_collect_macos"):
            self.run_spec(voikko=False)

    def test_actual_spec_passes_both_bundle_fields(self):
        bundle = self.run_spec(voikko=True)
        self.assertEqual(bundle["version"], "26.10.30.2")
        plist = bundle["info_plist"]
        self.assertEqual(plist["CFBundleShortVersionString"], "26.10.30.2")
        self.assertEqual(plist["CFBundleVersion"], "26.10.30.2")
        # macOS shows a framework's windows (Sparkle's update window) and its own
        # panels only in a language the app declares. The app's text is English.
        self.assertEqual(plist["CFBundleDevelopmentRegion"], "en")
        self.assertEqual(plist["CFBundleLocalizations"], ["en"])


if __name__ == "__main__":
    unittest.main()
