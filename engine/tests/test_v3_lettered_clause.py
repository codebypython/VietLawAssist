"""Lettered legal clauses must bind to their own text and dated edition."""
from datetime import date
from pathlib import Path
import os

import pytest
from fastapi.testclient import TestClient

from engine.tests.test_v3_chat import Worker, body, db
from VietLawAssist_Cloud_V2.backend import evidence_packing
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.requested_clause import requested_clause_issue
from VietLawAssist_Cloud_V2.backend.source_provenance import _verbatim_excerpt
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


CASES = (
    ("PCTN2018", 8, "3a", "2026-12-14", "Luật Phòng, chống tham nhũng 2018"),
    ("VBQPPL2015", 4, "8a", "2021-03-01", "Luật Ban hành văn bản quy phạm pháp luật 2015"),
)


@pytest.mark.parametrize("law,number,clause,day,name", CASES)
def test_parser_preserves_suffix_and_adjacent_integer(law, number, clause, day, name):
    request = f"Trích khoản {clause[:-1]} và {clause.upper()} Điều {number} {name}."
    refs = parse_legal_query(request).citations
    assert [(r.law_code, r.article_number, r.clause_number) for r in refs] == [
        (law, number, int(clause[:-1])), (law, number, clause),
    ]
    postnominal = parse_legal_query(f"Điều {number} khoản {clause} {name}").citations
    assert postnominal[0].clause_number == clause


def test_dotted_clause_numbers_have_independent_excerpt_boundaries():
    content = "3. Nội dung khoản ba.\n3a. Nội dung được bổ sung.\n4. Nội dung khoản bốn."
    assert _verbatim_excerpt(content, 3, None) == "3. Nội dung khoản ba."
    assert _verbatim_excerpt(content, "3a", None) == "3a. Nội dung được bổ sung."
    assert _verbatim_excerpt(content, "3b", None) == ""


@pytest.fixture
def dated_server(db, tmp_path, monkeypatch):
    path = os.environ.get("VLA_LETTERED_LEGAL_DB")
    if not path:
        pytest.skip("VLA_LETTERED_LEGAL_DB must identify the verified dated corpus")
    path = Path(path)
    assert path.is_file()

    class Tokens:
        all_special_tokens = ()

        def encode(self, text, **kwargs):
            return text.split()

        def apply_chat_template(self, messages, **kwargs):
            return " ".join(m["content"] for m in messages).split()

    monkeypatch.setattr(evidence_packing, "load_qwen_tokenizer", lambda *args, **options: Tokens())
    cfg = CloudV2Settings(corpus_db_path=db, sessions_db_path=tmp_path / "state.db", v3_enabled=True,
                          v3_tokenizer_path=tmp_path, v3_legal_db=path)
    worker = Worker()
    with TestClient(create_app(settings=cfg, llm_client=worker)) as client:
        yield client, worker


@pytest.mark.parametrize("law,number,clause,day,name", CASES)
def test_dated_clauses_work_through_retrieval_api_and_composition(dated_server, monkeypatch, law, number, clause, day, name):
    client, worker = dated_server
    rag = client.app.state.unified_rag
    day_obj = date.fromisoformat(day)
    key = f"{law}_D{number}"
    exact = rag.legal.lookup(key, day_obj, clause=clause)
    neighbor = rag.legal.lookup(key, day_obj, clause=clause[:-1])
    assert exact["unit_content"] != neighbor["unit_content"]
    question = f"Trích nguyên văn khoản {clause} Điều {number} {name}."
    bundle = rag.retrieve(question, as_of=day_obj)
    assert not bundle.abstain.should_abstain
    refs = bundle.telemetry["resolved_explicit_refs"]
    assert [(r["doc_id"], r["clause_number"]) for r in refs] == [(key, clause)]
    request = dict(law_code=law, article_number=number, clause_number=clause, as_of=day)
    lookup = client.get("/api/v1/corpus/lookup", params=request)
    assert lookup.status_code == 200, lookup.text
    assert lookup.json()["content"] == exact["unit_content"]
    assert lookup.json()["clause_number"] == clause
    assert lookup.json()["edition_id"] == exact["edition_id"]
    assert requested_clause_issue(
        f"Điều {number} khoản {clause} {name} quy định gì?", bundle.evidence,
        [{"verified": True, "law_code": law, "article_number": number, "clause_number": int(clause[:-1])}],
    )
    assert client.get("/api/v1/corpus/lookup", params=request | {"clause_number": "99z"}).status_code == 404
    sibling = client.get("/api/v1/corpus/lookup", params=request | {"clause_number": clause[:-1]})
    assert sibling.status_code == 200 and sibling.json()["content"] == neighbor["unit_content"]
    if law == "VBQPPL2015":
        assert client.get("/api/v1/corpus/lookup", params=request | {"as_of": "2026-12-14"}).status_code == 404
    else:
        monkeypatch.setattr("VietLawAssist_Cloud_V2.backend.app.vietnam_today", lambda: date(2026, 12, 15))
        implicit = client.get("/api/v1/corpus/lookup", params={k: v for k, v in request.items() if k != "as_of"})
        assert implicit.status_code == 200 and implicit.json()["as_of"] == "2026-12-15"
        assert implicit.json()["content"] == exact["unit_content"]
        explicit = client.get("/api/v1/corpus/lookup", params=request | {"as_of": "2026-12-15"})
        assert explicit.status_code == 200 and explicit.json() == implicit.json()
        assert explicit.json()["legal_checked_through"] == "2026-12-14"
        point_unit = rag.legal.lookup(key, day_obj, clause="2", point="đ")
        point = client.get("/api/v1/corpus/lookup", params={
            "law_code": law, "article_number": number, "clause_number": 2, "point": "Đ",
        })
        assert point.status_code == 200 and point.json()["as_of"] == "2026-12-15"
        assert point.json()["point"] == "đ" and point.json()["content"] == point_unit["unit_content"]

    prefix = f"Theo khoản {clause} Điều {number} {name}"
    worker.drafts = [f"{prefix}: “{neighbor['unit_content']}”", f"{prefix}: “{exact['unit_content']}”"]
    response = client.post("/api/v1/chat", json=body(question, as_of=day))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["telemetry"]["answer_source"] == "llm_repaired", result
    assert exact["unit_content"] in result["answer"] and neighbor["unit_content"] not in result["answer"]
    assert len(worker.calls) == 2
    citations = result["telemetry"]["guardrail"]["citations"]
    assert [(ref["article_id"], ref["clause_number"], ref["verified"]) for ref in citations] == [
        (key, clause, True),
    ]
    links = result["provenance"]["claim_links"]
    assert any(link["source_id"] == key and link["clause_number"] == clause
               and link["quote"] in exact["unit_content"] for link in links)
