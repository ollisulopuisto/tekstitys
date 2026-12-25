"""Nothing one person does ends up in another's video or over another's text."""

import asyncio
import json
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from capslap_portal import app as portal
from capslap_portal import db
from test_portal import ADMIN, AUTH, CAPTIONS, publish


@pytest.fixture
def app(tmp_path):
    return portal.create_app(portal.Settings(data_dir=tmp_path, admin_token=ADMIN))


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def ids(out):
    return {
        "token": out["seriesLink"].split("/")[-1],
        "episode": int(out["episodeLink"].split("/")[-1]),
        "video": out["video"]["id"],
    }


# ── Ids and files ────────────────────────────────────────────────────────────


def test_no_table_gives_an_id_twice(tmp_path):
    """The next video took the id, and so the file, of one just deleted."""
    path = tmp_path / "portal.sqlite3"
    conn = db.connect(path)
    db.migrate(conn)
    tables = [
        name
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if any(
            column["name"] == "id" and column["pk"]
            for column in conn.execute(f"PRAGMA table_info({name})")
        )
    ]
    assert {"series", "episodes", "videos", "captions", "feedback"} <= set(tables)
    conn.execute("PRAGMA foreign_keys = OFF")
    for table in tables:
        needed = {
            column["name"]: "1"
            for column in conn.execute(f"PRAGMA table_info({table})")
            if column["notnull"] and column["dflt_value"] is None
        }
        needed.pop("id", None)
        insert = (
            f"INSERT INTO {table} ({', '.join(needed)}) "
            f"VALUES ({', '.join(needed.values())})"
        )
        first = conn.execute(insert).lastrowid
        conn.execute(f"DELETE FROM {table}")
        assert conn.execute(insert).lastrowid > first, table


OLD_SCHEMA = """
CREATE TABLE series (id INTEGER PRIMARY KEY, title TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE, created_at REAL NOT NULL);
CREATE TABLE episodes (id INTEGER PRIMARY KEY,
    series_id INTEGER NOT NULL REFERENCES series(id) ON DELETE CASCADE,
    title TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE videos (id INTEGER PRIMARY KEY,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    label TEXT NOT NULL, filename TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
    uploaded INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
CREATE TABLE captions (id INTEGER PRIMARY KEY,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    source TEXT NOT NULL, author TEXT NOT NULL DEFAULT '', body TEXT NOT NULL,
    created_at REAL NOT NULL);
CREATE TABLE posts (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    platform TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '', updated_by TEXT NOT NULL DEFAULT '',
    updated_at REAL, approved_by TEXT, approved_at REAL,
    PRIMARY KEY (video_id, platform));
CREATE TABLE feedback (id INTEGER PRIMARY KEY,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    video_id INTEGER REFERENCES videos(id) ON DELETE CASCADE, at_ms INTEGER,
    author TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, created_at REAL NOT NULL);
INSERT INTO series VALUES (3, 'Sarja', 'secret-token', 1.5);
INSERT INTO episodes VALUES (5, 3, 'Jakso', 2.5);
INSERT INTO videos VALUES (7, 5, '9:16', 'a.mp4', 4, 1, 3.5);
INSERT INTO captions VALUES (9, 7, 'editor', '', '{"segments": []}', 4.5);
INSERT INTO posts VALUES (7, 'x', '', 'Moi', 'Olli', 5.5, 'Maija', 6.5);
INSERT INTO feedback VALUES (11, 5, 7, 100, 'Maija', 'Hyvä', 7.5);
"""


