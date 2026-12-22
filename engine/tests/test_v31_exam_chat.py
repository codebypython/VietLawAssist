import json
from uuid import uuid4

from engine.tests.test_v3_chat import server, db, body, QUESTION, GOOD_DRAFT


def test_two_sections_use_one_claim_one_history_pair_and_replay(server):
    client, worker = server
    worker.drafts = [GOOD_DRAFT] * 4
    text = f"Câu 1: {QUESTION}\nCâu 2. A 13 tuổi thực hiện tội giết người. A có phải chịu TNHS không?"
    req = body(text, as_of="2026-12-14", session_id=str(uuid4()))
    response = client.post("/api/v1/chat", json=req)
    assert response.status_code == 200
    record = response.json()
    answer = record["answer"]
    assert "## Câu 1\n" in answer and "## Câu 2\n" in answer
    assert [part["label"] for part in record["provenance"]["exam"]["parts"]] == ["Câu 1", "Câu 2"]
    assert record["provenance"]["exam"]["parts"][1]["mode"] == "CRIMINAL_AGE"
    assert "## Câu 1" not in str(worker.calls) and worker.calls
    assert "13 tuổi" not in str(worker.calls[0])
    count = len(worker.calls)
    assert client.post("/api/v1/chat", json=req).json() == record
    assert len(worker.calls) == count
    turns = client.app.state.session_store.get_session_turns(req["session_id"])
    assert [t["content"] for t in turns] == [text, answer]
    assert json.loads(turns[-1]["provenance_json"])["exam"] == record["provenance"]["exam"]


