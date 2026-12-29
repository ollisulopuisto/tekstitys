"""A captions file with something wrong in it never costs anyone their captions.

One wrong value stopped the load halfway: the previous video's captions stayed
open and Save wrote them over the new video's. A damaged file counted as "no
captions", and Save replaced it."""

import copy
import json
import math

import pytest
from test_project_safety import _window

from app.models.captions import (
    CaptionsFile,
    CaptionSegment,
    ProjectState,
)
from app.models.review import apply_review
from app.views.caption_panel import COL_TEXT

GOOD = {
    "segments": [
        {
            "startMs": 0,
            "endMs": 1000,
            "text": "one two",
            "words": [
                {"startMs": 0, "endMs": 500, "text": "one"},
                {"startMs": 500, "endMs": 1000, "text": " two"},
            ],
        },
        {"startMs": 1000, "endMs": 2000, "text": "three", "breakAfter": True},
    ],
    "positionOverrides": [{"startMs": 0, "endMs": 1000, "yPct": 40.0}],
    "style": {"templateId": "oneliner", "fontSize": 65, "anchorPct": 75.0}
    | {"outlineWidth": 3, "textColor": "#ffffff", "karaoke": True},
    "trimStartMs": 100,
    "trimEndMs": 1900,
    "thumbnail": {"timeMs": 500, "title": "Hello"},
    "clips": [{"name": "A", "startMs": 100, "endMs": 1900}],
    "activeClip": 0,
}
ODD = (None, "x", "65 px", [], ["x"], {}, {"a": 1}, True, -1, 10**400)
ODD += (1e300, math.inf, -math.inf, math.nan)


def places(value, path=()):
    """Every place in a file, the lists and objects as well as what is in them."""
    if path:
        yield path
    items = value.items() if isinstance(value, dict) else enumerate(value)
    for key, inner in items:
        if isinstance(inner, (dict, list)):
            yield from places(inner, (*path, key))
        else:
            yield (*path, key)


def files_with_one_odd_value():
    for path in places(GOOD):
        for odd in ODD:
            data = copy.deepcopy(GOOD)
            inner = data
            for key in path[:-1]:
                inner = inner[key]
            inner[path[-1]] = odd
            yield path, odd, data


DAMAGED = {
    "cut short": json.dumps(GOOD)[:200],
    "empty": "",
    "not text": b"\xff\xfe\x00\x01",
    "not an object": "5",
    "too deep": "[" * 200_000,
    "no end time": json.dumps({"segments": [{"startMs": 0, "endMs": None}]}),
    "text for a caption": '{"segments": ["x"]}',
    "endless time": '{"segments": [{"startMs": 0, "endMs": 1e999}]}',
    "odd size": '{"segments": [], "style": {"fontSize": "65 px"}}',
}


def test_a_file_opens_with_sound_values_or_not_at_all():
    opened = 0
    for path, odd, data in files_with_one_odd_value():
        where = f"{path} = {str(odd)[:20]}"
        try:
            read = CaptionsFile.from_json_str(json.dumps(data))
        except ValueError:
            continue
        opened += 1
        out = read.to_dict()
        json.dumps(out, allow_nan=False)
        for place in places(out):
            value = out
            for key in place:
                value = value[key]
            if isinstance(value, (int, float)):
                assert abs(value) <= 10**9, (where, place, value)
        assert 0 < read.style.font_size <= 2000, where
        assert isinstance(read.thumbnail.get("title", ""), str), where
    assert opened  # a word for a title, say, is fine
    assert CaptionsFile.from_json_str(json.dumps(GOOD)).segments[0].words


@pytest.mark.parametrize("name", DAMAGED)
def test_an_unreadable_file_changes_nothing_in_the_project(tmp_path, name):
    raw = DAMAGED[name]
    path = tmp_path / "clip.mp4.capslap.json"
    path.write_bytes(raw if isinstance(raw, bytes) else raw.encode())
    project = ProjectState(segments=[CaptionSegment(0, 1000, "open")])
    before = copy.deepcopy(project)
    with pytest.raises(ValueError):
        project.load_sidecar(path)
    assert project == before


def test_no_file_is_not_an_unreadable_one(tmp_path):
    assert ProjectState().load_sidecar(tmp_path / "none.capslap.json") is False


