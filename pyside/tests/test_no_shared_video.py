"""The app writes its renders, sidecars and proofs beside the video, so a test
works on a copy of its own (the own_video fixture), never on the shared sample."""

from pathlib import Path

SHARED = "test_input" + ".mp4"


def test_no_test_opens_the_shared_sample():
    here = Path(__file__).parent
    users = {p.name for p in here.glob("*.py") if SHARED in p.read_text("utf-8")}
    assert users == {"conftest.py"}
