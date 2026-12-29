"""Undo and redo say in words what they changed, and know which rows."""

from dataclasses import replace

import pytest

from app.models.captions import (
    CaptionsFile,
    CaptionSegment,
    CaptionStyle,
    Clip,
    PositionOverride,
    split_segment,
)
from app.models.changes import changed_rows, describe


def cues(*texts):
    return [
        CaptionSegment(i * 1000, i * 1000 + 900, text) for i, text in enumerate(texts)
    ]


def value(segments=None, **other):
    segments = cues("one two", "three", "four") if segments is None else segments
    return CaptionsFile(segments=segments, **other).to_dict()


def split():
    segments = cues("one two", "three", "four")
    segments[0].update_text("one two")
    before = value(segments)
    assert split_segment(segments, 0, 1)
    return before, value(segments)


def retimed(count):
    segments = cues("one two", "three", "four")
    for segment in segments[:count]:
        segment.end_ms += 50
    return value(segments)


BASE = value()
STYLE = CaptionStyle()


@pytest.mark.parametrize(
    "before, after, words, rows_after",
    [
        (BASE, value(cues("one two", "3", "four")), "text change", [1]),
        (BASE, value(cues("1", "3", "four")), "text change in 2 captions", [0, 1]),
        (BASE, retimed(1), "time change", [0]),
        (BASE, retimed(3), "time change in 3 captions", [0, 1, 2]),
        (value([]), BASE, "added 3 captions", [0, 1, 2]),
        (BASE, value(cues("one two", "three")), "removed 1 caption", []),
        (*split(), "split caption", [0, 1]),
        (
            BASE,
            value(style=replace(STYLE, font_size=STYLE.font_size + 1)),
            "caption style",
            [],
        ),
        (
            BASE,
            value(style=replace(STYLE, anchor_pct=12.0)),
            "caption position",
            [],
        ),
        (
            BASE,
            value(position_overrides=[PositionOverride(0, 900, 20.0)]),
            "caption position",
            [],
        ),
        (BASE, value(trim_start_ms=500), "trim", []),
        (value(trim_end_ms=900), BASE, "trim", []),
    ],
)
def test_a_change_has_words_and_rows(before, after, words, rows_after):
    assert describe(before, after) == words
    assert changed_rows(after, before) == rows_after


def test_a_rows_change_back_is_shown_on_the_rows_that_came_back():
    fewer = value(cues("one two", "three"))
    assert changed_rows(BASE, fewer) == [2]


def test_everything_a_project_can_hold_has_words():
    """A new part of the project cannot be undone without a word."""
    whole = value(
        position_overrides=[PositionOverride(0, 900, 20.0)],
        trim_start_ms=1,
        trim_end_ms=2,
        thumbnail={"x": 1},
        clips=[Clip("A", 1, 2), Clip("B", 3, 4)],
    )
    for key in whole:
        without = {k: v for k, v in whole.items() if k != key}
        words = describe(without, whole)
        assert words and words != "project change", key
    assert describe(BASE, {**BASE, "somethingNew": 1}) == "project change"


def test_a_caption_that_is_there_twice_is_counted_twice():
    twin = CaptionSegment(0, 900, "same")
    one, two = value([twin]), value([twin, replace(twin)])
    assert describe(one, two) == "added 1 caption"
    assert changed_rows(two, one) == [1]
