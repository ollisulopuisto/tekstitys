#!/usr/bin/env python3
"""Start a run again while GitHub has no Mac for it.

A job that gets no machine ends as cancelled after about 15 minutes, with no step
run and a note that says so. Only a run where that is all that went wrong is
started again: anything else is for a person to look at.

It follows the run to its end by itself, because a run started with a workflow's
own token may not start this workflow again.

Usage: wait_for_a_mac.py RUN_ID   (in GitHub Actions, with GH_TOKEN)
"""

import json
import os
import subprocess
import sys
import time

TRIES = 12  # of the run, the first one included
PAUSE = 600  # seconds before the next try
POLL = 60
NO_MAC = "not acquired by Runner"


class GitHub:
    def __init__(self, repository, run_id):
        self.repository = f"repos/{repository}"
        self.path = f"{self.repository}/actions/runs/{run_id}"

    def _api(self, *args):
        for left in (4, 3, 2, 1, 0):
            done = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
            if done.returncode == 0:
                return json.loads(done.stdout or "null")
            if not left:
                raise SystemExit(f"GitHub did not answer: {done.stderr.strip()}")
            time.sleep(20)

    def run(self):
        return self._api(self.path)

    def jobs(self):
        return self._api(f"{self.path}/jobs?per_page=100")["jobs"]

    def notes(self, job):
        found = self._api(f"{self.repository}/check-runs/{job['id']}/annotations")
        return [note["message"] for note in found]

    def rerun(self):
        self._api("-X", "POST", f"{self.path}/rerun-failed-jobs")


def only_lacked_a_mac(github):
    ended = [j for j in github.jobs() if j["conclusion"] not in ("success", "skipped")]
    return bool(ended) and all(
        not job["steps"] and any(NO_MAC in note for note in github.notes(job))
        for job in ended
    )


def follow(github, sleep=time.sleep):
    """True when the run ends well, False when it is left to a person."""
    started_again = 0
    while True:
        run = github.run()
        attempt = run["run_attempt"]
        # Just after a new start GitHub can still show the try before it.
        if run["status"] != "completed" or attempt <= started_again:
            sleep(POLL)
            continue
        if run["conclusion"] == "success":
            print(f"Try {attempt} went through")
            return True
        if not only_lacked_a_mac(github):
            print(f"Try {attempt} ended for another reason than lack of a Mac")
            return False
        if attempt >= TRIES:
            print(f"::error::No Mac in {TRIES} tries. Start the run again later.")
            return False
        print(f"Try {attempt} got no Mac, the next one is in {PAUSE // 60} min")
        sleep(PAUSE)
        now = github.run()
        if now["run_attempt"] == attempt and now["status"] == "completed":
            github.rerun()
            started_again = attempt


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    follow(GitHub(os.environ["GITHUB_REPOSITORY"], sys.argv[1]))