def test_another_video_never_keeps_the_captions_of_the_one_before(tmp_path):
    project = ProjectState(
        segments=[CaptionSegment(0, 1000, "A")], thumbnail={"title": "A"}
    )
    project.load_video(str(tmp_path / "b.mp4"), {})
    assert not project.segments and not project.thumbnail


@pytest.mark.parametrize("name", DAMAGED)
def test_opening_and_saving_keeps_the_damaged_file(qtbot, tmp_path, name):
    raw = DAMAGED[name]
    raw = raw if isinstance(raw, bytes) else raw.encode()
    first, second = tmp_path / "a.mp4", tmp_path / "b.mp4"
    for video in (first, second):
        video.write_bytes(b"")
    of_first = tmp_path / "a.mp4.capslap.json"
    of_first.write_text(json.dumps(GOOD))
    of_second = tmp_path / "b.mp4.capslap.json"
    of_second.write_bytes(raw)

    window = _window(qtbot)
    window.load_video(str(first))
    assert len(window.project.segments) == 2
    window.load_video(str(second))
    assert window.project.sidecar_path == str(of_second)
    assert window.caption_panel.segments == [] == window.project.segments
    assert "b.mp4.capslap.json" in window.toast.text()
    assert of_second.read_bytes() == raw, "opening is not a reason to touch it"

    # The window still works: an edit counts, and is saved.
    window.set_caption_segments([CaptionSegment(0, 1000, "new")])
    window.caption_panel.cue_table.item(0, COL_TEXT).setText("newer")
    assert window.project.is_dirty
    for _ in range(2):
        assert window._on_save_requested()
    assert "newer" in of_second.read_text()
    kept = [
        p for p in tmp_path.iterdir() if p.read_bytes() == raw and p.suffix != ".mp4"
    ]
    assert len(kept) == 1, "the damaged file is kept, once"
    assert not kept[0].name.endswith(".capslap.json")
    assert json.loads(of_first.read_text()) == GOOD
    window.project.is_dirty = False


def test_a_damaged_file_is_never_put_over_an_earlier_one(tmp_path):
    path = tmp_path / "clip.mp4.capslap.json"
    for number in range(3):
        path.write_text(f"damaged {number}")
        project = ProjectState(sidecar_path=str(path))
        with pytest.raises(ValueError):
            project.load_sidecar()
        assert project.save_sidecar()
    kept = {p.read_text() for p in tmp_path.iterdir() if p != path}
    assert kept == {"damaged 0", "damaged 1", "damaged 2"}


def test_save_fails_when_the_damaged_file_cannot_be_kept(tmp_path, monkeypatch):
    path = tmp_path / "clip.mp4.capslap.json"
    path.write_text("damaged")
    project = ProjectState(sidecar_path=str(path), is_dirty=True)
    with pytest.raises(ValueError):
        project.load_sidecar()

    def refuse(*_):
        raise OSError("read-only")

    monkeypatch.setattr("os.link", refuse)
    monkeypatch.setattr("os.rename", refuse)
    monkeypatch.setattr("os.replace", refuse)
    assert project.save_sidecar() is False
    assert path.read_text() == "damaged" and project.is_dirty


def reviews_with_one_odd_value():
    review = {
        "status": "changed",
        "reviewer": "Client",
        "comments": [{"index": 0, "text": "Hm"}, {"index": 1, "text": "Ok"}],
    }
    changed = copy.deepcopy(GOOD) | {"review": review}
    changed["segments"][0] |= {"startMs": 200, "text": "one more two"}
    changed["segments"][1]["endMs"] = 2500
    for path in places(changed):
        for odd in ODD:
            data = copy.deepcopy(changed)
            inner = data
            for key in path[:-1]:
                inner = inner[key]
            inner[path[-1]] = odd
            yield path, odd, data


def test_a_review_is_taken_in_whole_or_not_at_all():
    segments = CaptionsFile.from_dict(GOOD).segments
    refused = 0
    for path, odd, data in reviews_with_one_odd_value():
        mine = copy.deepcopy(segments)
        same = list(mine)
        try:
            apply_review(mine, data)
        except ValueError:
            refused += 1
            assert mine == segments, (path, odd)
            assert all(a is b for a, b in zip(mine, same)), (path, odd)
    assert refused
