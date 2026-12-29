"""Several clips from one video: they share its captions, and each has its own range."""

import base64
import json
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QInputDialog
from test_actions import Core

from app.api import CapSlapSession, load_captions, save_captions
from app.cli import run_cli
from app.models.captions import (
    CaptionSegment,
    CaptionsFile,
    CaptionStyle,
    Clip,
    ProjectState,
)
from app.models.changes import describe
from app.models.project import VideoMetadata
from app.views.main_window import MainWindow

CUE = CaptionSegment(0, 2000, "hello there")
TWO = [Clip("Intro", 1000, 2000), Clip("Best", 3000, 4500)]


def names(clips):
    return [(c.name, c.start_ms, c.end_ms) for c in clips]


# --- the file ---


def test_clips_are_saved_and_the_open_one_is_the_trim_older_versions_read():
    file = CaptionsFile(
        [CUE], trim_start_ms=3000, trim_end_ms=4500, clips=TWO, active_clip=1
    )
    data = json.loads(file.to_json_str())
    assert (data["trimStartMs"], data["trimEndMs"]) == (3000, 4500)
    again = CaptionsFile.from_dict(data)
    assert names(again.clips) == names(TWO)
    assert again.active_clip == 1


def test_a_file_without_clips_stays_as_it_was():
    data = CaptionsFile([CUE], trim_start_ms=1, trim_end_ms=9).to_dict()
    assert not {"clips", "activeClip"} & set(data)
    assert CaptionsFile.from_dict(data).clips == []


def test_a_new_trim_belongs_to_the_open_clip():
    file = CaptionsFile(
        [CUE], trim_start_ms=1500, trim_end_ms=1900, clips=TWO, active_clip=0
    )
    assert file.to_dict()["clips"][0] == {
        "name": "Intro",
        "startMs": 1500,
        "endMs": 1900,
    }
    assert names(TWO) == [("Intro", 1000, 2000), ("Best", 3000, 4500)]


def test_a_hand_written_list_of_clips_opens_at_its_first():
    file = CaptionsFile.from_dict(
        {"segments": [], "clips": [{"name": "A", "startMs": 5, "endMs": 9}]}
    )
    assert (file.active_clip, file.trim_start_ms, file.trim_end_ms) == (0, 5, 9)


def test_the_project_adds_opens_and_removes_clips(tmp_path):
    project = ProjectState(segments=[CUE], trim_start_ms=100, trim_end_ms=200)
    # The trim there was is a clip already; the new one is beside it.
    project.add_clip(300, 400)
    assert names(project.clip_list()) == [("Clip 1", 100, 200), ("Clip 2", 300, 400)]
    assert (project.active_clip, project.trim_start_ms) == (1, 300)
    project.trim_end_ms = 450
    project.select_clip(0)
    assert (project.trim_start_ms, project.trim_end_ms) == (100, 200)
    assert project.clip_list()[1].end_ms == 450
    assert project.save_sidecar(tmp_path / "a.capslap.json")
    other = ProjectState()
    assert other.load_sidecar(tmp_path / "a.capslap.json")
    assert names(other.clip_list()) == names(project.clip_list())
    project.remove_clip(0)
    assert names(project.clip_list()) == [("Clip 2", 300, 450)]
    assert project.trim_start_ms == 300
    project.remove_clip(0)
    assert (project.clip_list(), project.trim_start_ms) == ([], None)


def test_the_first_clip_of_a_whole_video_is_alone():
    project = ProjectState(segments=[CUE])
    project.add_clip(300, 400)
    assert names(project.clip_list()) == [("Clip 1", 300, 400)]


def test_a_new_clip_never_takes_a_name_that_is_in_use():
    project = ProjectState()
    for start in (0, 10, 20):
        project.add_clip(start, start + 5)
    project.remove_clip(1)
    project.add_clip(50, 60)
    assert len({c.name for c in project.clip_list()}) == 3


def test_opening_another_video_leaves_the_clips_behind():
    project = ProjectState()
    project.add_clip(0, 10)
    project.load_video("/other.mp4", {})
    assert (project.clips, project.active_clip) == ([], 0)


