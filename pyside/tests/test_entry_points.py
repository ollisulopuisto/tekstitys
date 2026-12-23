"""The `tekstitys` command: what goes to the command line, what opens a window."""

import argparse
import sys

import pytest

import app.cli
import app.main
from app import clip_workflow

SRC = str(app.main.Path(app.main.__file__).resolve().parents[1] / "src")


@pytest.fixture
def run(monkeypatch):
    monkeypatch.syspath_prepend(SRC)
    import tekstitys

    ran = []
    monkeypatch.setattr(app.cli, "run_cli", lambda argv: ran.append(("cli", argv)) or 0)
    monkeypatch.setattr(app.main, "main", lambda: ran.append(("window", sys.argv[1:])))

    def go(*argv):
        monkeypatch.setattr(sys, "argv", ["tekstitys", *argv])
        try:
            tekstitys.main()
        except SystemExit as stop:
            assert not stop.code
        return ran

    return go


def subcommands():
    for action in app.cli.build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return list(action.choices)
    raise AssertionError("the command line has no subcommands")


@pytest.mark.parametrize("command", subcommands())
def test_every_subcommand_reaches_the_command_line(run, command):
    assert run(command, "x") == [("cli", [command, "x"])]


def test_a_video_or_nothing_opens_the_window(run):
    run("talk.mp4")
    assert run() == [("window", ["talk.mp4"]), ("window", [])]


FAKE_AUTORAFFKAT = """\
#!{python}
import json, sys
json.dump(sys.argv[1:], open({log!r}, "w"))
print("working")
{body}
"""


@pytest.fixture
def clips(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["tekstitys", "clips"])
    video, cuts = tmp_path / "talk show.mp4", tmp_path / "cuts.csv"
    video.write_bytes(b"x")
    cuts.write_text("name,start,end\n")

    def go(body, *extra, source=None):
        tool, log = tmp_path / "autoraffkat", tmp_path / "args.json"
        tool.write_text(
            FAKE_AUTORAFFKAT.format(python=sys.executable, log=str(log), body=body)
        )
        tool.chmod(0o755)
        argv = [source or str(video), "--cuts", str(cuts), "--autoraffkat", str(tool)]
        status = clip_workflow.render_clips([*argv, *extra])
        return status, app.cli.json.loads(log.read_text())

    go.video, go.cuts = video, cuts
    return go


def test_the_clips_made_are_the_ones_opened(clips):
    status, args = clips(
        r'print("OUTPUT\t/out/one clip.mp4"); print("OUTPUT\t/out/two.mp4")',
        "--overwrite",
        "--center-crop",
    )
    assert status == 0
    assert sys.argv[1:] == ["/out/one clip.mp4", "/out/two.mp4"]
    video = clips.video.resolve()
    assert args == [
        "render-clips",
        str(video),
        "--cuts",
        str(clips.cuts.resolve()),
        "--output-dir",
        str(video.parent / "talk show-vertical-clips"),
        "--overwrite",
        "--center-crop",
    ]


def test_a_file_url_is_the_file_it_names(clips):
    _, args = clips(r'print("OUTPUT\t/a.mp4")', source=clips.video.as_uri())
    assert args[1] == str(clips.video.resolve())


@pytest.mark.parametrize("body, status", [("sys.exit(3)", 3), ("", 1)])
def test_failed_clips_open_nothing(clips, body, status):
    assert clips(body)[0] == status
    assert sys.argv == ["tekstitys", "clips"]


@pytest.mark.parametrize("source", ["https://example.com/v.mp4", "file://host/v.mp4"])
def test_clips_need_a_local_video(clips, source):
    with pytest.raises(SystemExit):
        clips("", source=source)