def test_an_older_portal_keeps_all_it_has_and_stops_reusing_ids(tmp_path):
    old = sqlite3.connect(tmp_path / "portal.sqlite3")
    old.executescript(OLD_SCHEMA)
    names = ("series", "episodes", "videos", "captions", "posts", "feedback")
    before = {n: old.execute(f"SELECT * FROM {n}").fetchall() for n in names}
    old.close()
    (tmp_path / "videos").mkdir()
    (tmp_path / "videos/7.mp4").write_bytes(b"film")
    for _ in range(2):  # starting again changes nothing more
        app = portal.create_app(portal.Settings(data_dir=tmp_path, admin_token=ADMIN))
        now = sqlite3.connect(tmp_path / "portal.sqlite3")
        for name in names:
            rows = now.execute(f"SELECT * FROM {name}").fetchall()
            assert [r[: len(before[name][0])] for r in rows] == before[name], name
        assert now.execute("PRAGMA foreign_key_check").fetchall() == []
        now.close()
    with TestClient(app) as client:
        (video,) = client.get("/api/s/secret-token/episodes/5").json()["videos"]
        assert client.get(video["fileUrl"]).content == b"film"
        assert client.delete("/api/admin/series/3", headers=AUTH).status_code == 200
        assert not list((tmp_path / "videos").iterdir())
        new = ids(publish(client))
        assert new["video"] > 7 and new["episode"] > 5
    left = sqlite3.connect(tmp_path / "portal.sqlite3")
    for name in ("captions", "posts", "feedback"):  # deleting still reaches these
        assert left.execute(
            f"SELECT COUNT(*) FROM {name} WHERE rowid IN (9, 11)"
        ).fetchone() == (0,), name


async def ask(app, method, path, chunks=None):
    """One request as a server hands it to the app: its body arrives in parts, with
    other requests in between. (TestClient sends all of it at once.)"""
    status = []

    async def parts():
        async for chunk in chunks or nothing():
            yield {"type": "http.request", "body": chunk, "more_body": True}
        yield {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()

    async def nothing():
        return
        yield

    async def send(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])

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
        "headers": [(b"authorization", AUTH["Authorization"].encode())],
        "client": ("203.0.113.9", 1),
        "server": ("portal", 80),
    }
    await app(scope, anext_of(parts()), send)
    return status[0]


def anext_of(stream):
    async def receive():
        return await anext(stream)

    return receive


@pytest.mark.parametrize("what", ["videos", "episodes", "series"])
def test_a_video_deleted_during_its_upload_leaves_no_file(app, client, tmp_path, what):
    out = publish(client)
    number = {
        "videos": out["video"]["id"],
        "episodes": ids(out)["episode"],
        "series": client.get("/api/admin/series", headers=AUTH).json()[0]["id"],
    }[what]

    async def body():
        yield b"a" * 1000
        assert await ask(app, "DELETE", f"/api/admin/{what}/{number}") == 200
        yield b"b" * 1000

    upload = ask(app, "PUT", out["video"]["uploadUrl"], body())
    assert asyncio.run(upload) == 404
    assert list((tmp_path / "videos").iterdir()) == []


def test_two_uploads_to_one_video_do_not_mix(app, client, tmp_path):
    url, size = publish(client)["video"]["uploadUrl"], 100_000

    async def both():
        half_way = asyncio.Barrier(2)

        async def body(letter):
            for _ in range(4):
                yield letter * size
                await half_way.wait()

        return await asyncio.gather(
            *(ask(app, "PUT", url, body(letter)) for letter in (b"a", b"b"))
        )

    assert asyncio.run(asyncio.wait_for(both(), 20)) == [200, 200]
    (file,) = (tmp_path / "videos").iterdir()
    assert file.read_bytes() in (b"a" * 4 * size, b"b" * 4 * size)


def test_what_a_broken_upload_left_goes_when_the_portal_starts(tmp_path):
    videos = tmp_path / "videos"
    videos.mkdir()
    (videos / "4.part").write_bytes(b"half")
    (videos / "4.0f3a.part").write_bytes(b"half")
    (videos / "4.mp4").write_bytes(b"whole")
    portal.create_app(portal.Settings(data_dir=tmp_path, admin_token=ADMIN))
    assert [p.name for p in videos.iterdir()] == ["4.mp4"]


# ── Texts and approvals ──────────────────────────────────────────────────────


def sides(client):
    """The same text from both sides: (url of the post, headers)."""
    at = ids(publish(client))
    return at, [
        (f"/api/s/{at['token']}/videos/{at['video']}/posts/x", {}),
        (f"/api/admin/videos/{at['video']}/posts/x", AUTH),
    ]


