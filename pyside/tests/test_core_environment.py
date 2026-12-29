"""In the packaged app, nothing in the environment chooses what program runs."""

import re
import sys
from pathlib import Path

import pytest

from app import core_client
from app.core_client import CoreClient

RUST = Path(__file__).resolve().parents[2] / "rust" / "src"
# What the core reads that names no program: where the system keeps things, where
# downloaded models are (checked against their hashes), and more logging. The
# library path is the system's own business, which ignores it in a signed app.
HARMLESS = {
    "HOME",
    "USERPROFILE",
    "LOCALAPPDATA",
    "XDG_CACHE_HOME",
    "DYLD_LIBRARY_PATH",
    "CAPSLAP_DEBUG",
    "CAPSLAP_ORUKEET_CACHE",
    "TEKSTITYS_ORUKEET_CACHE",
    "CAPSLAP_WHISPER_MODELS",
    "TEKSTITYS_WHISPER_MODELS",
}

ANSWERS_WITH_ITS_ENVIRONMENT = """\
#!{python}
import json, os, sys
for line in sys.stdin:
    answer = {{"id": json.loads(line)["id"], "result": dict(os.environ)}}
    print(json.dumps(answer), flush=True)
"""


def environment(tmp_path) -> dict:
    core = tmp_path / "rust" / "target" / "release" / "core"
    core.parent.mkdir(parents=True)
    core.write_text(ANSWERS_WITH_ITS_ENVIRONMENT.format(python=sys.executable))
    core.chmod(0o755)
    client = CoreClient(binary_path=str(core))
    try:
        return client.call("ping", None).result(timeout=5)
    finally:
        client.close()


def read_by_the_core() -> set[str]:
    code = "".join(p.read_text() for p in RUST.rglob("*.rs"))
    return set(re.findall(r'env::var(?:_os)?\(\s*"(\w+)"', code))


def test_the_packaged_app_runs_only_its_own_programs(qapp, tmp_path, monkeypatch):
    names = read_by_the_core()
    assert {"CAPSLAP_WHISPER_CLI", "FFMPEG_PATH"} <= names
    choosing = names - HARMLESS
    for name in choosing:
        monkeypatch.setenv(name, "/planted/program")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    given = environment(tmp_path)
    assert {n for n in choosing if given.get(n) == "/planted/program"} == set()


def test_a_developer_can_still_choose_them(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("CAPSLAP_WHISPER_CLI", "/my/whisper")
    assert environment(tmp_path)["CAPSLAP_WHISPER_CLI"] == "/my/whisper"


def program(path: Path, code: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\nexit {code}\n")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize(
    "name, variable", [("ffmpeg", "FFMPEG_PATH"), ("ffprobe", "FFPROBE_PATH")]
)
def test_a_program_that_does_not_start_is_not_given_to_the_core(
    qapp, tmp_path, monkeypatch, name, variable
):
    """Homebrew's updates leave rust/bin with a copy whose libraries are gone: it is
    there and may be run, and ends at once."""
    monkeypatch.delenv(variable, raising=False)
    broken = program(tmp_path / "rust" / "bin" / name, code=134)
    working = program(tmp_path / "path" / name)
    monkeypatch.setenv("PATH", f"{working.parent}:/usr/bin:/bin")
    monkeypatch.setattr(core_client, "INSTALLED", (working.parent,))
    given = environment(tmp_path)
    assert given[variable] != str(broken)
    assert given[variable] == str(working)


@pytest.mark.parametrize(
    "name, variable", [("ffmpeg", "FFMPEG_PATH"), ("ffprobe", "FFPROBE_PATH")]
)
def test_the_program_a_developer_chose_comes_before_the_copy(
    qapp, tmp_path, monkeypatch, name, variable
):
    program(tmp_path / "rust" / "bin" / name)
    mine = program(tmp_path / "mine" / name)
    monkeypatch.setenv(variable, str(mine))
    assert environment(tmp_path)[variable] == str(mine)
