"""Synthetic only; no licensed text, accounts, network or model."""

from contextlib import closing
import hashlib
import json
import sqlite3
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.textbook298 import (
    Textbook298,
    Unavailable,
    OfflineQwen,
)
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

TEXT = "Quy phạm pháp luật trong tình huống mẫu quy tắc ứng xử chung cho cộng đồng."
ID = "GT298_CH02_P033_L001"


def sha(x):
    return hashlib.sha256(x).hexdigest()


@pytest.fixture
def sample(tmp_path, monkeypatch):
    path = tmp_path / "test.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE edition(source_sha256,title,authors,year,publisher,isbn);
        CREATE TABLE sections(id,title,toc_number,parent,chapter,start_pdf,start_line,end_line);
        CREATE TABLE chapters(chapter,title,pdf_start,pdf_end);
        INSERT INTO chapters VALUES(2,'Lý luận',33,34);
        INSERT INTO sections VALUES('2','Lý luận','2',null,2,33,1,1),
          ('2.1','Quy phạm',null,'2',2,33,2,2), ('2.2','Sự kiện','2.1','2',2,34,2,2);
        CREATE TABLE textbook_chunks(chunk_id,chapter_number,content);
        CREATE VIRTUAL TABLE textbook_fts USING fts5(chunk_id UNINDEXED,chapter_number UNINDEXED,section_title,content,content_norm);
        CREATE TABLE provenance(chunk_id,section,sha256,review);
        CREATE TABLE pages(pdf,printed,jpeg_sha256,width,height);
        CREATE TABLE spans(chunk_id,pdf,printed,first_line,last_line,x0,y0,x1,y1,jpeg_sha256);
        CREATE TABLE lines(pdf,num,sequence_no,clean_text,verified_text,x0,y0,x1,y1);
        CREATE TABLE unit_lines(chunk_id,pdf,num);
        INSERT INTO pages VALUES(33,32,'aa',638,967),(34,33,'bb',640,964);
        """)
        db.execute("INSERT INTO edition VALUES(?,'Minh họa','Tác giả',2023,'Nhà xuất bản','test')", ("f" * 64,))
        for i, piece in enumerate([TEXT, "Dòng thử riêng sau ngắt trang."]):
            db.execute(
                "INSERT INTO lines VALUES(?,1,?,?,null,1,2,3,4)", (33 + i, i, piece)
            )
            db.execute("INSERT INTO unit_lines VALUES(?,?,1)", (ID, 33 + i))
            db.execute(
                "INSERT INTO spans VALUES(?,?,?,1,1,1,2,3,4,?)",
                (ID, 33 + i, 32 + i, "a" * 64),
            )
        data = TEXT + " Dòng thử riêng sau ngắt trang."
        db.execute("INSERT INTO textbook_chunks VALUES(?,2,?)", (ID, data))
        db.execute(
            "INSERT INTO textbook_fts VALUES(?,2,?,?,?)",
            (ID, "Mục thử", data, normalize_for_search(data)),
        )
        db.execute(
            "INSERT INTO provenance VALUES(?,?,?,?)",
            (ID, "2.1", sha(data.encode()), "pending"),
        )
    import VietLawAssist_Cloud_V2.backend.textbook298 as b

    monkeypatch.setattr(b, "DB_SHA", sha(path.read_bytes()))
    monkeypatch.setattr(b, "PDF_SHA", "f" * 64)
    return path


def test_wrong_sha_and_replacement(sample):
    assert Textbook298.open(sample) is None
    store = Textbook298.open(sample, enabled=True)
    sample.write_bytes(b"changed")
    with pytest.raises(Unavailable):
        store.chapters()
    with pytest.raises(Unavailable):
        Textbook298.open(sample, enabled=True)


def test_no_full_text_in_catalog(sample):
    store = Textbook298.open(sample, enabled=True)
    (hit,) = store.search("quy phạm", 1)
    assert not hit["content"] and not hit["is_current_law"] and not hit["page_verified"]
    assert hit["doc_id"] == ID and len(hit["spans"]) == 2
    assert TEXT not in json.dumps(store.chapters(), ensure_ascii=False)
    assert store.search('";*', 5) == []
    assert store.unit("absent") is None


def test_match_and_offsets(sample):
    store = Textbook298.open(sample, enabled=True, mode="offline")
    material = store.select("quy phạm pháp luật")
    assert material and TEXT in material[0][1]
    phrase = "quy tắc ứng xử chung cho cộng đồng"
    reply = "📖 " + phrase + "."
    (item,) = store.citations(reply, material)
    assert item["answer_start"] == 3 and item["answer_end"] == 3 + len(phrase)
    assert [s["pdf"] for s in item["spans"]] == [33]
    assert not store.citations("Đây là diễn giải, không phải nguyên văn.", material)
    assert not store.citations(reply + " " + reply, material)
    assert not store.citations(reply, [])


class Draft:
    def __init__(self):
        self.sent = []

    async def stream_chat(self, *, messages, **kwargs):
        self.sent.append(messages)
        yield {
            "type": "delta",
            "content": "Quy phạm pháp luật đặt ra quy tắc ứng xử chung cho cộng đồng.",
        }
        yield {"type": "finish", "finish_reason": "stop", "done": True}


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    path = tmp_path_factory.mktemp("book298") / "civil.db"
    build_vietlaw_db(path)
    return path


def settings(tmp_path, law):
    return CloudV2Settings(
        corpus_db_path=law,
        sessions_db_path=tmp_path / "s.db",
        load_neural_models=False,
        strict_study_scope=True,
        prefer_verified_civil=True,
        inheritance_follow_up=True,
        model_first=True,
    )


def test_api_and_off_switch(tmp_path, law, sample):
    cfg = settings(tmp_path, law)
    root = "/api/v1/curriculum"
    with TestClient(create_app(settings=cfg, llm_client=Draft())) as c:
        original = c.get(root + "/chapters").json()
        assert "textbook298" not in original
        assert c.get(root + "/chapters?source=textbook_2023").status_code == 404
    store = Textbook298.open(sample, enabled=True)
    with TestClient(
        create_app(settings=cfg, llm_client=Draft(), textbook298=store)
    ) as c:
        assert c.get(root + "/chapters?source=legacy").json() == original
        assert c.get(root + "/chapters").json()["textbook298"]["mode"] == "catalog"
        assert c.get(root + "/units/" + ID).json()["doc_id"] == ID
        assert c.get(root + "/units/missing").status_code == 404
        assert (
            c.get(
                root + "/search", params=dict(q="quy phạm", source="textbook_2023")
            ).json()["total"]
            == 1
        )
        sample.write_bytes(b"broken")
        assert c.get(root + "/chapters").status_code == 503


def test_no_network_client_for_offline(tmp_path, law, sample):
    store = Textbook298.open(sample, enabled=True, mode="offline")
    with pytest.raises(ValueError):
        create_app(
            settings=settings(tmp_path, law), llm_client=Draft(), textbook298=store
        )
    with pytest.raises(ValueError):
        OfflineQwen("https://example.invalid/v1", model="Qwen")


def test_offline_injection_only_user_and_sanitized_history(
    tmp_path, law, sample, monkeypatch
):
    store = Textbook298.open(sample, enabled=True, mode="offline")
    worker = OfflineQwen("http://127.0.0.1:56001/v1", model="Qwen")
    fake = Draft()
    monkeypatch.setattr(worker, "stream_chat", fake.stream_chat)
    with TestClient(
        create_app(
            settings=settings(tmp_path, law), llm_client=worker, textbook298=store
        )
    ) as c:
        result = c.post(
            "/api/v1/chat",
            json=dict(
                query="Quy phạm pháp luật là gì?", session_id="book", stream=True
            ),
        )
        assert result.status_code == 200 and result.text.count("[DONE]") == 1
        assert (
            fake.sent
            and TEXT in fake.sent[0][-1]["content"]
            and TEXT not in fake.sent[0][0]["content"]
        )
        assert TEXT not in result.text
        data = [
            json.loads(row[6:])
            for row in result.text.splitlines()
            if row.startswith("data: {")
        ]
        trace = data[-1]["data"]["final_provenance"]["textbook298"]
        assert trace["prompted"] and trace["hits"][0]["doc_id"] == ID
        assert trace["hits"][0]["prompt_sha256"] == sha(
            json.loads(fake.sent[0][-1]["content"])["hoc_lieu_298"][0]["text"].encode()
        )
        assert not trace["citations"] or not trace["citations"][0]["page_verified"]
        stored = json.dumps(
            c.app.state.session_store.get_recent_turns("book"),
            ensure_ascii=False,
            default=str,
        )
        assert TEXT not in stored and "textbook298" in stored


def test_remove_copied_passage_and_unverified_page(sample):
    store = Textbook298.open(sample, enabled=True, mode="offline")
    rows = store.select("quy phạm pháp luật")
    assert store.copies_reference(TEXT, rows)
    assert store.copies_reference("Theo giáo trình trang 299, kết luận này đúng.", rows)
    assert not store.copies_reference(
        "Trường hợp cụ thể cần đối chiếu văn bản áp dụng.", rows
    )


def test_no_expiry_widening_and_admin_opt_in(sample, tmp_path):
    from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
    from VietLawAssist_Cloud_V2.deploy.campus_data import ConversationRepository

    dbpath = tmp_path / "history.sqlite"
    s = SessionStore(dbpath)
    try:
        r = ConversationRepository(dbpath)
        r.initialize()
        store = Textbook298.open(sample, enabled=True, mode="offline")
        material = store.select("quy phạm pháp luật")
        evidence = store.trace(material, "Ví dụ về quy tắc ứng xử chung cho cộng đồng.")
        assert len(evidence["citations"]) == 1
        for share in (False, True):
            sid = "request" + str(share)
            s.append_turn(sid, "user", "Tình huống " + str(share))
            t = s.append_turn(
                sid,
                "assistant",
                "Kết quả minh họa",
                provenance={"textbook298": evidence, "other": "private"},
            )
            r.report(t, "Đánh giá " + str(share), share)
            record = next(x for x in r.items() if x["session_id"] == sid)
            (turn,) = r.read(record["id"])["turns"]
            assert (
                turn["provenance"]["textbook298"]
                == turn["telemetry"]["final_provenance"]["textbook298"]
                == evidence
            )
        (item,) = r.shared(1)
        assert item["textbook298"] == evidence and item["message"] == "Đánh giá True"
        assert not any(
            key in item for key in ["provenance_json", "session_id", "other"]
        )
        assert TEXT not in json.dumps(item, ensure_ascii=False)
        r.remove("requestTrue")
        assert r.shared(1) == []
    finally:
        s.close()


def test_section_tree_real_page_extents_and_image_geometry(sample):
    store = Textbook298.open(sample, enabled=True)
    catalog = store.chapters()
    info = catalog["textbook298"]
    assert info["dimensions"] == {"33": [638, 967], "34": [640, 964]}
    assert info["edition"]["authors"] == "Tác giả"
    assert "dimensions" not in store.info
    chapter = catalog["chapters"][1]
    assert chapter["chapter_title"] == "Lý luận"
    root, item, sibling = chapter["sections"]
    assert root["parent"] is None and root["end_pdf"] == 34
    assert item == dict(id="2.1", title="Quy phạm", toc_number="", parent="2",
                        start_pdf=33, end_pdf=34)
    assert sibling["start_pdf"] == sibling["end_pdf"] == 34
    assert sibling["toc_number"] == "2.1" and sibling["id"] == "2.2"
    for hit in [store.unit(ID),store.search("quy phạm",1)[0],chapter["theory_units"][0]]:
        assert hit["section"] == item["id"] and hit["section_title"] == item["title"]
        assert not hit["content"]


def test_rank_definition_over_incidental_mention():
    from VietLawAssist_Cloud_V2.backend.textbook298 import _score
    base = dict(section_title="2.1 Các khái niệm", fts_score=-10.0)
    a = dict(base,content="Sự kiện pháp lý là một tình tiết dẫn đến hệ quả.")
    b = dict(base,content="Ví dụ vừa nêu có đề cập sự kiện pháp lý.")
    assert _score(a, " su kien phap ly ", set()) > _score(b, " su kien phap ly ", set())


def test_dont_cite_partial_word_or_short_verbatim(sample):
    store = Textbook298.open(sample, enabled=True,mode="offline")
    rows = store.select("quy phạm pháp luật")
    assert not store.citations("quy tắc ứng xử chung cho cộ", rows)
    assert store.copies_reference(rows[0][1][:60], [(rows[0][0],rows[0][1][:60])])
