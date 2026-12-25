"""Publishing to the review portal and importing what comes back, against a
stand-in server that speaks the portal's editor API."""

import json
import socketserver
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


@pytest.mark.parametrize(
    "url",
    [
        "http://portal.example.com",
        "HTTP://portal.example.com",
        "http://192.168.1.5:8080",
        "http://localhost.example.com",
        "http://127.0.0.1.example.com",
        "http://localhost@example.com",
        "http://0.0.0.0:8080",
    ],
)
def test_the_token_is_not_sent_unprotected_over_a_network(url):
    with pytest.raises(PortalError, match="https"):
        Portal(url, TOKEN)


def test_a_portal_on_this_computer_needs_no_https():
    for url in ("http://localhost:8080", "http://127.0.0.1:8080", "http://[::1]:8080"):
        assert Portal(url, TOKEN).url == url


# What something that is not the portal, or a broken one, can answer: the whole of
# it, from the status line on.
def answer(body: bytes, status: str = "200 OK", length: int | None = None) -> bytes:
    size = len(body) if length is None else length
    return f"HTTP/1.1 {status}\r\nContent-Length: {size}\r\n\r\n".encode() + body


ODD_ANSWERS = {
    "nothing": b"",
    "not http": b"220 mail.example.com ESMTP\r\n",
    "half a line": b"HTTP/1.1 20",
    "a cut answer": answer(b'{"video": ', length=500),
    "a page": answer(b"<html>Welcome</html>"),
    "no text": answer(b""),
    "not text": answer(b"\xff\xfe\x00"),
    "too deep": answer(b"[" * 100_000),
    "null": answer(b"null"),
    "a number": answer(b"5"),
    "a text": answer(b'"ok"'),
    "a list of numbers": answer(b"[1, 2]"),
    "a list of odd series": answer(b'[{"title": 5}, {"episodes": 1}]'),
    "odd episodes": answer(b'[{"title": "a", "episodes": [1]}]'),
    "an empty object": answer(b"{}"),
    "an odd video": answer(b'{"video": [], "episodeLink": 5}'),
    "a huge id": answer(
        b'{"video": {"id": 1%s, "uploadUrl": "/u"}, "episodeLink": "/e"}' % (b"0" * 40)
    ),
    "an address elsewhere": answer(
        b'{"video": {"id": 1, "uploadUrl": "https://[x"}, "episodeLink": "/e"}'
    ),
    "an error that is a list": answer(b"[1]", "500 Oh"),
    "an error that is a page": answer(b"<html>", "502 Bad Gateway"),
    "an error with an odd reason": answer(b'{"error": {"a": 1}}', "409 Conflict"),
    "a cut error": answer(b'{"err', "500 Oh", length=500),
    "a redirect to nowhere": b"HTTP/1.1 302 F\r\nLocation: http://[x\r\n\r\n",
}


@pytest.fixture
def odd_portal():
    """A server that answers everything with the bytes in `says`."""

    class Odd(socketserver.StreamRequestHandler):
        def handle(self):
            size = 0
            while (line := self.rfile.readline().strip()) != b"":
                if line.lower().startswith(b"content-length:"):
                    size = int(line.split(b":")[1])
            self.rfile.read(size)
            self.wfile.write(server.says)

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Odd)
    server.daemon_threads = True
    server.says = b""
    server.url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("name", ODD_ANSWERS)
def test_an_odd_answer_is_an_error_or_what_was_asked_for(odd_portal, name):
    odd_portal.says = ODD_ANSWERS[name]
    portal = Portal(odd_portal.url, TOKEN, timeout=5)
    for ask, sound in (
        (portal.series, lambda a: all(s["title"].casefold() is not None for s in a)),
        (lambda: portal.latest_captions(1), lambda a: isinstance(a, dict)),
        (
            lambda: portal.publish("a", "b", "c", "d.mp4", None),
            lambda a: a["video"]["id"] < 2**63 and a["video"]["uploadUrl"][0] == "/",
        ),
    ):
        try:
            answered = ask()
        except PortalError as err:
            assert str(err)
        else:
            assert sound(answered)


@pytest.mark.parametrize("name", ODD_ANSWERS)
def test_no_odd_answer_leaves_the_window_waiting(qtbot, tmp_path, odd_portal, name):
    from PySide6.QtCore import QSettings

    from app.models.project import VideoMetadata
    from app.views.portal_dialog import URL_KEY

    odd_portal.says = ODD_ANSWERS[name]
    QSettings().setValue(URL_KEY, odd_portal.url)
    secret_store.write(secret_store.PORTAL_TOKEN, TOKEN)
    window = MainWindow()
    qtbot.addWidget(window)
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"video")
    window.project.video = VideoMetadata(path=str(video), duration_sec=2.0)
    values = {"series": "s", "episode": "e", "label": "l", "captions": False}
    window.publish_to_portal(
        Portal(odd_portal.url, TOKEN, timeout=5), values | {"video": str(video)}
    )
    qtbot.waitUntil(lambda: "not published" in window.toast.text(), timeout=5000)
    assert window.progress_bar.isHidden()
    assert "Publishing" not in window.status.currentMessage()

    window.toast.hide()
    QSettings().setValue(window._portal_key(), 1)
    window._on_import_from_portal()
    qtbot.waitUntil(
        lambda: "Fetching" not in window.status.currentMessage(), timeout=5000
    )
    window.close()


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
