"""Every test in the repository runs on a pull request.

The app's Python and Rust tests once ran only on a Mac, at night, by hand or
before a release, and two Sparkle test files ran nowhere."""

import re
import subprocess
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
CI = (WORKFLOWS / "ci.yml").read_text()
STRICT = 'TEKSTITYS_RUN_EVERY_TEST: "1"'
# Needs a real Mac keychain: credential-transport.yml runs it on one.
ELSEWHERE = {
    "tests/manual/test_macos_keychain_transport.py": "credential-transport.yml"
}


def job(name: str) -> str:
    found = re.search(rf"(?ms)^  {name}:\n(.*?)(?=^  \S|\Z)", CI)
    assert found, f"ci.yml has no job {name}"
    return found.group(1)


class EveryTestRunsTests(unittest.TestCase):
    def setUp(self):
        listed = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        self.files = [f for f in listed if (ROOT / f).is_file()]

    def test_every_python_test_file_is_in_a_pull_request_job(self):
        config = tomllib.loads((ROOT / "pyproject.toml").read_text())
        paths = config["tool"]["pytest"]["ini_options"]["testpaths"]
        self.assertIn("python -m pytest", job("app-tests"))
        self.assertIn("uv run pytest", job("portal"))
        left = [
            f
            for f in self.files
            if re.fullmatch(r"(.*/)?test_[^/]*\.py", f)
            and not any(f.startswith(p + "/") for p in [*paths, "portal/tests"])
            and f not in CI
            and f not in ELSEWHERE
        ]
        self.assertEqual(left, [])

    def test_the_exceptions_run_where_they_are_said_to(self):
        for test, workflow in ELSEWHERE.items():
            self.assertIn(test, (WORKFLOWS / workflow).read_text())

    def test_every_javascript_test_file_is_in_the_review_job(self):
        run = job("review")
        for f in self.files:
            if f.endswith(".test.js"):
                self.assertIn(f"{Path(f).parent.as_posix()}/*.test.js", run)

    def test_the_rust_tests_run_too(self):
        self.assertIn("cargo test", job("app-tests"))

    def test_nothing_is_skipped_quietly(self):
        self.assertIn(STRICT, job("app-tests"))
        self.assertIn(STRICT, (WORKFLOWS / "macos-tests.yml").read_text())

    def test_the_app_job_starts_for_every_folder_its_tests_read(self):
        found = re.search(r"(?ms)^            app:\n(.*?)(?=^            \S)", CI)
        self.assertIsNotNone(found, "no app filter")
        for path in (
            "pyside/**",
            "rust/**",
            "scripts/**",
            "packaging/**",
            "review/**",
            "CHANGELOG.md",
            "pyproject.toml",
            "uv.lock",
            ".github/workflows/**",
        ):
            self.assertIn(f"- '{path}'\n", found.group(1))


if __name__ == "__main__":
    unittest.main()
