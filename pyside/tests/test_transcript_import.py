"""A transcript made elsewhere becomes captions, and nothing is transcribed again."""

import json
import shutil

import pytest
from PySide6.QtWidgets import QFileDialog

from app.api import import_transcript, load_captions, save_captions
from app.cli import run_cli
from app.models import transcript
from app.models.captions import (
    CaptionsFile,
    CaptionSegment,
    CaptionStyle,
    UnreadableCaptions,
)
from app.views.main_window import MainWindow

SRT = """\ufeff1\r
00:00:01,000 --> 00:00:02,500\r
<i>Moi</i> kaikki\r
\r
2\r
01:00:03,000 --> 01:00:04,000\r
toinen\r
rivi &amp; kolmas\r
"""
VTT = """WEBVTT - a title

NOTE this is not speech

STYLE
::cue { color: red }

intro
00:01.000 --> 00:02.500 align:start position:0%
<v Kari>Moi kaikki</v>

01:00:03.000 --> 01:00:04.000
toinen
rivi &amp; kolmas
"""
WHISPER = {
    "language": "fi",
    "segments": [
        {
            "start": 1.0,
            "end": 2.5,
            "text": " Moi kauko-ohjattava.",
            "words": [
                {"start": 1.0, "end": 1.5, "word": " Moi"},
                {"start": 1.5, "end": 1.9, "word": " kauko"},
                {"start": 1.9, "end": 2.5, "word": "-ohjattava."},
            ],
        }
    ],
}
WHISPER_CPP = {
    "transcription": [{"offsets": {"from": 1000, "to": 2500}, "text": " Moi kaikki"}]
}


def told(segments):
    return [(s.start_ms, s.end_ms, s.text) for s in segments]


@pytest.mark.parametrize("text", [SRT, VTT], ids=["srt", "vtt"])
def test_subtitles_are_read(text):
    assert told(transcript.read(text)) == [
        (1000, 2500, "Moi kaikki"),
        (3_603_000, 3_604_000, "toinen rivi & kolmas"),
    ]


def test_cues_with_no_empty_line_between_them_are_still_two():
    """Some tools write an SRT without the blank line. The next cue's number and its
    time line are then no words of this one, and its time is not its own."""
    text = (
        "1\n00:00:01,000 --> 00:00:02,000\nMoi kaikki\n"
        "2\n00:00:03,000 --> 00:00:04,000\ntoinen rivi\n"
    )
    cues = transcript.read(text)
    assert [(c.start_ms, c.end_ms, c.text) for c in cues] == [
        (1000, 2000, "Moi kaikki"),
        (3000, 4000, "toinen rivi"),
    ]


def test_cues_without_numbers_and_without_empty_lines_are_all_read():
    """A cue may begin with its time line alone. It is not the words of the one before
    it, and it is not passed over either."""
    text = (
        "00:00:01.000 --> 00:00:02.000\nMoi kaikki\n"
        "00:00:03.000 --> 00:00:04.000\ntoinen rivi\n"
        "00:00:05.000 --> 00:00:06.000\nkolmas juttu\n"
    )
    cues = transcript.read(text)
    assert [(c.start_ms, c.end_ms, c.text) for c in cues] == [
        (1000, 2000, "Moi kaikki"),
        (3000, 4000, "toinen rivi"),
        (5000, 6000, "kolmas juttu"),
    ]


def test_whisper_keeps_the_time_of_each_word_and_joins_the_parts_of_one():
    (cue,) = transcript.read(json.dumps(WHISPER))
    assert cue.text == "Moi kauko-ohjattava."
    assert [(w.start_ms, w.end_ms, w.text.strip()) for w in cue.words] == [
        (1000, 1500, "Moi"),
        (1500, 2500, "kauko-ohjattava."),
    ]


def test_words_without_spaces_are_words_of_their_own_when_none_has_one():
    """Some tools leave the spaces out of every word."""
    data = json.loads(json.dumps(WHISPER))
    data["segments"][0]["text"] = "Moi kaikki"
    data["segments"][0]["words"] = [
        {"start": 1.0, "end": 1.5, "word": "Moi"},
        {"start": 1.5, "end": 2.5, "word": "kaikki"},
    ]
    (cue,) = transcript.read(json.dumps(data))
    assert [w.text.strip() for w in cue.words] == ["Moi", "kaikki"]


def test_a_word_without_a_time_leaves_the_cue_its_text():
    data = json.loads(json.dumps(WHISPER))
    del data["segments"][0]["words"][1]["start"]
    (cue,) = transcript.read(json.dumps(data))
    assert cue.text == "Moi kauko-ohjattava."
    assert cue.words[0].start_ms == 1000 and cue.words[-1].end_ms == 2500


def test_whisper_cpp_is_read():
    assert told(transcript.read(json.dumps(WHISPER_CPP))) == [
        (1000, 2500, "Moi kaikki")
    ]


def test_long_cues_are_broken_up_but_the_apps_own_are_left_alone():
    text = "yksi kaksi kolme neljä viisi kuusi seitsemän"
    srt = f"1\n00:00:00,000 --> 00:00:07,000\n{text}\n"
    assert len(transcript.read(srt, max_words=4)) == 2
    own = CaptionsFile(segments=[CaptionSegment(0, 7000, text)])
    assert told(transcript.read(own.to_json_str(), max_words=4)) == [(0, 7000, text)]


