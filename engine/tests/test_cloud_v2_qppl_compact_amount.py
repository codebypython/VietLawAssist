"""Compact VND amounts in affirmative QPPL penalty schedules."""
from __future__ import annotations

import json

import pytest

from VietLawAssist_Cloud_V2.backend.qppl_rules import repeats_penalty_as_qppl_disposition
from engine.tests.test_cloud_v2_qppl_final_audit import corpus, exchange, section_answer


REFERENCE = "Khoản 1 Điều 289 BLHS 2015"
QUERY = f"Phân tích cơ cấu quy phạm pháp luật của {REFERENCE}."
CONDITION = (
    "Người thực hiện hành vi được mô tả tại khoản này, thu lợi bất chính "
    "từ 50 triệu đồng đến dưới 200 triệu đồng hoặc gây thiệt hại "
    "từ 100 triệu đồng đến dưới 300 triệu đồng."
)
RULE = "Cấm hành vi xâm nhập trái phép nêu trong giả định khi đủ các dấu hiệu của khoản."
FINE = "Phạt tiền từ 50.000.000 đồng đến 300.000.000 đồng."
COMPACT_FINE = "Phạt tiền từ 50 triệu đồng đến 300 triệu đồng."


@pytest.mark.parametrize(("rule", "sanction", "duplicated"), [
    (FINE, COMPACT_FINE, True),
    (COMPACT_FINE, FINE, True),
    ("Phạt tiền từ 0,050 tỷ đồng tới 300 triệu đồng.", FINE, True),
    ("Phạt tiền 500 nghìn đồng.", "Phạt tiền 500.000 đồng.", True),
    ("Phạt tiền 500 ngàn đồng.", "Phạt tiền 500 000 đồng.", True),
    ("Phạt tiền 1 tỷ đồng.", "Phạt tiền 1000 triệu đồng.", True),
    ("Phạt tiền đến 300 triệu đồng.", FINE, False),
    ("Phạt tiền từ 49 triệu đồng đến 300 triệu đồng.", FINE, False),
    ("Phạt tiền 0,0001 nghìn đồng.", "Phạt tiền 1 đồng.", False),
    (COMPACT_FINE, "Không áp dụng " + FINE.lower(), False),
    (RULE + " " + COMPACT_FINE, FINE, False),
    ("Cấm hành vi nêu trên nếu thu lợi bất chính từ 50 triệu đồng. " + COMPACT_FINE, FINE, False),
])
def test_compact_fines_preserve_qppl_scope(rule, sanction, duplicated):
    draft = section_answer(REFERENCE, CONDITION, rule, sanction)
    assert repeats_penalty_as_qppl_disposition(draft) is duplicated


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("rule, sanction, posts", [
    ("Phạt tiền từ 0,050 tỷ đồng tới 300 triệu đồng.", FINE, 2),
    ("Cấm hành vi nêu trên nếu thu lợi bất chính từ 50 triệu đồng. " + COMPACT_FINE, FINE, 1),
    ("Phạt tiền từ 49 triệu đồng đến 300 triệu đồng.", FINE, 1),
])
def test_compact_fines_at_chat_boundary(corpus, tmp_path, stream, rule, sanction, posts):
    draft = section_answer(REFERENCE, CONDITION, rule, sanction)
    corrected = section_answer(REFERENCE, CONDITION, RULE, FINE)
    visible, stored, calls = exchange(
        corpus, tmp_path / "amount.db", mode="AUTO", query=QUERY, stream=stream,
        replies=(draft, corrected),
    )
    assert calls == posts
    assert visible["answer"] == stored["content"] == (corrected if posts == 2 else draft)
    assert visible["provenance"]["mode"] == "QPPL_STRUCTURE"
    assert visible["telemetry"]["guardrail"] == json.loads(stored["telemetry_json"])["guardrail"]
