"""Publishing to the review portal and importing what comes back, against a
stand-in server that speaks the portal's editor API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.models.captions import CaptionSegment
from app.portal_client import Portal, PortalError
from app.services import secret_store
from app.views.main_window import MainWindow

TOKEN = "admin-token-for-tests"


class FakePortal:
    def __init__(self):
        self.published: list[dict] = []
        self.uploads: dict[int, bytes] = {}
        self.captions: dict[int, dict] = {}
        portal = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authorized(self):
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    self._reply(401, {"error": "Wrong or missing admin token."})
                    return False
                return True

            def _body(self):
                return self.rfile.read(int(self.headers.get("Content-Length", 0)))

            def do_POST(self):
                if not self._authorized():
                    return
                body = json.loads(self._body())
                portal.published.append(body)
                vid = len(portal.published)
                portal.captions[vid] = body["captions"]
                self._reply(
                    200,
                    {
                        "video": {
                            "id": vid,
                            "uploadUrl": f"/api/admin/videos/{vid}/file",
                        },
                        "seriesLink": "/s/tok",
                        "episodeLink": "/s/tok/e/1",
                    },
                )

            def do_PUT(self):
                if not self._authorized():
                    return
                vid = int(self.path.split("/")[-2])
                portal.uploads[vid] = self._body()
                self._reply(200, {"ok": True})

            def do_GET(self):
                if not self._authorized():
                    return
                if self.path == "/api/admin/series":
                    self._reply(200, [])
                    return
                vid = int(self.path.split("/")[-2])
                self._reply(200, portal.captions[vid])

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def fake_portal():
    portal = FakePortal()
    yield portal
    portal.server.shutdown()


def test_a_wrong_token_is_a_readable_error(fake_portal):
    with pytest.raises(PortalError, match="admin token"):
        Portal(fake_portal.url, "nope").series()
    with pytest.raises(PortalError, match="Can't reach"):
        Portal("http://127.0.0.1:9", TOKEN, timeout=2).series()


def test_portal_url_scheme_validation():
    # Only http and https URLs with valid netlocs are accepted.
    for unsafe_url in (
        "file:///etc/passwd",
        "ftp://example.com/pub",
        "gopher://example.com:70",
        "javascript:alert(1)",
        "http://",
        "https://",
        "data:text/plain,hello",
        "",
    ):
        with pytest.raises(PortalError, match="http or https address"):
            Portal(unsafe_url, TOKEN)

    # Valid URLs initialize correctly without error.
    p1 = Portal("http://localhost:8000", TOKEN)
    assert p1.url == "http://localhost:8000"
    p2 = Portal("https://portal.example.com/", TOKEN)
    assert p2.url == "https://portal.example.com"


def test_portal_request_path_validation():
    p = Portal("https://portal.example.com", TOKEN)
    # Rejects cross-origin, protocol-relative, and arbitrary scheme endpoints
    for unsafe_path in (
        "https://evil.com/api/admin",
        "http://portal.example.com/api/admin",
        "//evil.com/api/admin",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ):
        with pytest.raises(PortalError, match="must be relative"):
            p._request("GET", unsafe_path)


def test_publish_uploads_the_render_and_the_fixes_come_back(
    qtbot, tmp_path, fake_portal
):
    from PySide6.QtCore import QSettings

    from app.models.project import VideoMetadata
    from app.views.portal_dialog import URL_KEY

    window = MainWindow()
    qtbot.addWidget(window)
    window.set_caption_segments([CaptionSegment(0, 2000, "Kylläpä on sää")])
    source = tmp_path / "talk.mp4"
    source.write_bytes(b"source")
    window.project.video = VideoMetadata(path=str(source), duration_sec=2.0)
    proof = tmp_path / "talk_9x16_proof720p.mp4"
    proof.write_bytes(b"\x00" * (3 * 1024 * 1024 + 17))

    QSettings().setValue(URL_KEY, fake_portal.url)
    secret_store.write(secret_store.PORTAL_TOKEN, TOKEN)
    window.publish_to_portal(
        Portal(fake_portal.url, TOKEN),
        {
            "series": "Tekoälypodi",
            "episode": "Jakso 4",
            "label": "9:16 proof",
            "video": str(proof),
            "captions": True,
        },
    )
    qtbot.waitUntil(lambda: "Published" in window.status.currentMessage(), timeout=5000)
    (sent,) = fake_portal.published
    assert (sent["series"], sent["episode"], sent["label"]) == (
        "Tekoälypodi",
        "Jakso 4",
        "9:16 proof",
    )
    assert sent["captions"]["segments"][0]["text"] == "Kylläpä on sää"
    assert len(fake_portal.uploads[1]) == proof.stat().st_size
    assert f"{fake_portal.url}/s/tok/e/1" in window.status.currentMessage()

    # A client fixes a caption on the portal; the app fetches it for this video.
    fake_portal.captions[1]["segments"][0]["text"] = "Kyllä on sää"
    fake_portal.captions[1]["review"] = {"status": "changed", "reviewer": "Maija"}
    window._on_import_from_portal()
    qtbot.waitUntil(
        lambda: window.caption_panel.segments[0].text == "Kyllä on sää", timeout=5000
    )
    assert "Maija" in window.toast.text()
    window.close()


def test_import_from_portal_needs_a_publish_first(qtbot, tmp_path):
    from app.models.project import VideoMetadata

    window = MainWindow()
    qtbot.addWidget(window)
    window.project.video = VideoMetadata(path=str(tmp_path / "other.mp4"))
    window._on_import_from_portal()
    assert "Publish this video" in window.toast.text()
    window.close()


def test_the_publish_dialog_uses_the_portal_from_settings(
    qtbot, tmp_path, fake_portal, monkeypatch
):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QLineEdit

    from app.models.project import VideoMetadata
    from app.views.portal_dialog import URL_KEY, PublishDialog

    QSettings().setValue(URL_KEY, fake_portal.url)
    secret_store.write(secret_store.PORTAL_TOKEN, TOKEN)
    window = MainWindow()
    qtbot.addWidget(window)
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"video")
    window.project.video = VideoMetadata(path=str(video), duration_sec=2.0)

    def fill_in(dialog):
        assert "Connected" in dialog.status.text()
        # The address and the token are Settings' business, not this dialog's.
        shown = [field.text() for field in dialog.findChildren(QLineEdit)]
        assert TOKEN not in shown and fake_portal.url not in shown
        dialog.series.setEditText("Podi")
        dialog.video.setText(str(video))
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(PublishDialog, "exec", fill_in)
    window._on_publish_to_portal()
    qtbot.waitUntil(lambda: "Published" in window.status.currentMessage(), timeout=5000)
    assert fake_portal.published[0]["series"] == "Podi"
    window.close()


class Elsewhere:
    """A server of someone else's: notes every request it gets."""

    def __init__(self):
        self.got = []
        elsewhere = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                elsewhere.got.append(dict(self.headers))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"[]")

            do_POST = do_PUT = do_GET

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_the_token_never_follows_a_redirect_to_another_server(code):
    elsewhere = Elsewhere()

    class Sends(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(code)
            where = f"http://localhost:{elsewhere.server.server_port}/elsewhere"
            self.send_header("Location", where)
            self.end_headers()

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.do_GET()

    portal = HTTPServer(("127.0.0.1", 0), Sends)
    threading.Thread(target=portal.serve_forever, daemon=True).start()
    try:
        client = Portal(f"http://127.0.0.1:{portal.server_port}", TOKEN, timeout=5)
        for call in (
            client.series,
            lambda: client.latest_captions(1),
            lambda: client.publish("a", "b", "c", "d.mp4", None),
        ):
            with pytest.raises(PortalError, match="localhost|30"):
                call()
        assert elsewhere.got == []
    finally:
        portal.shutdown()
        elsewhere.server.shutdown()


def test_a_redirect_within_the_portal_is_followed():
    class Moved(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/new":
                self.send_response(302)
                self.send_header("Location", "/new")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            ok = self.headers["Authorization"] == f"Bearer {TOKEN}"
            self.wfile.write(b'[{"title": "Podi"}]' if ok else b"[]")

    portal = HTTPServer(("127.0.0.1", 0), Moved)
    threading.Thread(target=portal.serve_forever, daemon=True).start()
    try:
        found = Portal(f"http://127.0.0.1:{portal.server_port}", TOKEN).series()
        assert found == [{"title": "Podi"}]
    finally:
        portal.shutdown()
