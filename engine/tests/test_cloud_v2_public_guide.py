"""The public study catalogue cannot provide context to generation."""
import pytest
import hashlib
import json
from pathlib import Path
from starlette.testclient import TestClient

from engine.tests.test_cloud_v2_v21_portal import Backing, ORIGIN, Portal, make, student, post


def test_browser_study_notes_match_reader_catalog():
    from VietLawAssist_Cloud_V2.deploy.public_guide import TITLES, LEARNING_SHA

    src = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/frontend/src/views/learning.json"
    blob = src.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(blob).hexdigest() == LEARNING_SHA
    chapters = json.loads(blob)["chapters"]
    assert tuple(c["title"] for c in chapters) == TITLES
    sections = [s for c in chapters for s in c["sections"]]
    assert len(sections) == len({s["id"] for s in sections}) == 185
    assert all(s["study"] and s["example"] for s in sections)


def test_public_guide_is_student_only_and_not_a_chat_source(tmp_path):
    backing = Backing()
    make(tmp_path, backing)
    portal = Portal(tmp_path, ORIGIN, None, None, backing, campus=True, public_guide=True)
    path = "/api/v1/curriculum/"
    with TestClient(portal, base_url=ORIGIN) as c:
        assert c.get(path+"chapters").status_code == 401
        student(c)
        result = c.get(path+"chapters")
        assert "no-store" in result.headers["cache-control"]
        catalog = result.json()
        info = catalog["textbook298"]
        assert info["mode"] == "catalog" and info["source_id"] == "textbook_2023"
        assert info["corpus_sha256"] == "f53711c5a8010fef3656ca2e8c5b3d376dc1e7b893dfb7bf68c61e6e224ffd8a"
        assert info["source_sha256"] == "021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff"
        assert info["chunks"] == info["pending"] == 0
        assert info["pages"] == 298 and info["chapters"] == 7
        assert [ch["chapter_number"] for ch in catalog["chapters"]] == list(range(1, 8))
        assert all(ch["theory_units"] == ch["barem_sections"] == [] for ch in catalog["chapters"])
        assert c.get(path+"chapters?source=textbook_2023").json() == catalog
        assert c.get(path+"search?q=abc&source=textbook_2023").json()["results"] == []
        assert c.get(path+"units/not-public").status_code == 404
        assert c.get("/health").json()["features"]["admin_portal"] is False
        assert c.get("/api/v1/admin/overview").status_code == 403
        reply = post(c, {"stream": True})
        assert reply.status_code == 200 and reply.text.count("[DONE]") == 1
        assert "textbook298" not in reply.text and "textbook_2023" not in reply.text
        assert "textbook298" not in c.get("/api/v1/conversations/1").text


def test_public_guide_rejects_academic_or_legacy_configuration(tmp_path):
    with pytest.raises(ValueError):
        Portal(tmp_path, ORIGIN, None, None, Backing(), public_guide=True)
    with pytest.raises(ValueError):
        Portal(tmp_path, ORIGIN, None, None, Backing(), campus=True,
               public_guide=True, textbook298=object())