@pytest.mark.parametrize(
    "change, words",
    [
        (lambda p: p.add_clip(5000, 6000), "added clip"),
        (lambda p: p.remove_clip(1), "removed clip"),
        (lambda p: p.rename_clip(0, "Other"), "clip name"),
        (lambda p: p.select_clip(1), "clip choice"),
        (lambda p: setattr(p, "trim_end_ms", 1700), "trim"),
    ],
)
def test_undo_has_words_for_what_happens_to_clips(change, words):
    def snapshot():
        return CaptionsFile(
            project.segments,
            trim_start_ms=project.trim_start_ms,
            trim_end_ms=project.trim_end_ms,
            clips=project.clips,
            active_clip=project.active_clip,
        ).to_dict()

    project = ProjectState(
        segments=[CUE],
        clips=list(TWO),
        trim_start_ms=1000,
        trim_end_ms=2000,
    )
    before = snapshot()
    change(project)
    assert describe(before, snapshot()) == words


# --- the command line ---


@pytest.fixture
def captioned(own_video):
    late = CaptionSegment(2000, 4000, "and goodbye")
    save_captions(CaptionsFile([CUE, late]), own_video)
    return own_video


def run(capsys, *argv):
    status = run_cli([*map(str, argv), "--json"])
    return status, json.loads(capsys.readouterr().out)


def test_the_command_line_marks_clips(captioned, capsys, tmp_path):
    status, _ = run(
        capsys,
        "edit",
        captioned,
        *("--clip", "Intro", "0:01", "2.5"),
        *("--clip", "Best", "00:00:03.000", "4"),
    )
    assert status == 0
    status, info = run(capsys, "info", captioned)
    assert info["clips"] == [
        {"name": "Intro", "startMs": 1000, "endMs": 2500},
        {"name": "Best", "startMs": 3000, "endMs": 4000},
    ]
    # The same name marks the same clip anew.
    run(capsys, "edit", captioned, "--clip", "Best", "3.5", "4")
    assert names(load_captions(captioned).clips)[1] == ("Best", 3500, 4000)
    run(capsys, "edit", captioned, "--remove-clip", "Intro")
    assert [c.name for c in load_captions(captioned).clips] == ["Best"]


def test_the_command_line_takes_clips_from_a_csv(captioned, capsys, tmp_path):
    moments = tmp_path / "moments.csv"
    moments.write_text("name,start,end\nintro,00:00:01.000,2.5\nbest,3,4\n")
    assert run(capsys, "edit", captioned, "--clips", moments)[0] == 0
    assert names(load_captions(captioned).clips) == [
        ("intro", 1000, 2500),
        ("best", 3000, 4000),
    ]


@pytest.mark.parametrize(
    "argv",
    [
        ("edit", "--clip", "A", "5", "4"),
        ("edit", "--clip", "A", "x", "4"),
        ("edit", "--clip", " ", "1", "4"),
        ("edit", "--clip", "A", "nan", "4"),
        ("edit", "--remove-clip", "Nobody"),
        ("render", "--clip", "Nobody"),
        ("render", "--all-clips"),
    ],
)
def test_a_clip_that_cannot_be_is_an_error_and_changes_nothing(captioned, capsys, argv):
    sidecar = Path(f"{captioned}.capslap.json")
    before = sidecar.read_text()
    status, said = run(capsys, argv[0], captioned, *argv[1:])
    assert status == 1 and said["error"]
    assert sidecar.read_text() == before


def test_the_command_line_renders_each_clip_under_its_own_name(captioned, capsys):
    run(
        capsys,
        "edit",
        captioned,
        *("--clip", "Hyvä alku/1", "0.5", "1.5"),
        *("--clip", "Best", "2", "4"),
    )
    status, said = run(capsys, "render", captioned, "--all-clips")
    assert status == 0
    files = {r["clip"]: Path(r["captionedVideo"]) for r in said["rendered"]}
    assert {n: f.name for n, f in files.items()} == {
        "Hyvä alku/1": "sample_Hyvä-alku-1_9x16.mp4",
        "Best": "sample_Best_9x16.mp4",
    }
    with CapSlapSession() as session:
        lengths = {n: session.probe(f)["duration"] for n, f in files.items()}
    assert lengths == pytest.approx({"Hyvä alku/1": 1, "Best": 2}, abs=0.15)

    status, said = run(capsys, "render", captioned, "--clip", "Best")
    assert [r["clip"] for r in said["rendered"]] == ["Best"]
    # Rendering one does not open it in the editor.
    assert load_captions(captioned).active_clip == 0


def test_a_clip_that_does_not_render_does_not_hide_those_that_did(captioned, capsys):
    run(
        capsys,
        "edit",
        captioned,
        *("--clip", "Silent", "4.2", "4.8"),
        *("--clip", "Best", "2", "4"),
    )
    status, said = run(capsys, "render", captioned, "--all-clips")
    assert (status, said["ok"]) == (1, False)
    assert [f["clip"] for f in said["failed"]] == ["Silent"]
    assert [r["clip"] for r in said["rendered"]] == ["Best"]