def test_the_offset_moves_words_too_and_drops_what_is_before_the_start():
    cues = transcript.read(SRT, offset_ms=-2000)
    assert told(cues)[0] == (0, 500, "Moi kaikki")
    assert all(w.start_ms >= 0 for w in cues[0].words)
    assert told(transcript.read(SRT, offset_ms=-3000)) == [
        (3_600_000, 3_601_000, "toinen rivi & kolmas")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "just prose",
        "{",
        "[]",
        "3",
        "null",
        "{}",
        '{"segments": 3}',
        '{"segments": [3]}',
        '{"segments": [{"start": "x", "end": 1, "text": "a"}]}',
        '{"segments": [{"start": NaN, "end": 1, "text": "a"}]}',
        '{"transcription": [{"text": "a"}]}',
        "1\n00:00:01,000 --> 00:00:02,000\n\n",
    ],
)
def test_what_is_no_transcript_is_said_to_be_none(text):
    with pytest.raises(UnreadableCaptions):
        transcript.read(text)


# --- the command line ---


def test_the_command_line_imports(tmp_path, capsys):
    video = tmp_path / "talk.mp4"
    video.touch()
    srt = tmp_path / "talk.srt"
    srt.write_text(SRT, encoding="utf-8")
    argv = ["import", str(video), str(srt), "--preset", "karaoke", "--json"]
    assert run_cli(argv) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["cueCount"] == 2
    saved = load_captions(video)
    assert saved.segments[0].text == "Moi kaikki"
    assert saved.style.template_id == "karaoke"


def test_the_command_line_replaces_captions_only_when_told(tmp_path, capsys):
    video = tmp_path / "talk.mp4"
    video.touch()
    mine = CaptionsFile(
        segments=[CaptionSegment(0, 1000, "corrected by hand")],
        style=CaptionStyle(font_size=99),
        trim_start_ms=500,
        trim_end_ms=900,
    )
    save_captions(mine, video)
    srt = tmp_path / "talk.srt"
    srt.write_text(SRT, encoding="utf-8")
    assert run_cli(["import", str(video), str(srt), "--json"]) == 1
    assert "--replace" in json.loads(capsys.readouterr().out)["error"]
    assert load_captions(video).segments[0].text == "corrected by hand"

    assert run_cli(["import", str(video), str(srt), "--replace", "--json"]) == 0
    now = load_captions(video)
    assert now.segments[0].text == "Moi kaikki"
    assert (now.style.font_size, now.trim_start_ms) == (99, 500)


def test_the_api_imports(tmp_path):
    srt = tmp_path / "old.srt"
    srt.write_bytes("1\n00:00:01,000 --> 00:00:02,000\nTänään\n".encode("cp1252"))
    assert import_transcript(srt).segments[0].text == "Tänään"


# --- the window ---


@pytest.fixture
def window(qtbot, sample_video, tmp_path):
    video = tmp_path / "talk.mp4"
    shutil.copy(sample_video, video)
    window = MainWindow()
    qtbot.addWidget(window)
    window.talk = video
    yield window
    window.project.is_dirty = False
    window.close()


def test_the_menu_imports_and_undo_brings_the_old_captions_back(
    window, tmp_path, monkeypatch
):
    window.load_video(str(window.talk))
    window.set_caption_segments([CaptionSegment(0, 1000, "old")])
    srt = tmp_path / "elsewhere.srt"
    srt.write_text(SRT, encoding="utf-8")
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(srt), ""))
    )
    next(
        a for a in window._menu_actions if a.objectName() == "import_transcript"
    ).trigger()
    assert told(window.project.segments)[0] == (1000, 2500, "Moi kaikki")
    assert window.project.is_dirty
    window._undo_project()
    assert [s.text for s in window.project.segments] == ["old"]


def test_a_damaged_transcript_changes_nothing(window, tmp_path):
    window.load_video(str(window.talk))
    window.set_caption_segments([CaptionSegment(0, 1000, "old")])
    bad = tmp_path / "bad.srt"
    bad.write_text("prose")
    window.import_transcript_file(str(bad))
    assert [s.text for s in window.project.segments] == ["old"]
    assert "bad.srt" in window.toast.label.text()


def test_a_transcript_beside_the_video_is_offered(window):
    window.talk.with_suffix(".srt").write_text(SRT, encoding="utf-8")
    window.load_video(str(window.talk))
    assert window.project.segments == []
    assert "talk.srt" in window.toast.label.text()
    window.toast.action_button.click()
    assert window.project.segments[0].text == "Moi kaikki"


def test_a_transcript_is_not_offered_over_captions(window):
    save_captions(CaptionsFile(segments=[CaptionSegment(0, 9, "a")]), window.talk)
    window.talk.with_suffix(".srt").write_text(SRT, encoding="utf-8")
    window.load_video(str(window.talk))
    assert "talk.srt" not in window.toast.label.text()


def test_a_transcript_is_dropped_on_the_window_with_its_video(window, tmp_path):
    srt = tmp_path / "elsewhere.vtt"
    srt.write_text(VTT, encoding="utf-8")
    window.open_dropped([str(srt), str(window.talk)])
    assert window.project.video_path == str(window.talk)
    assert window.project.segments[0].text == "Moi kaikki"
