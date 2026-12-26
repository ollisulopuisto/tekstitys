"""What a stranger, or a client with a link, can make the server hold or store.

These go over every route, so a new one cannot forget its limit."""

import asyncio
import itertools
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from capslap_portal import app as portal
from test_portal import ADMIN, AUTH, CAPTIONS, publish, send_review

MB = 1024 * 1024


@pytest.fixture
def app(tmp_path):
    return portal.create_app(portal.Settings(data_dir=tmp_path, admin_token=ADMIN))


@pytest.fixture
def client(app):
    # A server error is an answer to look at, as it is for a real client.
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def routes(app, methods=("POST", "PUT", "PATCH", "DELETE", "GET")):
    found = [
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in sorted(route.methods)
        if method in methods
    ]
    assert found
    return found


def send_endlessly(app, method, path, headers=(), limit=40):
    """Send `limit` MB without saying how much; return (status, MB read)."""
    read, statuses = 0, []

    async def receive():
        nonlocal read
        if read >= limit:
            return {"type": "http.disconnect"}
        read += 1
        return {"type": "http.request", "body": b" " * MB, "more_body": read < limit}

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json"), *headers],
        "client": ("203.0.113.9", 1),
        "server": ("portal", 80),
    }
    asyncio.run(app(scope, receive, send))
    return statuses[0], read


def fill(path, token="nope", episode=1, video=1):
    return path.format(
        token=token,
        episode_id=episode,
        video_id=video,
        series_id=1,
        feedback_id=1,
        platform="youtube",
    )


def test_nothing_is_read_from_a_stranger_on_the_editors_side(app):
    for method, path in routes(app):
        if path.startswith("/api/admin"):
            assert send_endlessly(app, method, fill(path)) == (401, 0), (method, path)


def test_no_route_reads_a_body_without_end(app, client):
    out = publish(client)
    ids = dict(
        token=out["seriesLink"].split("/")[-1],
        episode=int(out["episodeLink"].split("/")[-1]),
        video=out["video"]["id"],
    )
    key = [(b"authorization", AUTH["Authorization"].encode())]
    for method, path in routes(app, ("POST", "PUT", "PATCH")):
        if (method, path) == ("PUT", "/api/admin/videos/{video_id}/file"):
            continue  # a video: streamed to disk, with a limit of its own
        for real in (ids, {}):
            status, read = send_endlessly(app, method, fill(path, **real), key)
            assert read <= 7, (method, path, real)
            # One that takes no body does its work without reading any.
            assert status == 200 and not read or 400 <= status < 500, (method, path)


def test_nothing_is_read_from_a_client_without_a_real_link(app, client):
    """A body can come as slowly as its sender likes, and hold its place."""
    publish(client)
    asked = [(m, p) for m, p in routes(app) if p.startswith("/api/s/")]
    assert len(asked) > 6
    for method, path in asked:
        assert send_endlessly(app, method, fill(path)) == (404, 0), (method, path)


def test_a_body_that_says_it_is_too_big_is_not_read(app):
    length = [(b"content-length", str(900 * MB).encode())]
    path = "/api/s/nope/episodes/1/feedback"
    assert send_endlessly(app, "POST", path, length) == (413, 0)


def test_everything_a_client_can_add_has_a_largest_number(app, client, tmp_path):
    """However small each is: they are all listed on the editor's page."""
    out = publish(client)
    token = out["seriesLink"].split("/")[-1]
    ids = dict(
        token=token,
        episode=int(out["episodeLink"].split("/")[-1]),
        video=out["video"]["id"],
    )
    tables = ("series", "episodes", "videos", "captions", "posts", "feedback")

    def rows():
        with sqlite3.connect(tmp_path / "portal.sqlite3") as c:
            return sum(
                c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables
            )

    def send(method, path):
        if path.endswith("/review"):
            return send_review(client, token, ids["video"], json.dumps(CAPTIONS))
        body = {"text": "a", "title": "a", "body": "a", "approved": True}
        return client.request(method, path, json=body)

    client_side = [
        (method, fill(path, **ids))
        for method, path in routes(app, ("POST", "PUT", "PATCH", "DELETE"))
        if path.startswith("/api/s/")
    ]
    assert len(client_side) >= 4
    for method, path in client_side:
        for _ in range(1001):
            before = rows()
            send(method, path)
            if rows() == before:
                break
        assert rows() == before, (method, path)


