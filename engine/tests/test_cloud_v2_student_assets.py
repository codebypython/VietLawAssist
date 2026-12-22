"""Exercise authenticated asset compression through the real account gateway."""
import gzip

from starlette.testclient import TestClient
from starlette.responses import Response

from VietLawAssist_Cloud_V2.deploy.dashboard import Portal
from VietLawAssist_Cloud_V2.deploy.student_web import StudentWeb
from engine.tests.test_cloud_v2_pilot_dashboard import Backing, CREDS, H, ORIGIN, make

JS = "/assets/index-AbCd1234.js"
CSS = "/assets/LegalMarkdownBody-1234abcd.css"
TEXT = b"/* synthetic bundled asset */\n" * 5000


def test_authenticated_variants_are_identical_and_kept_private(tmp_path):
    db = Backing()
    make(tmp_path, db)
    root = tmp_path / "VietLawAssist_Cloud_V2/frontend/dist"
    (root / "assets").mkdir(exist_ok=True)
    for path in (JS, CSS, "/assets/plain.js", "/assets/index-AbCd1234.woff2"):
        (root / path[1:]).write_bytes(TEXT)
    app = StudentWeb(ORIGIN, b"Home", lambda: Portal(tmp_path, ORIGIN, None, None, db, campus=True))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as c:
        guest = c.get(JS)
        assert guest.status_code == 401 and "content-encoding" not in guest.headers
        assert "no-store" in guest.headers["cache-control"]
        assert c.post("/auth/register", headers=H, data={**CREDS, "confirm": CREDS["password"]}).status_code == 303
        for path in (JS, CSS):
            for encoding in ("gzip", "br, GZip; q=0.8", "*;q=1"):
                with c.stream("GET", path, headers={"Accept-Encoding": encoding}) as r:
                    wire = b"".join(r.iter_raw())
                    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
                    assert "accept-encoding" in r.headers["vary"].lower()
                    assert "private" in r.headers["cache-control"] and "immutable" in r.headers["cache-control"]
                    assert len(wire) == int(r.headers["content-length"]) < len(TEXT)
                    assert gzip.decompress(wire) == TEXT
                    assert not r.headers.get("etag") or r.headers["etag"].startswith("W/")
            for encoding in ("gzip;q=0, identity", "gzip;q=0.000, *", "br", "xgzip2", "gzip;q=oops", "identity;q=1, gzip;q=0.2"):
                r = c.get(path, headers={"Accept-Encoding": encoding})
                assert r.content == TEXT and "content-encoding" not in r.headers
                assert "accept-encoding" in r.headers["vary"].lower()
            head = c.head(path, headers={"Accept-Encoding":"gzip"})
            assert head.status_code == 200 and not head.content
            assert "content-length" not in head.headers or int(head.headers["content-length"]) == len(wire)
            r = c.get(path, headers={"Range":"bytes=0-40", "Accept-Encoding":"gzip"})
            assert r.status_code == 206 and r.content == TEXT[:41] and "content-encoding" not in r.headers
        for path in ("/assets/plain.js", "/assets/index-AbCd1234.woff2", "/api/v1/me", "/solve", "/health"):
            assert "content-encoding" not in c.get(path).headers
        c.cookies.clear()
        assert c.get(JS).status_code == 401


def test_only_eligible_static_responses_can_be_transformed():
    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            await receive()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            return await send({"type": "lifespan.shutdown.complete"})
        media = scope["query_string"].decode()
        h = {"vary": "Origin"}
        if media == "set-cookie":
            h["set-cookie"] = "synthetic=cookie"
            media = "text/javascript"
        if media == "already":
            return await Response(gzip.compress(TEXT), headers={"content-encoding":"gzip"}, media_type="text/javascript")(scope, receive, send)
        return await Response(TEXT, headers=h, media_type=media)(scope, receive, send)
    with TestClient(StudentWeb(ORIGIN, TEXT, lambda: app), base_url=ORIGIN) as c:
        for mime in ("text/event-stream", "application/json", "text/html", "set-cookie"):
            r = c.get(JS + "?" + mime)
            assert r.content == TEXT and "content-encoding" not in r.headers
        assert c.get(JS + "?already").content == TEXT
        r = c.get(JS + "?text/javascript")
        assert r.content == TEXT and r.headers["content-encoding"] == "gzip"
        assert {"origin", "accept-encoding"} <= {k.strip().lower() for k in r.headers["vary"].split(",")}
        assert "content-encoding" not in c.get("/api/v1/chat?text/event-stream").headers
