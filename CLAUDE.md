# Working rules for Tekstitys

Standing rules from the owner. They apply to every change, by anyone.

## A fixed bug leaves a test behind that prevents the whole class

When you fix a bug, add a test that would have caught it and that also catches
similar bugs later, not only the exact case you hit. Prefer a guard on the
cause (a fixture, a check over every command or colour, a test that fails for
any job that leaks) over a test of the one symptom.

Examples already in the suite:

- `pyside/tests/test_thread_pool_isolation.py`: a background job left running by
  one test must be done before the next test starts (fixed a flaky proofreading
  test; the autouse fixture in `pyside/tests/conftest.py` is the fix).
- `pyside/tests/test_theme.py`: no old hand-picked grey may appear in the app
  code, and contrast is checked over every Mac accent colour in both schemes.
- `pyside/tests/test_shortcuts.py`: every command has a name, a one-sentence hint
  and a menu item, so a new command cannot skip them.

## Test first

Write the failing test and commit it on its own, then the fix in a separate
commit. The test commit is red for the right reason.

## Before pushing

Run `uvx ruff@0.16.7 format pyside scripts` and `uvx ruff@0.16.7 check pyside scripts`.
Tests: `QT_QPA_PLATFORM=offscreen uv run python -m pytest pyside/tests scripts`
(build the Rust core first with `cd rust && cargo build`). All of them pass on
Linux too, with `ffmpeg`, `libvoikko1` and `voikko-fi` installed; CI runs them on
every pull request and fails on a skipped test.