# --- the window ---


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr("app.views.main_window.media.has_video", lambda path: True)
    w = MainWindow(core_client=Core())
    qtbot.addWidget(w)
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"x")
    w.player.media_player.source = lambda: QUrl.fromLocalFile(str(video))
    w.project.video = VideoMetadata(path=str(video), duration_sec=3600)
    w.project.sidecar_path = f"{video}.capslap.json"
    w._on_duration_changed(3_600_000)
    w.set_caption_segments([CUE])
    w.show()
    yield w
    w.project.is_dirty = False


def tabs(window):
    bar = window.clip_tabs
    return [bar.tabText(i) for i in range(bar.count())], bar.currentIndex()


def at(window, ms):
    window.player.media_player.position = lambda: ms


def test_a_tab_for_each_clip_and_a_range_for_each_tab(window):
    assert tabs(window) == (["Whole video"], 0)
    at(window, 600_000)
    window.new_clip_btn.click()
    assert tabs(window) == (["Clip 1"], 0)
    assert window.timeline.trim_start_ms == 600_000
    assert window.timeline.trim_end_ms == 660_000
    at(window, 1_200_000)
    window.new_clip_btn.click()
    assert tabs(window) == (["Clip 1", "Clip 2"], 1)
    window.timeline.set_trim_end_at(1_230_000)

    window.clip_tabs.setCurrentIndex(0)
    assert window.timeline.trim_start_ms == 600_000
    window.clip_tabs.setCurrentIndex(1)
    assert window.timeline.trim_end_ms == 1_230_000

    assert window._on_save_requested()
    saved = load_captions(window.project.video_path)
    assert names(saved.clips) == [
        ("Clip 1", 600_000, 660_000),
        ("Clip 2", 1_200_000, 1_230_000),
    ]


def test_a_new_clip_at_the_very_end_still_has_a_length(window):
    at(window, 3_600_000)
    window.new_clip_btn.click()
    line = window.timeline
    assert line.trim_end_ms - line.trim_start_ms >= 1000


def test_marking_the_whole_video_makes_its_tab_a_clip(window):
    window.timeline.set_trim_start_at(5000)
    assert tabs(window) == (["Clip 1"], 0)
    window._undo_project()
    assert tabs(window) == (["Whole video"], 0)


def test_the_clips_open_with_the_video(window, tmp_path):
    video = window.project.video_path
    save_captions(
        CaptionsFile(
            [CUE], clips=TWO, active_clip=1, trim_start_ms=3000, trim_end_ms=4500
        ),
        video,
    )
    window.project.is_dirty = False
    window.load_video(video)
    assert tabs(window) == (["Intro", "Best"], 1)
    window._on_duration_changed(3_600_000)
    assert window.timeline.trim_start_ms == 3000
    window.clip_tabs.setCurrentIndex(0)
    assert window.timeline.trim_end_ms == 2000


def test_saving_before_the_length_is_known_keeps_the_trim(window):
    video = window.project.video_path
    save_captions(CaptionsFile([CUE], trim_start_ms=3000, trim_end_ms=4500), video)
    window.project.is_dirty = False
    window.timeline.set_duration(0)
    window.load_video(video)
    assert window._on_save_requested()
    assert load_captions(video).trim_end_ms == 4500


def test_removing_and_renaming_can_be_undone(window, monkeypatch):
    for ms in (10_000, 100_000):
        at(window, ms)
        window.new_clip_btn.click()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Best bit", True))
    window._on_rename_clip()
    assert tabs(window) == (["Clip 1", "Best bit"], 1)
    window._on_remove_clip()
    assert tabs(window) == (["Clip 1"], 0)
    assert window.timeline.trim_start_ms == 10_000
    window.toast.action_button.click()
    assert tabs(window) == (["Clip 1", "Best bit"], 1)
    assert window.timeline.trim_start_ms == 100_000
    window._undo_project()
    assert tabs(window) == (["Clip 1", "Clip 2"], 1)


def test_two_clips_do_not_get_the_same_name(window, monkeypatch):
    for ms in (10_000, 100_000):
        at(window, ms)
        window.new_clip_btn.click()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Clip 1", True))
    window._on_rename_clip()
    assert tabs(window)[0] == ["Clip 1", "Clip 2"]
    assert "Clip 1" in window.toast.label.text()


