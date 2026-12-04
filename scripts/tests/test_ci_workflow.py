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
        self.assertRegex(
            self.text, r"(?m)^concurrency:\n  group: .*github\.ref.*\n"
        )

    def test_push_runs_are_not_cancelled(self):
        m = re.search(r"(?m)^  cancel-in-progress: (.+)$", self.text)
        self.assertIsNotNone(m, "no top-level cancel-in-progress")
        self.assertEqual(
            m.group(1).strip(), "${{ github.event_name != 'push' }}"
        )


if __name__ == "__main__":
    unittest.main()
