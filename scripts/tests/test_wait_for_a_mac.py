"""A run that got no Mac is started again; one that failed is left alone."""

import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
NO_MAC = (
    "The job was not acquired by Runner of type hosted even after multiple attempts"
)


def load():
    path = ROOT / "scripts/ci/wait_for_a_mac.py"
    spec = importlib.util.spec_from_file_location("wait_for_a_mac", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def job(conclusion, steps=0, notes=(NO_MAC,), id=1):
    return {
        "id": id,
        "conclusion": conclusion,
        "steps": [{}] * steps,
        "notes": list(notes),
    }


class GitHub:
    """Each entry of `tries` is how one attempt ends: a list of jobs, or None
    for success."""

    def __init__(self, *tries, taken_over=False):
        self.tries, self.at, self.reruns = tries, 0, 0
        self.taken_over, self.waited = taken_over, 0

    def run(self):
        jobs = self.tries[self.at]
        return {
            "status": "completed",
            "conclusion": "failure" if jobs else "success",
            "run_attempt": self.at + 1,
        }

    def jobs(self):
        return self.tries[self.at] or []

    def notes(self, job):
        return job["notes"]

    def rerun(self):
        self.reruns += 1
        self.at += 1

    def sleep(self, seconds):
        self.waited += seconds
        if self.taken_over:
            self.taken_over = False
            self.at += 1  # someone else started it again meanwhile


class WaitForAMacTests(unittest.TestCase):
    def setUp(self):
        self.wait = load()

    def follow(self, github):
        return self.wait.follow(github, sleep=github.sleep)

    def test_it_is_started_again_until_a_mac_comes(self):
        none = [job("cancelled"), job("skipped", notes=())]
        github = GitHub(none, none, None)
        self.assertTrue(self.follow(github))
        self.assertEqual(github.reruns, 2)
        self.assertGreaterEqual(github.waited, 2 * self.wait.PAUSE)

    def test_a_run_that_failed_is_not_started_again(self):
        for name, jobs in {
            "a test failed": [job("failure", steps=9, notes=["exit code 1"])],
            "a person cancelled it": [job("cancelled", notes=["canceled by @someone"])],
            "one job had no Mac, another failed": [
                job("cancelled"),
                job("failure", steps=3, notes=[]),
            ],
            "it broke after it had started": [job("cancelled", steps=4)],
            "no job says why": [job("skipped", notes=())],
        }.items():
            with self.subTest(name):
                github = GitHub(jobs, None)
                self.assertFalse(self.follow(github))
                self.assertEqual(github.reruns, 0)

    def test_it_gives_up_in_the_end(self):
        github = GitHub(*[[job("cancelled")]] * (self.wait.TRIES + 5))
        self.assertFalse(self.follow(github))
        self.assertEqual(github.at + 1, self.wait.TRIES)

    def test_a_run_that_someone_else_started_again_is_left_to_go_on(self):
        github = GitHub([job("cancelled")], None, taken_over=True)
        self.assertTrue(self.follow(github))
        self.assertEqual(github.reruns, 0)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = (WORKFLOWS / "wait-for-a-mac.yml").read_text()

    def test_it_watches_every_workflow_that_asks_for_a_mac(self):
        for path in WORKFLOWS.glob("*.yml"):
            text = path.read_text()
            if re.search(r"(?m)^    runs-on: macos", text):
                name = re.search(r"(?m)^name: (.+)$", text)[1]
                with self.subTest(workflow=name):
                    self.assertRegex(self.text, rf"workflows: \[.*\b{name}\b.*\]")

    def test_it_may_start_runs_again_and_write_nothing_else(self):
        self.assertEqual(re.findall(r"(\w+): write", self.text), ["actions"])
        self.assertNotIn("secrets.", self.text)
        self.assertNotIn("runs-on: macos", self.text)


if __name__ == "__main__":
    unittest.main()
