"""Stage 2 tests: AUTO routing >=98%, quick_summary, claim_links (article+textbook), why_true_false, and what-if."""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.source_provenance import build_quick_summary, claim_links
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


_CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"


def test_auto_routing_meets_98_percent_on_frozen_sets() -> None:
    for fname in ("blind_eval_40.json", "holdout_v2.json"):
        items = json.loads((_CONTRACTS / fname).read_text(encoding="utf-8"))["items"]
        matched = sum(
            detect_archetype_mode(item["question"], "AUTO").value == item["mode"]
            for item in items
        )
        assert matched / len(items) >= 0.98, f"{fname}: {matched}/{len(items)}"


def test_claim_links_supports_articles_and_textbook_without_as_of() -> None:
    docs = [
        RetrievedDoc(
            doc_id="BLDS2015_D651",
            doc_type="article",
            law_code="BLDS2015",
            law_name="Bộ luật Dân sự 2015",
            article_number=651,
            title="Điều 651. Người thừa kế theo pháp luật",
            content="1. Những người thừa kế theo pháp luật được quy định theo thứ tự sau đây:\na) Hàng thừa kế thứ nhất gồm: vợ, chồng, cha đẻ, mẹ đẻ, cha nuôi, mẹ nuôi, con đẻ, con nuôi của người chết.",
        ),
        RetrievedDoc(
            doc_id="TB_CH05_VPPL",
            doc_type="textbook",
            law_code="TEXTBOOK",
            law_name="Giáo trình Pháp luật Đại cương",
            article_number=None,
            title="Cấu thành vi phạm pháp luật: Lý trí và Ý chí",
            content="Mặt chủ quan của vi phạm pháp luật bao gồm yếu tố lỗi (cố ý hoặc vô ý), trong đó phải phân tích rõ hai yếu tố là lý trí và ý chí của chủ thể thực hiện hành vi.",
        ),
    ]
    citations = [{"article_id": "BLDS2015_D651", "clause_number": 1, "verified": True}]
    answer = (
        "Theo khoản 1 Điều 651 BLDS 2015, hàng thừa kế thứ nhất gồm vợ, chồng, cha đẻ, mẹ đẻ, con đẻ.\n"
        "Mặt chủ quan của vi phạm pháp luật cần phân tích rõ hai yếu tố lý trí và ý chí của chủ thể thực hiện hành vi."
    )
    links = claim_links(answer, citations, docs)
    source_types = {link.get("source_type") for link in links}
    source_ids = {link.get("source_id") for link in links}
    assert "article" in source_types
    assert "textbook" in source_types
    assert "BLDS2015_D651" in source_ids
    assert "TB_CH05_VPPL" in source_ids


def test_build_quick_summary_across_modes() -> None:
    qs_tf = build_quick_summary(
        "**Sai.** Theo Điều 12 BLHS 2015, người từ đủ 14 đến dưới 16 tuổi chỉ chịu TNHS về tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng.",
        "TRUE_FALSE",
        {"verified_parts": {"source_ids": ["BLHS2015_D12"], "textbook_ids": []}},
        None,
    )
    assert qs_tf["conclusion_type"] == "true_false"
    assert "Sai" in qs_tf["verdict"]
    assert "BLHS2015_D12" in qs_tf["legal_basis"]

    qs_inh = build_quick_summary(
        "Bước 1: Di sản ròng 900 triệu.",
        "CIVIL_INHERIT",
        {"verified_parts": {"source_ids": ["BLDS2015_D651"], "textbook_ids": []}},
        {"verdict": "Mỗi người hưởng 450.000.000 đồng.", "arithmetic_steps": ["Bước 1: Di sản 900tr", "Bước 2: Chia đôi"]},
    )
    assert qs_inh["conclusion_type"] == "symbolic"
    assert "450.000.000" in qs_inh["verdict"]
    assert len(qs_inh["key_points"]) == 2


def test_what_if_and_why_true_false_endpoints(monkeypatch) -> None:
    monkeypatch.setenv("VIETLAW_LOAD_NEURAL_MODELS", "0")
    monkeypatch.setenv("VIETLAW_V3_ENABLED", "0")
    monkeypatch.setenv("VLLM_BASE_URL", "http://127.0.0.1:59999/v1")

    app = create_app()
    with TestClient(app) as client:
        # 1. What-If on CIVIL_INHERIT (changing heirs)
        base_q = "Ông Sơn có tài sản riêng 900 triệu đồng. Ông Sơn qua đời không để lại di chúc. Những người thân thích còn sống gồm vợ là bà Nga và hai con đã thành niên (anh Thành, chị Huyền). Hãy chia di sản thừa kế của ông Sơn."
        mod_q = "Ông Sơn có tài sản riêng 900 triệu đồng. Ông Sơn qua đời không để lại di chúc. Những người thân thích còn sống gồm vợ là bà Nga và một con đã thành niên (anh Thành). Hãy chia di sản thừa kế của ông Sơn."
        resp = client.post(
            "/api/v1/chat/what-if",
            json={"base_query": base_q, "modified_query": mod_q, "mode": "CIVIL_INHERIT"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["mode"] == "CIVIL_INHERIT"
        assert data["changed"] is True
        assert data["diff_lines"]

        # 2. What-If on CRIMINAL_AGE (age 15 -> 17 for less serious crime)
        age_base = "A (15 tuổi) thực hiện hành vi trộm cắp tài sản trị giá 5 triệu đồng (tội ít nghiêm trọng theo khoản 1 Điều 173 BLHS 2015). Hỏi A có phải chịu trách nhiệm hình sự không?"
        age_mod = "A (17 tuổi) thực hiện hành vi trộm cắp tài sản trị giá 5 triệu đồng (tội ít nghiêm trọng theo khoản 1 Điều 173 BLHS 2015). Hỏi A có phải chịu trách nhiệm hình sự không?"
        resp_age = client.post(
            "/api/v1/chat/what-if",
            json={"base_query": age_base, "modified_query": age_mod, "mode": "CRIMINAL_AGE"},
        )
        assert resp_age.status_code == 200, resp_age.text
        age_data = resp_age.json()
        assert age_data["mode"] == "CRIMINAL_AGE"
        assert age_data["changed"] is True
        assert age_data["before_summary"]["verdict"] != age_data["after_summary"]["verdict"]

        # 3. Chat with follow_up_mode="why_true_false" (non-streaming)
        why_resp = client.post(
            "/api/v1/chat",
            json={
                "query": "Tại sao kết luận trên lại đúng hoặc sai?",
                "archetype_mode": "TRUE_FALSE",
                "follow_up_mode": "why_true_false",
                "stream": False,
            },
        )
        assert why_resp.status_code == 200, why_resp.text
        why_data = why_resp.json()
        assert why_data["answer"].strip()
        assert why_data["provenance"].get("quick_summary", {}).get("verdict")