def test_a_text_changed_meanwhile_is_not_overwritten_or_approved(client):
    at, urls = sides(client)
    shown = None
    for number, (url, headers) in enumerate(urls * 2):
        mine = {"body": f"text {number}", "basedOn": shown}
        saved = client.put(url, headers=headers, json=mine)
        assert saved.status_code == 200, saved.text
        # Someone else's page still shows what was there before.
        for other, key in urls:
            late = client.put(other, headers=key, json={"body": "old", "basedOn": 1.5})
            none = client.put(other, headers=key, json={"body": "old"})
            for r in (late, none):
                assert r.status_code == 412
                assert r.json()["post"] == saved.json()
            for based in ({"basedOn": 1.5}, {"basedOn": shown}, {}):
                r = client.post(
                    f"{other}/approval", headers=key, json={"approved": True} | based
                )
                assert r.status_code == 412, based
                assert r.json()["post"]["body"] == f"text {number}"
                assert r.json()["post"]["approvedAt"] is None
        shown = saved.json()["updatedAt"]
        ok = client.post(
            f"{url}/approval",
            headers=headers,
            json={"approved": True, "author": "M", "basedOn": shown},
        )
        assert ok.status_code == 200 and ok.json()["approvedBy"] == "M"


def test_saving_the_same_text_again_is_no_conflict(client):
    """A page whose answer got lost sends it again."""
    _, ((url, _), _) = sides(client)
    first = client.put(url, json={"body": "a"}).json()
    assert client.put(url, json={"body": "a"}).json() == first


def test_first_texts_saved_at_the_same_time_are_one_and_a_refusal(app, client):
    at, _ = sides(client)
    for platform in portal.PLATFORMS:
        url = f"/api/s/{at['token']}/videos/{at['video']}/posts/{platform}"
        start, codes = threading.Barrier(6, timeout=20), []

        def save(number, url=url, start=start, codes=codes):
            start.wait()
            codes.append(client.put(url, json={"body": f"{number}"}).status_code)

        threads = [threading.Thread(target=save, args=(n,)) for n in range(6)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        assert sorted(codes) == [200] + [412] * 5


# ── Captions ─────────────────────────────────────────────────────────────────


def captions(text):
    data = json.loads(json.dumps(CAPTIONS))
    data["segments"][0]["text"] = text
    return json.dumps(data)


def test_a_review_of_captions_that_changed_meanwhile_is_refused(client):
    at = ids(publish(client))
    base = f"/api/s/{at['token']}/videos/{at['video']}"
    opened = client.get(f"{base}/captions").headers["captions-version"]
    new = client.put(
        f"/api/admin/videos/{at['video']}/captions",
        headers=AUTH,
        content=captions("the editor's new text"),
    )
    assert new.status_code == 200
    for version in ({"captions-version": opened}, {"captions-version": "x"}, {}):
        r = client.post(f"{base}/review", headers=version, content=captions("old"))
        assert r.status_code == 412, version
    now = client.get(f"{base}/captions")
    assert now.json()["segments"][0]["text"] == "the editor's new text"

    # The page can go on from its own review and send it again.
    version = now.headers["captions-version"]
    for text in ("first", "second"):
        r = client.post(
            f"{base}/review",
            headers={"captions-version": version},
            content=captions(text),
        )
        assert r.status_code == 200, r.text
        version = r.headers["captions-version"]
    assert client.get(f"{base}/captions").json()["segments"][0]["text"] == "second"


# ── Publishing ───────────────────────────────────────────────────────────────


def test_a_publish_that_fails_leaves_nothing(client):
    r = client.post(
        "/api/admin/publish",
        headers=AUTH,
        json={"series": "S", "episode": "E", "label": "L", "captions": {"a": 1}},
    )
    assert r.status_code == 422
    assert client.get("/api/admin/series", headers=AUTH).json() == []


def test_publishing_at_the_same_time_makes_one_series_and_episode(client):
    start = threading.Barrier(6, timeout=20)

    def send():
        start.wait()
        publish(client)

    threads = [threading.Thread(target=send) for _ in range(6)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    (series,) = client.get("/api/admin/series", headers=AUTH).json()
    (episode,) = series["episodes"]
    assert episode["videos"] == 6