def test_stream_partial_exam_preserves_answered_section_and_omits_failed_drafts(server):
    client, worker = server
    worker.drafts = [GOOD_DRAFT] * 4
    query = f"Câu 1: {QUESTION}\nCâu 2: Hãy cho biết thời tiết hôm nay?"
    result = client.post("/api/v1/chat", json={**body(query), "stream": True})
    assert result.text.count("[DONE]") == 1
    events = [json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: {")]
    provenance, = [e["data"] for e in events if e["type"] == "provenance"]
    assert not provenance["exam"]["complete"]
    assert provenance["exam"]["parts"][1]["status"] != "answer"
    assert len([e for e in events if e["type"] == "answer"]) == 1
    assert any("Câu 2" in e["data"]["message"] for e in events if e["type"] == "progress")
    assert all("thời tiết" not in str(prompt) for prompt in worker.calls)


def test_too_many_parts_do_not_launch_inference(server):
    client, worker = server
    req = body("\n".join(f"Câu {n}: Khái niệm pháp luật là gì?" for n in range(1, 34)))
    reply = client.post("/api/v1/chat", json=req)
    assert reply.status_code == 422 and not worker.calls


def test_solver_result_is_withheld_when_legal_editions_are_missing(server):
    from pathlib import Path
    client, worker = server
    dev = Path(__file__).parents[2] / "research/v3/unified/exam_dev_data/cases.jsonl"
    query = json.loads(dev.read_text(encoding="utf-8").splitlines()[0])["question"]
    result = client.post("/api/v1/chat", json=body(query)).json()
    assert not worker.calls
    assert result["provenance"]["answer_source"] == "retrieval_abstain"
    assert not result["provenance"]["exam"]["complete"]
    assert "numeric" not in result["provenance"]["exam"]
    assert "1,400,000,000" not in result["answer"]


def test_isolated_error_does_not_drop_valid_sibling_or_publish_internal_details(server, monkeypatch):
    client, worker = server
    worker.drafts = [GOOD_DRAFT] * 4
    rag = client.app.state.unified_rag
    original = rag.resolve_as_of

    def fail_middle(query, *args, **kwargs):
        if "nghĩa vụ" in query:
            raise ConnectionError("private detail")
        return original(query, *args, **kwargs)

    monkeypatch.setattr(rag, "resolve_as_of", fail_middle)
    text = f"Câu 1: {QUESTION}\nCâu 2. Giải thích nghĩa vụ theo hợp đồng.\nCâu 3. {QUESTION}"
    req = body(text)
    response = client.post("/api/v1/chat", json=req)
    assert response.status_code == 200
    record = response.json()
    assert [p["status"] for p in record["provenance"]["exam"]["parts"]] == ["answer", "error", "answer"]
    assert "private detail" not in response.text and record["answer"].count(GOOD_DRAFT) == 2
    assert record["telemetry"]["outcome"] == "partial"
    assert client.post("/api/v1/chat", json=req).json() == record


def test_one_monotonic_clock_in_mixed_exam_and_no_duplicate_counters(server):
    client, worker = server
    worker.drafts = [GOOD_DRAFT] * 4
    text = f"Câu 1: {QUESTION}\nCâu 2. A 13 tuổi thực hiện tội giết người. A có phải chịu TNHS không?"
    response = client.post("/api/v1/chat", json={**body(text), "stream": True})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
    clock = [e["data"]["elapsed_ms"] for e in events if e["type"] == "progress"]
    assert clock == sorted(clock)
    telemetry, = [e["data"] for e in events if e["type"] == "telemetry"]
    assert telemetry["mode"] == telemetry["interpretation"]["mode"] == "FREE_CHAT"
    assert sum(telemetry["stage_timings_ms"].values()) <= telemetry["total_ms"] + 0.1
    assert len({item["label"] for item in telemetry["interpretation"]["demands"]}) == 2


def test_real_edition_estate_api_includes_verified_totals_and_dated_sources(tmp_path):
    import os
    from pathlib import Path
    import pytest
    from fastapi.testclient import TestClient
    from VietLawAssist_Cloud_V2.backend.app import create_app
    from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
    from engine.tests.test_v31_estate_writer import Worker, _valid, _question

    db_path = os.getenv("VLA_V31_ESTATE_LEGAL_DB")
    digest = os.getenv("VLA_V31_ESTATE_LEGAL_SHA256")
    if not (db_path and digest):
        pytest.skip("Requires the pinned additive family-law candidate")
    home = Path(os.environ.get("VLA_V3_DATA_HOME") or Path.home() / ".codex/vietlaw-v3")
    worker = Worker(_valid)
    cfg = CloudV2Settings(
        sessions_db_path=tmp_path / "state.db", v3_enabled=True,
        v3_tokenizer_path=home / "03-knowledge/locks/tokenizer-cpu/assets",
        v3_academic_db=home / "unified/academic/academic.sqlite",
        v3_academic_sha256="ee35c6323fb90d652e8acfe04552df99bb7ab8cd62173e72754f261ed2d4b09b",
        v3_legal_db=Path(db_path), v3_legal_sha256=digest,
    )
    with TestClient(create_app(settings=cfg, llm_client=worker)) as client:
        req = body(_question())
        response = client.post("/api/v1/chat", json=req)
        assert response.status_code == 200
        result = response.json()
        prov = result["provenance"]
        exam = prov["exam"]
        assert exam["complete"] and exam["numeric"]["net_estate_vnd"] == 1_200_000_000
        assert [s["property_totals_vnd"]["B"] for s in exam["numeric"]["scenarios"]] == [1_400_000_000, 1_500_000_000]
        assert prov["as_of"] == "2025-03-01" and prov["as_of_until"] == "2025-03-31"
        assert [part["label"] for part in exam["parts"]] == ["Ý a", "Ý b", "Ý c"]
        assert all("## " + p["label"] + "\n" in result["answer"] for p in exam["parts"])
        source_ids = {hit["doc_id"] for hit in prov["statutory_hits"]}
        assert len(prov["statutory_hits"]) == len(source_ids) == 19
        assert {"BLDS2015_D21", "BLDS2015_D643", "BLDS2015_D688", "BLDS2015_D689"} <= source_ids
        assert source_ids == set(prov["verified_parts"]["source_ids"])
        opening = exam["preamble_sources"]
        assert opening["as_of"] == "2025-03-01" and opening["as_of_until"] == "2025-03-31"
        assert set(opening["source_ids"]) == {
            "BLDS2015_D611", "BLDS2015_D612", "BLDS2015_D688", "BLDS2015_D689",
            "HNGD2014_D33", "HNGD2014_D43", "HNGD2014_D66",
        }
        assert all("BLDS2015_D688" not in part["source_ids"] for part in exam["parts"])
        assert "Bước 4. Phân chia theo pháp luật" in result["answer"].split("## Ý b")[1]
        assert "thế vị trong phép tính suất giả định" in result["answer"].split("## Ý b")[0]
        assert {"BLDS2015_D21", "BLDS2015_D643"} <= set(exam["parts"][0]["source_ids"])
        assert "BLDS2015_D643" not in exam["parts"][1]["source_ids"]
        assert result["telemetry"]["exam_components"][0]["evidence_tokens"] <= 3072
        for hit in prov["statutory_hits"]:
            assert hit["as_of"] == prov["as_of"]
            law, article = hit["doc_id"].split("_D")
            params = dict(as_of=hit["as_of"], law_code=law, article_number=article)
            if hit["doc_id"] == "HNGD2014_D66":
                params.update(clause_number=2)
            elif hit["doc_id"] in {"BLDS2015_D21", "BLDS2015_D643"}:
                params.update(clause_number=1)
            source = client.get("/api/v1/corpus/lookup", params=params)
            assert source.status_code == 200 and source.json()["article_id"] == hit["doc_id"]
        assert prov["answer_source"] == "symbolic" and prov["model_attempted"] and not prov["model_authored"]
        assert result["telemetry"]["exam_components"][0]["usage_receipts"] == 1
        assert "BLDS2015_D644" in exam["parts"][0]["source_ids"]
        assert "BLDS2015_D644" not in exam["parts"][1]["source_ids"]
        assert client.post("/api/v1/chat", json=req).json() == result
        assert len(worker.calls) == 1
