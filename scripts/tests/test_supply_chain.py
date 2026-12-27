"""What runs beside the signing secrets is fixed in advance.

The release job holds the Developer ID certificate and the key updates are
signed with. Whoever changes a tool that runs there could ship malware as an
update, so nothing there is "whatever this tag points to today"."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))


class SupplyChainTests(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit(self):
        self.assertTrue(WORKFLOWS)
        for path in WORKFLOWS:
            for used in re.findall(r"(?m)^\s*(?:- )?uses: *(.+)$", path.read_text()):
                with self.subTest(workflow=path.name, action=used):
                    if not used.startswith("./"):
                        # The commit, and the version it is for people to read.
                        self.assertRegex(used, r"^[\w./-]+@[0-9a-f]{40} # \S+$")

    def test_no_tool_is_fetched_at_whatever_version_is_newest(self):
        for path in WORKFLOWS:
            for line in path.read_text().splitlines():
                with self.subTest(workflow=path.name, line=line.strip()):
                    for tool in re.findall(
                        r"(?:--with|uvx(?: --from)?|pip install) +'?([\w-][^ ']*)", line
                    ):
                        self.assertIn("==", tool)

    def test_only_the_jobs_that_publish_may_write_to_the_repository(self):
        """They run nothing that is downloaded, and hold no secret."""
        text = (ROOT / ".github/workflows/release.yml").read_text()
        head, *publishers = re.split(r"\n  (?:test-version|release):\n", text)
        self.assertIn("\npermissions:\n  contents: read\n", head)
        self.assertNotIn("contents: write", head)
        self.assertEqual(len(publishers), 2)
        for publish in publishers:
            self.assertIn("    permissions:\n      contents: write\n", publish)
            for word in ("uv ", "pip", "npm", "brew", "id-token"):
                self.assertNotIn(word, publish)
            self.assertLessEqual(
                set(re.findall(r"secrets\.(\w+)", publish)), {"GITHUB_TOKEN"}
            )

    def test_every_whisper_model_has_a_checksum_and_a_fixed_revision(self):
        source = (ROOT / "rust/src/whisper.rs").read_text()
        for name in re.findall(r'"(ggml-[\w.-]+\.bin)"', source):
            with self.subTest(model=name):
                self.assertRegex(source, rf'"{re.escape(name)}",\s+"[0-9a-f]{{64}}"')
        self.assertNotIn("resolve/main", source)


if __name__ == "__main__":
    unittest.main()
