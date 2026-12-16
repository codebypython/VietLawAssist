"""Partial statutory verification must not echo the rejected claim as a starting point."""
import json

import pytest

from engine.tests.test_v3_chat import GOOD_DRAFT, body, db, server
from VietLawAssist_Cloud_V2.backend import v3_chat


@pytest.mark.parametrize("mode", ["FREE_CHAT", "TRUE_FALSE"])
@pytest.mark.parametrize("valid_retry", [False, True])
def test_partial_citation_retry_does_not_repeat_bad_facts_or_waive_checks(server, mode, valid_retry):
    client, worker = server
    wrong = GOOD_DRAFT + " Theo khoản 78 Điều 309 BLDS 2015, xe phải có màu tím."
    revised = "Sai. " + GOOD_DRAFT if mode == "TRUE_FALSE" else GOOD_DRAFT
    worker.drafts = [wrong, revised if valid_retry else wrong]
    question = "Cầm cố và thế chấp có giống nhau về giao tài sản không? Nêu ví dụ."
    if mode == "TRUE_FALSE":
        question = "Đúng hay sai? Cầm cố và thế chấp đều buộc giao tài sản. Giải thích và cho ví dụ."
    reply = client.post("/api/v1/chat", json=body(question, archetype_mode=mode, as_of="2026-12-15")).json()
    assert len(worker.calls) == 2, reply.get("telemetry")
    assert worker.calls[1][:-1] == worker.calls[0]
    retry = json.loads(worker.calls[1][-1]["content"])
    assert retry["ban_nhap_can_sua"] == ""
    assert "màu tím" not in str(retry) and "78" not in str(retry)
    assert "khoản" in retry["yeu_cau_doi_chieu"]
    assert "ví dụ" in retry["yeu_cau_doi_chieu"]
    if mode == "TRUE_FALSE":
        assert "dòng đầu" in retry["yeu_cau_doi_chieu"]
    assert "màu tím" not in reply["answer"]
    if valid_retry:
        assert reply["provenance"]["answer_source"] == "llm_repaired"
    else:
        assert not reply["provenance"]["model_authored"]


def test_new_reason_guidance_is_bounded_and_ignores_generated_labels():
    rejected = {"verified": False, "reason": "OUTSIDE_CONTEXT", "raw": "hủy yêu cầu", "article_number": 999}
    accepted = {"verified": True, "article_id": "BLDS2015_D309"}
    scope = {"citations": [accepted, rejected, rejected]}
    hint = v3_chat.partial_law_retry("FREE_CHAT", scope, "BLDS2015 Điều 309")
    assert hint.count("ngoài") == 1
    assert "hủy yêu cầu" not in hint and "999" not in hint
    assert "Điều 309" in hint
    for mode in ("VPPL_ELEMENTS", "CIVIL_INHERIT", "CRIMINAL_AGE", "QHPL_STRUCTURE"):
        assert not v3_chat.partial_law_retry(mode, scope, "BLDS2015 Điều 309")
    for citations in ([], [accepted], [rejected]):
        assert not v3_chat.partial_law_retry("TRUE_FALSE", {"citations": citations}, "BLDS2015 Điều 309")
