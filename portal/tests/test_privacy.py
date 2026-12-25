"""What the portal keeps to itself: the secret links, and texts not meant to go out."""

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient

from capslap_portal import app as portal
from test_limits import fill, routes
from test_portal import ADMIN, AUTH, publish


@pytest.fixture
def app(tmp_path):
    return portal.create_app(portal.Settings(data_dir=tmp_path, admin_token=ADMIN))


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def everything(app, out) -> list[str]:
    """The path of every page and answer there is to get for this video."""
    ids = dict(
        token=out["seriesLink"].split("/")[-1],
        episode=int(out["episodeLink"].split("/")[-1]),
        video=out["video"]["id"],
    )
    return [fill(path, **ids) for _, path in routes(app, ("GET",))]


def test_the_log_never_holds_a_link_or_the_token(tmp_path):
    """A link is the only key a client has. Runs the real server, as it is started."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = tmp_path / "log"
    with log.open("w") as out:
        server = subprocess.Popen(
            [sys.executable, "-m", "capslap_portal"],
            env=os.environ
            | {
                "PORTAL_ADMIN_TOKEN": ADMIN,
                "PORTAL_DATA": str(tmp_path / "data"),
                "PORTAL_PORT": str(port),
                "PYTHONUNBUFFERED": "1",
            },
            stdout=out,
            stderr=subprocess.STDOUT,
        )
    try:
        link = "a-secret-link-nobody-may-see"
        paths = [
            f"/s/{link}",
            f"/s/{link}/",
            f"/api/s/{link}",
            f"/review/?captions=%2Fapi%2Fs%2F{link}%2Fvideos%2F1%2Fcaptions",
        ]
        deadline = time.monotonic() + 20
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/static/dom.js")
                break
            except urllib.error.URLError:
                assert time.monotonic() < deadline, log.read_text()
                time.sleep(0.05)
        for path in paths:
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}", headers=AUTH
            )
            try:
                urllib.request.urlopen(request).read()
            except urllib.error.HTTPError as err:
                assert err.code == 404
    finally:
        server.terminate()
        server.wait(timeout=10)
    said = log.read_text()
    assert str(port) in said  # it does log what it does
    assert link not in said and ADMIN not in said


def test_no_redirect_names_an_address(app):
    """Behind a proxy the portal may believe that it is asked over plain http. A
    redirect to such an address would send the secret link in it unprotected."""
    with TestClient(app, base_url="http://portal.internal:8080") as client:
        paths = everything(app, publish(client)) + ["/review", "/static", "/admin"]
        redirects = 0
        for path in paths:
            for asked in (path, path + "/", path.rstrip("/"), "//evil.example" + path):
                r = client.get(asked + "?a=1", headers=AUTH, follow_redirects=False)
                where = r.headers.get("location")
                if where is not None:
                    redirects += 1
                    assert where[0] == "/" and where[1:2] != "/", (asked, where)
                    assert where.endswith("?a=1"), (asked, where)
        assert redirects > 5


def test_a_browser_is_told_to_use_https_from_then_on(app, client):
    """A browser ignores this over plain http, as on a developer's own computer."""
    for path in [*everything(app, publish(client)), "/nothing-here", "/static/dom.js"]:
        said = client.get(path, follow_redirects=False).headers
        assert "max-age=" in said.get("strict-transport-security", ""), path


def test_a_client_never_gets_the_text_of_a_service_the_video_does_not_go_to(
    app, client
):
    out = publish(client)
    video = f"/api/admin/videos/{out['video']['id']}"
    token = out["seriesLink"].split("/")[-1]
    client.put(video + "/file", headers=AUTH, content=b"film")
    for service in ("youtube", "x"):
        text = {"title": "t", "body": f"text for {service}"}
        r = client.put(f"{video}/posts/{service}", headers=AUTH, json=text)
        assert r.status_code == 200
    r = client.put(f"{video}/platforms", headers=AUTH, json={"platforms": ["youtube"]})
    assert r.status_code == 200

    ids = dict(
        token=token,
        episode=int(out["episodeLink"].split("/")[-1]),
        video=out["video"]["id"],
    )
    answers = {}
    for method, path in routes(app):
        if not path.startswith("/api/admin"):
            for service in ("youtube", "x"):
                asked = fill(path, **ids).replace("youtube", service)
                body = {"approved": True, "title": "t", "body": "b", "text": "t"}
                r = client.request(method, asked, json=body)
                answers[method, asked] = r.text
    assert any("text for youtube" in text for text in answers.values())
    assert [asked for asked, text in answers.items() if "text for x" in text] == []

    # The editor still has it, and it is there again when the service is ticked.
    (series,) = client.get("/api/admin/series", headers=AUTH).json()
    r = client.get(f"/api/admin/series/{series['id']}", headers=AUTH)
    assert "text for x" in r.text
