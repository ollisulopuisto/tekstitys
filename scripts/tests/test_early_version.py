"""Test versions (Selkeä, Mac, Test versions): one app and one feed. A mistake here
reaches everyone who never asked for a test version, or strands those who did."""

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "pyside")]

import early_version as early  # noqa: E402
import sparkle_appcast as sa  # noqa: E402
from bundle_version import bundle_version, display_version  # noqa: E402

from app.services import updates, whatsnew  # noqa: E402

NS = {"sparkle": sa.SPARKLE_NS}
CHANGELOG = """# Changelog

## [Unreleased]

### Added
- newest

## [v26.12.27.1] - 2026-12-27

### Fixed
- noted but not
  out yet

## [v26.12.26.1] - 2026-12-26
- out already
"""


def feed(version, **over):
    args = dict(
        version=version,
        repo="o/r",
        length=5,
        signature="c2ln",
        notes=["a & b"],
        pub_date="Sun, 27 Dec 2026 10:00:00 +0000",
        min_system="15.0",
    )
    return sa.build_appcast(**{**args, **over})


def items(xml):
    return ET.fromstring(xml).findall("channel/item")


def channel(item):
    return item.findtext("sparkle:channel", None, NS)


def order(version):
    return tuple(map(int, version.split(".")))


class StampTests(unittest.TestCase):
    def test_the_notes_are_everything_new_since_the_release_people_have(self):
        text = early.stamp(CHANGELOG, "v26.12.26.1", 57, "2026-12-28")
        entries = whatsnew.parse_changelog(text)
        self.assertEqual(
            entries,
            [
                ("v26.12.26.1.57", ["newest", "noted but not out yet"]),
                ("v26.12.26.1", ["out already"]),
            ],
        )

    def test_the_app_and_the_update_window_get_the_same_version_and_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            text = early.stamp(CHANGELOG, "v26.12.26.1", 57, "2026-12-28")
            (root / "CHANGELOG.md").write_text(text)
            env = {"GITHUB_REF_TYPE": "branch", "GITHUB_SHA": "bc6fd10aaaa"}
            version = bundle_version(root, env)
            self.assertEqual(version, "26.12.26.1.57")
            self.assertEqual(display_version(version, env), "26.12.26.1 test bc6fd10")
            self.assertEqual(
                sa.notes_for(text, version), ["newest", "noted but not out yet"]
            )

    def test_a_release_is_called_by_its_number(self):
        self.assertEqual(
            display_version("26.12.26.1", {"GITHUB_SHA": "bc6fd10aaaa"}), "26.12.26.1"
        )

    def test_every_later_release_replaces_it(self):
        test = order("26.12.26.1.57")
        self.assertLess(order("26.12.26.1"), test)
        for later in ("26.12.26.2", "26.12.27.1", "27.01.01.1"):
            self.assertLess(test, order(later))

    def test_nothing_new_is_no_test_version(self):
        text = "## [Unreleased]\n\n## [v26.12.26.1] - 2026-12-26\n- out\n"
        with self.assertRaises(SystemExit):
            early.stamp(text, "v26.12.26.1", 57, "2026-12-28")

    def test_a_release_the_changelog_does_not_know_stops_the_build(self):
        for base in ("v26.12.25.1", "", "main", "v26.12.26"):
            with self.subTest(base=base), self.assertRaises(SystemExit):
                early.stamp(CHANGELOG, base, 57, "2026-12-28")

    def test_a_tag_can_not_make_a_test_version(self):
        with self.assertRaises(ValueError):
            bundle_version(
                ROOT, {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v26.12.26.1.57"}
            )


class FeedTests(unittest.TestCase):
    release = feed("26.12.26.1")
    test = feed("26.12.26.1.57", name="26.12.26.1 test bc6fd10")

    def test_only_a_test_version_is_marked_and_with_the_name_the_app_asks_for(self):
        self.assertIsNone(channel(items(self.release)[0]))
        self.assertEqual(channel(items(self.test)[0]), updates.TEST_CHANNEL)

    def test_the_update_window_shows_its_name(self):
        item = items(self.test)[0]
        self.assertEqual(item.findtext("sparkle:version", None, NS), "26.12.26.1.57")
        self.assertEqual(
            item.findtext("sparkle:shortVersionString", None, NS),
            "26.12.26.1 test bc6fd10",
        )
        self.assertIn(
            "/releases/download/test-26.12.26.1.57/", item.find("enclosure").get("url")
        )

    def test_the_release_stays_in_the_feed_exactly_as_it_was(self):
        before = items(self.release)[0]
        both = items(early.offer(self.release, self.test))
        self.assertEqual(len(both), 2)
        kept = [item for item in both if channel(item) is None]
        self.assertEqual(len(kept), 1)
        for tag in ("title", "pubDate", "description"):
            self.assertEqual(kept[0].findtext(tag), before.findtext(tag))
        self.assertEqual(
            kept[0].find("enclosure").attrib, before.find("enclosure").attrib
        )

    def test_a_newer_test_version_takes_the_place_of_the_older(self):
        once = early.offer(self.release, self.test)
        twice = items(early.offer(once, feed("26.12.26.1.60")))
        self.assertEqual(
            sorted(i.findtext("sparkle:version", None, NS) for i in twice),
            ["26.12.26.1", "26.12.26.1.60"],
        )

    def test_an_older_or_wrongly_marked_one_is_never_offered(self):
        newer = early.offer(self.release, feed("26.12.26.1.60"))
        for current, new in (
            (feed("26.12.28.1"), self.test),  # a release came out during the build
            (newer, self.test),  # two builds finished in the wrong order
            (self.release, feed("26.12.27.1")),  # a release: unmarked, for everyone
            (self.test, self.test),  # a feed without a release
        ):
            with self.subTest(), self.assertRaises(SystemExit):
                early.offer(current, new)


class WorkflowTests(unittest.TestCase):
    FEED_UPLOAD = 'gh release upload "$LATEST" feed/appcast.xml'

    def setUp(self):
        text = (ROOT / ".github/workflows/release.yml").read_text()
        self.build, self.publish = text.split("\n  test-version:\n")
        self.publish = self.publish.split("\n  release:\n")[0]

    def test_it_is_published_only_when_asked_for_from_main_and_after_the_tests(self):
        self.assertIn("needs: [build, tests]", self.publish)
        self.assertIn("inputs.test_version", self.publish)
        self.assertIn("github.ref == 'refs/heads/main'", self.publish)
        self.assertIn("default: false", self.build)

    def test_it_can_not_become_the_latest_release(self):
        # `releases/latest` is the address everyone's app reads.
        self.assertIn("--prerelease", self.publish)
        self.assertIn("--latest=false", self.publish)

    def test_the_download_is_there_before_the_feed_names_it(self):
        self.assertLess(
            self.publish.index("gh release create"),
            self.publish.index(self.FEED_UPLOAD),
        )

    def test_a_version_that_can_not_be_offered_is_not_published(self):
        self.assertLess(
            self.publish.index("early_version.py feed"),
            self.publish.index("gh release create"),
        )

    def test_the_published_feed_is_read_back(self):
        upload = self.publish.index(self.FEED_UPLOAD)
        self.assertIn("latest/download/appcast.xml", self.publish[upload:])

    def test_the_version_is_set_before_the_app_is_built(self):
        self.assertLess(
            self.build.index("early_version.py stamp"),
            self.build.index("pyinstaller tekstitys.spec"),
        )


if __name__ == "__main__":
    unittest.main()
