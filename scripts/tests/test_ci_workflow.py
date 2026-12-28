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


def steps(job):
    """The steps of a job that run something, by name, without the comments."""
    found = {}
    for step in re.split(r"(?m)^      - ", job)[1:]:
        name = re.match(r"name: (.+)", step)
        if name and re.search(r"(?m)^        run:", step):
            lines = [x for x in step.splitlines()[1:] if x.strip()]
            found[name[1]] = [x for x in lines if not x.strip().startswith("#")]
    return found


class ReleaseOnOneMacTests(unittest.TestCase):
    """GitHub often has no Mac to give, and each one a run asks for can be the
    one that never comes. A release asks for one, and tests and builds on it."""

    def setUp(self):
        self.text = (WORKFLOWS / "release.yml").read_text()
        self.build = self.text.split("\n  build:\n")[1].split("\n  test-version:\n")[0]

    def test_a_release_waits_for_one_mac(self):
        called = re.findall(r"uses: \./(\.github/workflows/\S+)", self.text)
        everything = self.text + "".join((ROOT / x).read_text() for x in called)
        self.assertEqual(len(re.findall(r"(?m)^    runs-on: macos", everything)), 1)

    def test_everything_the_mac_tests_run_is_run_before_a_release(self):
        """A step added to the nightly tests cannot be left out of the release."""
        release = steps(self.build)
        for name, step in steps((WORKFLOWS / "macos-tests.yml").read_text()).items():
            with self.subTest(step=name):
                self.assertEqual(release.get(name), step)

    def test_no_step_may_fail_quietly(self):
        self.assertNotIn("continue-on-error", self.text)

    def test_nothing_is_published_without_the_build_job(self):
        for job in ("test-version", "release"):
            body = self.text.split(f"\n  {job}:\n")[1]
            self.assertTrue(body.startswith("    needs: build\n"), job)

    def test_the_tests_run_between_the_build_and_the_certificate(self):
        """After the app is built, so that nothing they leave behind gets into it;
        before the certificate, so that they never run beside it."""
        built = self.build.index("- name: Build Tekstitys.app\n")
        signing = self.build.index("- name: Import Developer ID certificate\n")
        for command in ("cargo clippy", "cargo test --release", "python -m pytest"):
            with self.subTest(command=command):
                self.assertIn(command, self.build)
                self.assertTrue(built < self.build.index(command) < signing)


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
