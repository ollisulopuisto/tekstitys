"""The appcast is what installed apps read: a malformed one strands every user."""

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import sparkle_appcast as sa  # noqa: E402

SPARKLE = "http://www.andymatuschak.org/xml-namespaces/sparkle"
NS = {"sparkle": SPARKLE}
ARGS = dict(
    version="26.12.18.1",
    repo="ollisulopuisto/tekstitys",
    length=123456,
    signature="c2lnbmF0dXJl",
    notes=["Added **update checks**", "Fixed <b>tabs</b>"],
    pub_date="Fri, 18 Dec 2026 10:00:00 +0000",
    min_system="15.0",
)


class AppcastTests(unittest.TestCase):
    def item(self, **over):
        xml = sa.build_appcast(**{**ARGS, **over})
        return ET.fromstring(xml).find("channel/item")

    def test_item_carries_what_sparkle_needs(self):
        item = self.item()
        enc = item.find("enclosure")
        self.assertEqual(
            enc.get("url"),
            "https://github.com/ollisulopuisto/tekstitys/releases/download/"
            "v26.12.18.1/Tekstitys-macos-arm64.dmg",
        )
        self.assertEqual(enc.get("length"), "123456")
        self.assertEqual(enc.get(f"{{{SPARKLE}}}edSignature"), "c2lnbmF0dXJl")
        self.assertEqual(enc.get("type"), "application/x-apple-diskimage")
        self.assertEqual(item.find("sparkle:version", NS).text, "26.12.18.1")
        self.assertEqual(item.find("sparkle:shortVersionString", NS).text, "26.12.18.1")
        self.assertEqual(item.find("sparkle:minimumSystemVersion", NS).text, "15.0")

    def test_release_notes_are_escaped(self):
        desc = self.item().find("description").text
        self.assertIn("&lt;b&gt;tabs&lt;/b&gt;", desc)
        self.assertNotIn("<b>tabs", desc)

    def test_every_field_that_can_break_xml_survives_odd_input(self):
        for text in ("a & b", "]]>", '"quotes"', "<script>"):
            with self.subTest(text=text):
                self.item(notes=[text])  # parses

    def test_signature_is_required(self):
        with self.assertRaises(ValueError):
            sa.build_appcast(**{**ARGS, "signature": ""})

    def test_signature_parsed_from_sign_update_output(self):
        out = 'sparkle:edSignature="abc+/=" length="99"\n'
        self.assertEqual(sa.parse_sign_update(out), ("abc+/=", 99))
        with self.assertRaises(ValueError):
            sa.parse_sign_update("nothing here")

    def test_changelog_section_for_a_version(self):
        text = (
            "## [Unreleased]\n- later\n\n## [v26.12.18.1] - 2026-12-18\n"
            "### Added\n- one\n- two\n\n## [v26.12.13.1] - 2026-12-13\n- old\n"
        )
        self.assertEqual(sa.notes_for(text, "26.12.18.1"), ["one", "two"])
        self.assertEqual(sa.notes_for(text, "26.12.19.1"), [])


class KeyPolicyTests(unittest.TestCase):
    def test_key_configured_but_secret_missing_fails_the_build(self):
        with self.assertRaises(SystemExit):
            sa.check_signing_ready(public_key="abc", private_key="")

    def test_no_key_configured_means_no_appcast_and_no_failure(self):
        self.assertFalse(sa.check_signing_ready(public_key="", private_key=""))

    def test_both_present_signs(self):
        self.assertTrue(sa.check_signing_ready(public_key="abc", private_key="def"))


class ReleaseWorkflowTests(unittest.TestCase):
    """The pieces that, if one is dropped, ship an app that cannot update."""

    def setUp(self):
        self.text = (ROOT / ".github/workflows/release.yml").read_text()

    def test_sparkle_is_downloaded_with_a_checksum_check(self):
        self.assertIn("shasum -a 256 -c", self.text)
        self.assertNotIn("Sparkle/releases/latest", self.text)

    def test_the_generic_signing_loop_skips_the_framework(self):
        self.assertIn("-path '*/Sparkle.framework' -prune", self.text)

    def test_framework_is_signed_inside_out_before_the_app(self):
        order = [
            self.text.index(f'"$SPARKLE/Versions/B/{part}"')
            if part
            else self.text.index('"$SPARKLE"\n')
            for part in ("Autoupdate", "Updater.app", "")
        ]
        app = self.text.index('--sign "$APPLE_SIGNING_IDENTITY" Tekstitys.app')
        self.assertEqual(order, sorted(order))
        self.assertLess(order[-1], app)

    def test_appcast_is_signed_after_stapling_and_published(self):
        self.assertLess(
            self.text.index("xcrun stapler staple"),
            self.text.index("scripts/sparkle_appcast.py"),
        )
        self.assertIn("pyside/dist/appcast.xml", self.text)


if __name__ == "__main__":
    unittest.main()
