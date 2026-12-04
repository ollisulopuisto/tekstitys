"""CI workflow contract: a push to main must be allowed to finish.

A cancelled run never reaches the post-step that saves the Rust build cache,
so cancelling main runs on every merge keeps the macOS jobs cold. Pull request
runs may still cancel older runs of the same branch.
"""

import re
import unittest
from pathlib import Path

CI = Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"


class CiConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.text = CI.read_text()

    def test_concurrency_group_is_per_ref(self):
        self.assertRegex(self.text, r"(?m)^concurrency:\n  group: .*github\.ref.*\n")

    def test_push_runs_are_not_cancelled(self):
        m = re.search(r"(?m)^  cancel-in-progress: (.+)$", self.text)
        self.assertIsNotNone(m, "no top-level cancel-in-progress")
        self.assertEqual(m.group(1).strip(), "${{ github.event_name != 'push' }}")


if __name__ == "__main__":
    unittest.main()


ROOT = CI.parents[2]
WORKFLOWS = ROOT / ".github/workflows"


class MacTestsPlacementTests(unittest.TestCase):
    """Heavy macOS tests leave PRs and main: nightly, by hand, before a release."""

    def test_ci_has_no_macos_runner(self):
        self.assertNotIn("macos", CI.read_text())

    def test_macos_tests_workflow_triggers(self):
        path = WORKFLOWS / "macos-tests.yml"
        self.assertTrue(path.is_file(), "macos-tests.yml missing")
        text = path.read_text()
        for trigger in ("workflow_call:", "workflow_dispatch:", "schedule:"):
            self.assertIn(trigger, text)
        self.assertNotIn("pull_request", text)
        self.assertNotRegex(text, r"(?m)^  push:")

    def test_macos_tests_workflow_runs_both_suites(self):
        text = (WORKFLOWS / "macos-tests.yml").read_text()
        self.assertIn("cargo test --release", text)
        self.assertIn("python -m pytest", text)

    def test_release_is_gated_on_the_macos_tests(self):
        text = (WORKFLOWS / "release.yml").read_text()
        self.assertIn("uses: ./.github/workflows/macos-tests.yml", text)
        self.assertRegex(text, r"(?m)^    needs: \[build, tests\]$")


class OneMacJobTests(unittest.TestCase):
    """The macOS suites share one runner: one queue slot, one ffmpeg install."""

    def setUp(self):
        self.text = (WORKFLOWS / "macos-tests.yml").read_text()

    def test_a_single_macos_job(self):
        self.assertEqual(len(re.findall(r"(?m)^    runs-on: macos", self.text)), 1)

    def test_ffmpeg_is_fetched_once(self):
        self.assertEqual(self.text.count("scripts/download-binaries.sh"), 1)

    def test_pytest_keeps_its_hang_cutoff(self):
        # Modal dialogs once froze the Qt loop where pytest-timeout cannot
        # interrupt, so the pytest step has its own hard cut-off.
        m = re.search(
            r"(?ms)^      - name: pytest\n(?P<step>.*?)(?=^      - |\Z)", self.text
        )
        self.assertIsNotNone(m, "no pytest step")
        self.assertRegex(m.group("step"), r"timeout-minutes: \d+")

    def test_rust_tests_run_before_the_python_suite(self):
        self.assertLess(
            self.text.index("cargo test --release"),
            self.text.index("python -m pytest"),
        )
