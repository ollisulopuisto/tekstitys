from types import SimpleNamespace

import pytest
from no_skips import VARIABLE, fail_if_skipped


@pytest.mark.parametrize(
    "strict, skipped, outcome",
    [
        ("1", True, "failed"),
        ("1", False, "passed"),
        ("", True, "skipped"),
    ],
)
def test_a_skip_fails_only_where_every_test_must_run(
    monkeypatch, strict, skipped, outcome
):
    monkeypatch.setenv(VARIABLE, strict)
    report = SimpleNamespace(
        skipped=skipped, outcome="skipped" if skipped else "passed", longrepr="why"
    )
    fail_if_skipped(report)
    assert report.outcome == outcome
    if outcome == "failed":
        assert "why" in report.longrepr