def test_the_open_clip_is_rendered_under_its_name(window):
    window.render_btn.setEnabled(True)
    window._on_render_video_requested()
    params, future = window.core.last("burn")
    assert params["outputLabel"] is None  # the whole video, named as ever
    future.set_result([{"captionedVideo": "/out/talk.mp4"}])
    at(window, 10_000)
    window.new_clip_btn.click()
    window._on_render_video_requested()
    params, _ = window.core.last("burn")
    assert params["outputLabel"] == "Clip 1"
    assert params["trimStartMs"] == 10_000
    assert params["trimEndMs"] == 3_600_000 - 70_000


def test_render_all_makes_one_after_another(qtbot, window):
    assert not window.render_all_btn.isVisible()
    for ms in (10_000, 100_000):
        at(window, ms)
        window.new_clip_btn.click()
    assert window.render_all_btn.isVisible()
    window.render_btn.setEnabled(True)
    window.render_all_btn.click()

    def burns():
        return [(p, f) for m, p, f in window.core.calls if m == "burn"]

    assert [p["outputLabel"] for p, _ in burns()] == ["Clip 1"]
    assert not window.render_btn.isEnabled()
    assert not window.render_all_btn.isEnabled()
    burns()[0][1].set_result([{"captionedVideo": "/out/1.mp4"}])
    qtbot.waitUntil(lambda: len(burns()) == 2, timeout=2000)
    assert burns()[1][0]["outputLabel"] == "Clip 2"
    assert burns()[1][0]["trimStartMs"] == 100_000
    burns()[1][1].set_result([{"captionedVideo": "/out/2.mp4"}])
    qtbot.waitUntil(window.render_btn.isEnabled, timeout=2000)
    assert window.render_all_btn.isEnabled()
    assert tabs(window)[1] == 1  # the tab that was open still is


def test_a_clip_that_fails_does_not_stop_the_others(qtbot, window):
    for ms in (10_000, 100_000):
        at(window, ms)
        window.new_clip_btn.click()
    window.render_btn.setEnabled(True)
    window.render_all_btn.click()
    window.core.last("burn")[1].set_exception(RuntimeError("disk full"))
    qtbot.waitUntil(
        lambda: window.core.last("burn")[0]["outputLabel"] == "Clip 2", timeout=2000
    )
    window.core.last("burn")[1].set_result([{"captionedVideo": "/out/2.mp4"}])
    qtbot.waitUntil(window.render_btn.isEnabled, timeout=2000)
    assert "Clip 1" in window.toast.label.text()
    assert "disk full" in window.toast.label.text()


# --- the progress bar ---


def test_the_progress_bar_is_part_of_the_style_and_off_unless_chosen(captioned, capsys):
    assert load_captions(captioned).style.progress_bar is False
    run(capsys, "edit", captioned, "--progress-bar")
    assert load_captions(captioned).style.progress_bar is True
    # A preset is a look of its own; the flag beside it still counts.
    run(capsys, "edit", captioned, "--preset", "karaoke", "--progress-bar")
    assert load_captions(captioned).style.progress_bar is True
    run(capsys, "edit", captioned, "--no-progress-bar")
    assert load_captions(captioned).style.progress_bar is False


def lit(color):
    return color.red() > 180 and color.green() > 180 and color.blue() < 110


def bar_at(video, seconds, y_pct):
    """How far along the bar the picture is yellow, from 0 to 1."""
    with CapSlapSession() as session:
        frame = session.client.call(
            "extractFrame", {"videoPath": str(video), "timeMs": round(seconds * 1000)}
        ).result(timeout=30)
    image = QImage.fromData(base64.b64decode(frame["imageData"].split(",", 1)[1]))
    y = round(image.height() * y_pct / 100)
    return sum(lit(image.pixelColor(x, y)) for x in range(image.width())) / (
        image.width() * 0.86
    )


def test_the_bar_follows_the_clip_and_not_the_whole_video(captioned, capsys):
    run(
        capsys,
        "edit",
        captioned,
        "--progress-bar",
        *("--style-json", '{"progressYPct": 20}'),
        *("--clip", "Best", "2", "4"),
    )
    _, said = run(capsys, "render", captioned, "--clip", "Best")
    video = said["rendered"][0]["captionedVideo"]
    assert bar_at(video, 0.1, 20) < 0.15
    assert bar_at(video, 1.0, 20) == pytest.approx(0.5, abs=0.08)
    assert bar_at(video, 1.9, 20) > 0.85


