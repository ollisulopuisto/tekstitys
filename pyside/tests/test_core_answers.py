"""Whatever a request holds, the core answers it, and under the request's own id.

An answer that never comes, or comes under another id, leaves Render waiting for
ever. So this goes over every method the core has, and every field a caption file
can set, with values nobody would type but a damaged file can hold."""

import copy
import json
import re
import subprocess
from concurrent.futures import wait
from pathlib import Path

import pytest

from app.core_client import CoreClient

RUST = Path(__file__).resolve().parents[2] / "rust" / "src"
METHODS = re.findall(r'^        "(\w+)" =>', (RUST / "bin/core.rs").read_text(), re.M)
# Takes no parameters, and what it does is download gigabytes.
METHODS.remove("installOrukeet")

LAYOUT = {
    "segments": [{"startMs": 0, "endMs": 1000, "text": "yksi kaksi kolme"}],
    "karaoke": True,
    "multiline": True,
    "justifyLines": False,
    "fontName": "Montserrat Black",
    "fontSize": 65,
    "textColor": "#ffffff",
    "highlightWordColor": "#ffff00",
    "outlineColor": "#000000",
    "outlineWidth": 3,
    "backgroundBox": False,
    "glowEffect": True,
    "position": "bottom",
    "positionOverrides": [],
    "blockedBands": [],
    "width": 1080,
    "height": 1920,
}
HUGE = 2**64 - 1
COLOURS = ["", "#€€", "ääö", "é#1234", "red", "#12345678"]
NUMBERS = [0, -1, 1.5, 2**32 - 1, HUGE, 10**30, "x", None]


def cue(start, end, text="yksi kaksi", **more):
    return {"startMs": start, "endMs": end, "text": text, **more}


TIMES = [
    [cue(1000, 0)],
    [cue(HUGE, 0)],
    [cue(0, HUGE)],
    [cue(5, 5)],
    [cue(0, 9, words=[cue(9, 0, "yksi"), cue(HUGE, 3, "kaksi")])],
    [cue(0, 9, "")],
    [],
]
ODD = {
    "textColor": COLOURS,
    "highlightWordColor": COLOURS,
    "outlineColor": COLOURS,
    "fontName": ["", "a,b", "a\nb", "\0", "../x"],
    "fontSize": NUMBERS,
    "outlineWidth": NUMBERS,
    "width": NUMBERS,
    "height": NUMBERS,
    "position": ["", "x"],
    "positionOverrides": [[{"startMs": HUGE, "endMs": 0, "yPct": 1e30}]],
    "blockedBands": [[[100, 0]], [[-1e30, 1e30]]],
    "segments": TIMES,
}


@pytest.fixture
def core(qapp):
    client = CoreClient()
    yield client
    client.close()


def unanswered(asked: dict, seconds: float = 10) -> list:
    """Which of these calls got no answer; an error is an answer."""
    wait(asked.values(), timeout=seconds)
    return [what for what, future in asked.items() if not future.done()]


def test_every_method_answers_parameters_that_make_no_sense(core):
    assert {"burn", "renderAlpha", "previewLayout"} <= set(METHODS)
    odd = [None, "x", "\ud800", 5, 1e308, float("nan"), float("inf"), [], {}, [[]]]
    asked = {
        (method, repr(params)): core.call(method, params)
        for method in METHODS
        for params in odd
    }
    assert unanswered(asked) == []


def test_no_value_in_a_caption_file_is_left_without_an_answer(core):
    asked = {}
    for karaoke in (True, False):
        for justify in (True, False):
            for field, values in ODD.items():
                for value in values:
                    params = copy.deepcopy(LAYOUT) | {
                        "karaoke": karaoke,
                        "justifyLines": justify,
                        field: value,
                    }
                    what = (field, repr(value), karaoke, justify)
                    asked[what] = core.call("previewLayout", params)
    assert unanswered(asked) == []


def test_a_render_with_a_damaged_style_ends(core, own_video):
    burn = {k: v for k, v in LAYOUT.items() if k not in ("width", "height")}
    burn |= {"inputVideo": str(own_video), "exportFormats": ["16:9"]}
    asked = {
        "colour": core.call("burn", burn | {"textColor": "#€€"}),
        "times": core.call("burn", burn | {"segments": [cue(1000, 0)]}),
    }
    assert unanswered(asked, seconds=40) == []


@pytest.mark.parametrize(
    "line",
    [
        '{"id": "mine", "method": 5}',
        '{"id": "mine", "method": "ping", "params": NaN}',
        '{"id": "mine", "method": "ping", "params": 1e999}',
        '{"id": "mine", "method": "ping", "params": "\\ud800"}',
        '{"id": "mine", "method": "ping", "params": {"a": ',
        '{"id": "mine"}',
    ],
)
def test_a_request_that_cannot_be_read_is_answered_under_its_own_id(core, line):
    done = subprocess.run(
        [core.binary_path],
        input=line + "\n",
        capture_output=True,
        text=True,
        timeout=10,
    )
    answers = [json.loads(found) for found in done.stdout.splitlines()]
    assert [answer["id"] for answer in answers] == ["mine"]
    assert "error" in answers[0]


def test_nothing_is_written_to_a_fixed_place_others_can_write_to():
    """Someone else on the machine could have put a link there."""
    app = Path(__file__).resolve().parents[1] / "app"
    code = {p: p.read_text().split("mod tests {")[0] for p in RUST.rglob("*.rs")}
    code |= {p: p.read_text() for p in app.rglob("*.py")}
    assert len(code) > 40
    fixed = re.compile(r"""["'](?:/var|/private)?/tmp\b""")
    assert [p.name for p, text in code.items() if fixed.search(text)] == []