def test_a_client_cannot_fill_the_disk(client, tmp_path):
    out = publish(client)
    token = out["seriesLink"].split("/")[-1]
    base = f"/api/s/{token}"
    segment = {"startMs": 0, "endMs": 1, "text": "x" * (2 * MB)}
    big = json.dumps({"segments": [segment, segment]})
    answers = [send_review(client, token, out["video"]["id"], big) for _ in range(30)]
    assert answers[0].status_code == 200
    assert answers[-1].status_code == 409
    assert "editor" in answers[-1].json()["error"]
    feedback = f"{base}/episodes/{out['episodeLink'].split('/')[-1]}/feedback"
    text = {"text": "ä" * 10_000}
    codes = [client.post(feedback, json=text).status_code for _ in range(1100)]
    assert codes[0] == 200 and codes[-1] == 409
    size = sum(f.stat().st_size for f in tmp_path.rglob("*") if f.is_file())
    assert size < 120 * MB

    # The editor is not held back by what a client sent.
    new = client.put(
        f"/api/admin/videos/{out['video']['id']}/captions",
        headers=AUTH,
        content=big,
    )
    assert new.status_code == 200


ODD_CAPTIONS = [
    "[" * 200_000,
    '{"segments": ' + "[" * 200_000,
    '{"segments": [NaN, 1]}',
    '{"segments": [{"text": "a", "startMs": Infinity}, {"text": "b"}]}',
    '{"segments": [{"text": "\\ud800", "startMs": 0, "endMs": 1}]}',
    '{"segments": [1, 2]}',
    '{"segments": [], "review": [1]}',
    '{"segments": [], "review": "x"}',
    '{"segments": {}}',
    "null",
    "\xff\xfe",
]


@pytest.mark.parametrize("body", ODD_CAPTIONS, ids=range(len(ODD_CAPTIONS)))
def test_odd_captions_are_refused_and_not_kept(client, body):
    out = publish(client)
    video = f"videos/{out['video']['id']}"
    client_side = f"/api/s/{out['seriesLink'].split('/')[-1]}/{video}"
    before = client.get(f"{client_side}/captions").text
    raw = body.encode("latin-1")
    assert client.post(f"{client_side}/review", content=raw).status_code == 422
    editor = client.put(f"/api/admin/{video}/captions", headers=AUTH, content=raw)
    assert editor.status_code == 422
    assert client.get(f"{client_side}/captions").text == before


OPENS = """
import { readFileSync } from 'node:fs'
const { parseCaptionsFile } = await import(process.argv[1])
const opens = JSON.parse(readFileSync(0, 'utf8')).map((text) => {
  try { parseCaptionsFile(text); return true } catch { return false }
})
console.log(JSON.stringify(opens))
"""


def test_whatever_is_kept_opens_on_the_review_page(client):
    """Asks the page's own parser, so the two cannot come to disagree."""
    core = Path(__file__).resolve().parents[2] / "review/core.js"
    odd = ["", "null", '"x"', "true", "{}", "[]", "-5", "0", "1", "1.5", '"2"', "1e400"]
    odd.append("9" * 400)
    cues = [
        "{"
        + ", ".join(
            f'"{name}": {value}'
            for name, value in (("startMs", start), ("endMs", end))
            if value
        )
        + "}"
        for start, end in itertools.product(odd, odd)
    ]
    files = [f'{{"segments": [{cue}]}}' for cue in cues]
    path = f"/api/admin/videos/{publish(client)['video']['id']}/captions"
    kept = [client.put(path, headers=AUTH, content=f).status_code == 200 for f in files]
    found = subprocess.run(
        ["node", "--input-type=module", "-e", OPENS, core.as_uri()],
        input=json.dumps(files),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    opens = json.loads(found.stdout)
    unopenable = [f[:90] for f, k, o in zip(files, kept, opens, strict=True) if k > o]
    assert unopenable == []
    # Ordinary times are kept, whole or not.
    assert kept[files.index('{"segments": [{"startMs": 0, "endMs": 1.5}]}')]


HUGE = 10**30


def test_no_odd_number_or_text_is_a_server_error(app, client):
    out = publish(client)
    token = out["seriesLink"].split("/")[-1]
    odd = [
        {"text": "a", "atMs": HUGE},
        {"text": "a", "videoId": HUGE},
        {"text": "\ud800"},
        {"title": "\ud800", "body": "x"},
        {"approved": True, "author": "\ud800"},
    ]
    for method, path in routes(app):
        for ids in ({"episode": HUGE, "video": HUGE}, {}):
            for body in odd:
                r = client.request(
                    method,
                    fill(path, token=token, **ids),
                    headers=AUTH,
                    content=json.dumps(body),
                )
                assert r.status_code < 500, (method, path, ids, body)


def test_captions_download_under_any_name(client):
    out = publish(client)
    body = {
        "label": "l",
        "filename": "Обзор 1.mp4",
        "captions": CAPTIONS,
    }
    episode = out["episodeLink"].split("/")[-1]
    made = client.post(
        f"/api/admin/episodes/{episode}/videos", headers=AUTH, json=body
    ).json()
    r = client.get(f"/api/admin/videos/{made['id']}/captions", headers=AUTH)
    assert r.status_code == 200
    # admin.js reads filename*=utf-8'' first.
    assert "filename*=utf-8''%D0%9E" in r.headers["content-disposition"]


def test_the_list_of_routes_is_not_published(client):
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert client.get(path).status_code == 404
