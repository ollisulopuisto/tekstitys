"""A skipped test looks green. Where everything needed is installed (CI sets
TEKSTITYS_RUN_EVERY_TEST), a skip is a failure, so a missing tool cannot quietly
take tests out of the run."""

import os

VARIABLE = "TEKSTITYS_RUN_EVERY_TEST"


def fail_if_skipped(report) -> None:
    if report.skipped and os.environ.get(VARIABLE):
        report.outcome = "failed"
        report.longrepr = f"skipped, but {VARIABLE} is set: {report.longrepr}"
