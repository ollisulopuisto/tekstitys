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


class NotesRenderingTests(unittest.TestCase):
    """The update dialog showed only the first line of each wrapped bullet."""

    CHANGELOG = (
        "## [v26.12.18.1] - 2026-12-18\n"
        "### Added\n"
        "- The accent colour follows the system's\n"
        "  (System Settings on a Mac) and changes\n"
        "  while the app runs.\n"
        "- **Command palette (Cmd+K).** Type to jump\n"
        "  to a caption, e.g. `Save`.\n"
        "  - nested detail\n"
        "\n"
        "## [v26.12.13.1] - 2026-12-13\n- old\n"
    )

    def test_wrapped_bullets_keep_all_their_lines(self):
        notes = sa.notes_for(self.CHANGELOG, "26.12.18.1")
        self.assertEqual(
            notes[0],
            "The accent colour follows the system's (System Settings on a Mac) "
            "and changes while the app runs.",
        )

    def test_nested_bullets_become_their_own_items(self):
        notes = sa.notes_for(self.CHANGELOG, "26.12.18.1")
        self.assertEqual(notes[-1], "nested detail")
        self.assertEqual(len(notes), 3)

    def test_no_note_in_the_real_changelog_ends_mid_sentence(self):
        # Class guard: any wrapped bullet in any release must be whole. A bullet
        # that is a proper sentence ends in punctuation, not mid-clause.
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("## [v"):
                version = line[len("## [v") :].split("]")[0]
                for note in sa.notes_for(text, version):
                    with self.subTest(version=version, note=note[:40]):
                        self.assertNotRegex(note, r"(?:\band|\bor|,|\bthe|\bto|\ba)$")

    def test_a_heading_or_blank_line_ends_the_bullet_before_it(self):
        text = (
            "## [v26.12.19.1] - 2026-12-19\n"
            "### Added\n"
            "- first\n"
            "  wrapped\n"
            "\n"
            "  stray indented text\n"
            "### Changed\n"
            "  indented before any bullet\n"
            "- second\n"
        )
        self.assertEqual(sa.notes_for(text, "26.12.19.1"), ["first wrapped", "second"])

    def test_a_hash_without_a_space_is_text_not_a_heading(self):
        text = (
            "## [v26.12.19.1] - 2026-12-19\n"
            "- See issue\n"
            "  #42 for details.\n"
            "### Added\n"
            "- next\n"
        )
        self.assertEqual(
            sa.notes_for(text, "26.12.19.1"), ["See issue #42 for details.", "next"]
        )

    def test_code_is_recognised_before_bold(self):
        # `**` inside code is literal text, not a bold marker.
        out = sa.whatsnew.note_html("use `**kwargs` here")
        self.assertEqual(out, "use <code>**kwargs</code> here")

    def test_code_inside_bold_nests_properly(self):
        out = sa.whatsnew.note_html("**Run `tekstitys` now.**")
        self.assertEqual(out, "<b>Run <code>tekstitys</code> now.</b>")

    def test_every_combination_yields_well_formed_html(self):
        pieces = ["**", "`", "a", " ", "<", "&", "**b**", "`c`"]
        import itertools

        for combo in itertools.product(pieces, repeat=4):
            text = "".join(combo)
            with self.subTest(text=text):
                xml = sa.build_appcast(**{**ARGS, "notes": [text]})
                desc = ET.fromstring(xml).find("channel/item/description").text
                ET.fromstring(f"<r>{desc}</r>")  # tags balanced, nothing raw

    def test_bold_and_code_render_and_stay_escaped(self):
        xml = sa.build_appcast(**{**ARGS, "notes": ["**Bold <x>.** and `a < b`"]})
        desc = ET.fromstring(xml).find("channel/item/description").text
        self.assertIn("<b>Bold &lt;x&gt;.</b>", desc)
        self.assertIn("<code>a &lt; b</code>", desc)


class NotesPolicyTests(unittest.TestCase):
    """An update dialog with no notes is what installed apps would show if the
    changelog heading for a tag was forgotten (v26.12.13.1 shipped without one)."""

    def test_a_tag_build_without_notes_fails(self):
        with self.assertRaises(SystemExit):
            sa.require_notes([], "26.12.19.1", is_tag=True)

    def test_a_test_build_without_notes_is_fine(self):
        sa.require_notes([], "26.12.19.1", is_tag=False)

    def test_a_tag_build_with_notes_is_fine(self):
        sa.require_notes(["one"], "26.12.19.1", is_tag=True)


class KeyPolicyTests(unittest.TestCase):
    def test_no_secret_means_no_appcast(self):
        self.assertEqual(sa.private_key({}), "")

    def test_either_secret_name_works_the_owner_wide_name_first(self):
        self.assertEqual(sa.private_key({"SPARKLE_PRIVATE_KEY": "b"}), "b")
        self.assertEqual(
            sa.private_key({"SPARKLE_ED_PRIVATE_KEY": "a", "SPARKLE_PRIVATE_KEY": "b"}),
            "a",
        )

    def test_the_key_is_never_committed(self):
        import json

        config = json.loads((ROOT / "packaging/sparkle/config.json").read_text())
        self.assertNotIn("public_ed_key", config)


class ReleaseWorkflowTests(unittest.TestCase):
    """The pieces that, if one is dropped, ship an app that cannot update."""

    def setUp(self):
        self.text = (ROOT / ".github/workflows/release.yml").read_text()

    def test_sparkle_is_downloaded_with_a_checksum_check(self):
        self.assertIn("shasum -a 256 -c", self.text)
        self.assertNotIn("Sparkle/releases/latest", self.text)

    def test_the_generic_signing_loop_skips_the_framework(self):
        self.assertIn("-path '*/Sparkle.framework' -prune", self.text)

    def test_public_key_is_derived_from_the_secret_before_the_build(self):
        derive = self.text.index("sparkle_public_key.py")
        build = self.text.index("pyinstaller tekstitys.spec")
        self.assertLess(derive, build)
        self.assertIn("secrets.SPARKLE_PRIVATE_KEY", self.text)  # fallback name

    def test_signed_app_loads_sparkle(self):
        self.assertIn("--updates-smoke", self.text)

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
