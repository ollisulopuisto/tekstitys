"""Transcripts made elsewhere, read as captions, so that a recording that has been
transcribed once is not transcribed again.

Reads SRT and WebVTT subtitles, the JSON of Whisper (OpenAI's, MLX, faster-whisper,
WhisperX) and of whisper.cpp, and the app's own captions file."""

import html
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.models.captions import (
    DEFAULT_MAX_CAPTION_WORDS,
    MIN_SEGMENT_MS,
    CaptionSegment,
    CaptionsFile,
    UnreadableCaptions,
    WordSpan,
    _ms,
    _text,
    apply_orphan_rules,
    chunk_long_segments,
)

SUFFIXES = (".srt", ".vtt", ".json")

_CLOCK = r"((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})"
_TIMES = re.compile(rf"\s*{_CLOCK}\s*-->\s*{_CLOCK}")
_TAG = re.compile(r"<[^>]*>|\{\\[^}]*\}")


def _clock_ms(clock: str) -> int:
    whole, _, part = clock.replace(",", ".").partition(".")
    seconds = 0
    for field in whole.split(":"):
        seconds = seconds * 60 + int(field)
    return _ms(seconds * 1000 + int(part.ljust(3, "0")))


def _is_cue_start(lines: list[str], at: int) -> bool:
    """Whether line `at` begins a cue: a time line, or a number and a time line."""
    if _TIMES.match(lines[at]):
        return True
    return (
        lines[at].strip().isdigit()
        and at + 1 < len(lines)
        and bool(_TIMES.match(lines[at + 1]))
    )


def _from_subtitles(text: str) -> list[CaptionSegment]:
    segments = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        times = _TIMES.match(lines[i])
        i += 1
        if not times:
            continue
        words = []
        while i < len(lines):
            if not lines[i].strip():
                i += 1
                break
            # Some tools leave the empty line out between cues: then the next cue's
            # time line, or its number and time line, are its own and not words of this
            # one. Left where they are, for the loop above to read as a cue.
            if _is_cue_start(lines, i):
                break
            words += html.unescape(_TAG.sub("", lines[i])).split()
            i += 1
        segments.append(
            CaptionSegment(_clock_ms(times[1]), _clock_ms(times[2]), " ".join(words))
        )
    return segments


def _seconds(value: Any) -> int:
    return _ms(round(float(value) * 1000))


def _whisper_words(raw: list[dict], spaced: bool) -> list[WordSpan]:
    """The words with their times, or none at all if one has no time: the cue's
    text is then spread evenly, and no word goes missing."""
    words: list[WordSpan] = []
    for item in raw:
        text = _text(item.get("word", item.get("text")))
        if not text.strip():
            continue
        if item.get("start") is None or item.get("end") is None:
            return []
        start, end = _seconds(item["start"]), _seconds(item["end"])
        # Whisper begins each word with a space; a piece without one belongs to
        # the word before it.
        if spaced and words and not text[0].isspace():
            words[-1].text += text.strip()
            words[-1].end_ms = end
        else:
            lead = " " if words else ""
            words.append(WordSpan(start, end, lead + text.strip()))
    return words


def _from_whisper(raw: list[dict]) -> list[CaptionSegment]:
    spaced = any(
        _text(word.get("word", word.get("text")))[:1].isspace()
        for segment in raw
        for word in segment.get("words") or []
    )
    return [
        CaptionSegment(
            _seconds(segment["start"]),
            _seconds(segment["end"]),
            " ".join(_text(segment.get("text")).split()),
            _whisper_words(segment.get("words") or [], spaced),
        )
        for segment in raw
    ]


def _from_whisper_cpp(raw: list[dict]) -> list[CaptionSegment]:
    return [
        CaptionSegment(
            _ms(item["offsets"]["from"]),
            _ms(item["offsets"]["to"]),
            " ".join(_text(item.get("text")).split()),
        )
        for item in raw
    ]


def _moved(segments: list[CaptionSegment], offset_ms: int) -> list[CaptionSegment]:
    """The cues `offset_ms` later; what would be before the start is left out."""
    moved = []
    for segment in segments:
        end = segment.end_ms + offset_ms
        if end <= 0:
            continue
        words = [
            replace(
                word,
                start_ms=max(0, word.start_ms + offset_ms),
                end_ms=max(0, word.end_ms + offset_ms),
            )
            for word in segment.words
        ]
        start = max(0, segment.start_ms + offset_ms)
        moved.append(replace(segment, start_ms=start, end_ms=end, words=words))
    return moved


def read(
    text: str, offset_ms: int = 0, max_words: int = DEFAULT_MAX_CAPTION_WORDS
) -> list[CaptionSegment]:
    """The captions in `text`. Long cues are broken up as the app's own transcripts
    are; a captions file of the app comes as it is.

    Raises UnreadableCaptions when there are none, or one has no sound time."""
    text = text.removeprefix("\ufeff")
    own = False
    try:
        if text.lstrip()[:1] in ("{", "["):
            data = json.loads(text)
            raw = data.get("segments") if isinstance(data, dict) else data
            if isinstance(data, dict) and "transcription" in data:
                segments = _from_whisper_cpp(data["transcription"])
            elif raw and "startMs" in raw[0]:
                own = True
                segments = CaptionsFile.from_json_str(text).segments
            else:
                segments = _from_whisper(raw or [])
        else:
            segments = _from_subtitles(text)
    except UnreadableCaptions:
        raise
    except (
        ValueError,
        TypeError,
        AttributeError,
        LookupError,
        OverflowError,
        RecursionError,
    ) as err:
        raise UnreadableCaptions(f"not a sound transcript ({err})") from err

    segments = [s for s in _moved(segments, offset_ms) if s.text.strip()]
    if not segments:
        raise UnreadableCaptions("there are no captions in it")
    segments.sort(key=lambda s: s.start_ms)
    if own:
        return segments
    for segment in segments:
        segment.end_ms = max(segment.end_ms, segment.start_ms + MIN_SEGMENT_MS)
        if not segment.words:
            segment.update_text(segment.text)
    return chunk_long_segments(apply_orphan_rules(segments), max_words)


def load(
    path: str | Path, offset_ms: int = 0, max_words: int = DEFAULT_MAX_CAPTION_WORDS
) -> list[CaptionSegment]:
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")  # subtitles from old Windows
    return read(text, offset_ms, max_words)


def beside(video: str | Path) -> Path | None:
    """A transcript with the video's own name, in its folder."""
    video = Path(video)
    names = [name + suffix for suffix in SUFFIXES for name in (video.name, video.stem)]
    return next((p for n in names if (p := video.with_name(n)).is_file()), None)
