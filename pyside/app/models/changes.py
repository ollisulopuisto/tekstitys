"""What differs between two steps of a project's history, in words and in rows.

The words come from the steps themselves, not from each command, so an edit that is
added later has them too."""

from __future__ import annotations

from collections import Counter
from typing import Any

# The parts of a saved project besides its captions, by what a person calls them.
_PARTS = {
    "style": "caption style",
    "positionOverrides": "caption position",
    "trimStartMs": "trim",
    "trimEndMs": "trim",
    "thumbnail": "thumbnail",
    "clips": "trim",
}


def _key(segment: dict[str, Any]) -> str:
    return repr(sorted(segment.items()))


def _new_in(shown: list[dict], other: list[dict]) -> list[int]:
    """The places in `shown` of the captions that `other` does not have."""
    left = Counter(map(_key, other))
    new = []
    for row, segment in enumerate(shown):
        key = _key(segment)
        if left[key]:
            left[key] -= 1
        else:
            new.append(row)
    return new


def changed_rows(shown: dict[str, Any], other: dict[str, Any]) -> list[int]:
    """The rows of `shown` that are not as they are in `other`."""
    return _new_in(shown.get("segments", []), other.get("segments", []))


def _captions(count: int) -> str:
    return f"{count} caption" if count == 1 else f"{count} captions"


def _differ(one: list[dict], two: list[dict], *keys: str) -> bool:
    return any(a.get(k) != b.get(k) for a, b in zip(one, two) for k in keys)


def _in_captions(before: list[dict], after: list[dict]) -> str:
    gone = [before[row] for row in _new_in(before, after)]
    new = [after[row] for row in _new_in(after, before)]
    if not gone and not new:
        return "caption order" if before != after else ""
    if not gone:
        return f"added {_captions(len(new))}"
    if not new:
        return f"removed {_captions(len(gone))}"
    if len(gone) == 1 and len(new) == 2:
        if " ".join(s["text"] for s in new).split() == gone[0]["text"].split():
            return "split caption"
    if len(gone) != len(new):
        return f"change in {_captions(len(new))}"
    text = _differ(gone, new, "text")
    time = _differ(gone, new, "startMs", "endMs")
    what = "change" if text == time else "text change" if text else "time change"
    if len(new) == 1:
        return "caption change" if what == "change" else what
    return f"{what} in {_captions(len(new))}"


def _in_clips(before: dict[str, Any], after: dict[str, Any]) -> str:
    """What happened to the list of clips. A moved mark is a trim, not told here."""
    one, two = ([c["name"] for c in d.get("clips", [])] for d in (before, after))
    if len(one) != len(two):
        return "added clip" if len(two) > len(one) else "removed clip"
    if one != two:
        return "clip name"
    if before.get("activeClip") != after.get("activeClip"):
        return "clip choice"
    return ""


def describe(before: dict[str, Any], after: dict[str, Any]) -> str:
    """What was done to get from `before` to `after`."""
    captions = _in_captions(before.get("segments", []), after.get("segments", []))
    if captions:
        # Positions are kept by time, so they follow the captions.
        return captions
    clips = _in_clips(before, after)
    parts = [clips] if clips else []
    for key in [*after, *(k for k in before if k not in after)]:
        one, two = before.get(key), after.get(key)
        if one == two or key in ("segments", "activeClip"):
            continue
        # Opening another clip changes the trim; that is not a change of its own.
        if clips and key in ("clips", "trimStartMs", "trimEndMs"):
            continue
        part = _PARTS.get(key, "project change")
        if key == "style" and one and two:
            if {k for k in {**one, **two} if one.get(k) != two.get(k)} == {"anchorPct"}:
                part = _PARTS["positionOverrides"]
        if part not in parts:
            parts.append(part)
    return " and ".join(parts) or "project change"