def test_the_window_shows_the_bar_and_sends_it_to_the_render(window):
    panel = window.caption_panel
    panel.chk_progress.setChecked(True)
    panel.slider_progress.setValue(30)
    style = window.project.style
    assert (style.progress_bar, style.progress_y_pct) == (True, 30)
    at(window, 10_000)
    window.new_clip_btn.click()
    canvas = window.player.canvas
    window._on_position_changed(10_000 + 15_000)
    assert canvas.progress == pytest.approx(0.25)
    window._on_position_changed(5_000)  # before the clip
    assert canvas.progress == 0
    window._on_position_changed(200_000)
    assert canvas.progress == 1

    window._on_position_changed(10_000 + 30_000)
    rect = canvas._get_canvas_rect()
    picture = canvas.grab().toImage()
    scale = picture.width() / canvas.width()
    y = round((rect.top() + rect.height() * 0.30) * scale)

    def at_share(share):
        x = round((rect.left() + rect.width() * share) * scale)
        return picture.pixelColor(x, y)

    assert lit(at_share(0.3)) and not lit(at_share(0.7))

    window.render_btn.setEnabled(True)
    window._on_render_video_requested()
    assert window.core.last("burn")[0]["progressBar"] == {
        "yPct": 30.0,
        "color": style.progress_color,
        "trackColor": style.progress_track_color,
    }
    panel.chk_progress.setChecked(False)
    window.render_btn.setEnabled(True)
    window._on_render_video_requested()
    assert window.core.last("burn")[0]["progressBar"] is None


def test_a_saved_style_brings_its_bar(window):
    panel = window.caption_panel
    panel.set_style(CaptionStyle(progress_bar=True, progress_y_pct=48.0))
    assert panel.chk_progress.isChecked()
    assert panel.slider_progress.value() == 48
    assert panel.slider_progress.isEnabled()
    panel.set_style(CaptionStyle())
    assert not panel.chk_progress.isChecked()
    assert not panel.slider_progress.isEnabled()


# --- the end text ---


def test_the_end_text_shows_in_the_last_seconds_of_each_clip(captioned, capsys):
    run(
        capsys,
        "edit",
        captioned,
        *("--end-text", "WWWWWWWW"),
        *("--style-json", '{"endTextSeconds": 1, "endTextYPct": 20}'),
        *("--clip", "Best", "2", "5"),
    )
    style = load_captions(captioned).style
    assert (style.end_text, style.end_text_seconds) == ("WWWWWWWW", 1)
    # In the colour that bar_at looks for.
    run(capsys, "edit", captioned, "--style-json", '{"textColor": "#ffff00"}')
    _, said = run(capsys, "render", captioned, "--clip", "Best")
    video = said["rendered"][0]["captionedVideo"]
    assert bar_at(video, 1.5, 20) == 0
    assert bar_at(video, 2.8, 20) > 0.05

    run(capsys, "edit", captioned, "--end-text", "")
    assert load_captions(captioned).style.end_params() is None


def test_the_window_has_an_end_text(window):
    panel, canvas = window.caption_panel, window.player.canvas
    panel.txt_end.setText("vikasietotila.fi")
    panel.spin_end.setValue(2.5)
    panel.slider_end.setValue(30)
    style = window.project.style
    assert style.end_params() == {
        "text": "vikasietotila.fi",
        "seconds": 2.5,
        "yPct": 30.0,
    }
    start, end = window.timeline.trim_start_ms, window.timeline.trim_end_ms
    window._on_position_changed(end - 2600)
    assert not canvas.shows_end_text()
    window._on_position_changed(end - 2400)
    assert canvas.shows_end_text()
    window._on_position_changed(start)
    assert not canvas.shows_end_text()
    panel.txt_end.clear()
    window._on_position_changed(end)
    assert not canvas.shows_end_text()


def test_a_built_in_preset_leaves_the_bar_and_the_end_text(window, captioned, capsys):
    panel = window.caption_panel
    panel.set_style(CaptionStyle(progress_bar=True, end_text="vikasietotila.fi"))
    panel.combo_template.setCurrentIndex(panel.combo_template.findData("karaoke"))
    style = panel.current_style
    assert style.template_id == "karaoke"
    assert (style.progress_bar, style.end_text) == (True, "vikasietotila.fi")

    run(capsys, "edit", captioned, "--progress-bar", "--end-text", "vikasietotila.fi")
    run(capsys, "edit", captioned, "--preset", "karaoke")
    style = load_captions(captioned).style
    assert (style.progress_bar, style.end_text) == (True, "vikasietotila.fi")
