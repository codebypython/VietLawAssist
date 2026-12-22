"""Sentence scope and everyday formatting in the QPPL duplicate-schedule check."""
from __future__ import annotations

import pytest

from VietLawAssist_Cloud_V2.backend.qppl_rules import repeats_penalty_as_qppl_disposition
from engine.tests.test_cloud_v2_qppl_final_audit import QPPL_132_AUTO, RIGHT_132, corpus, exchange, section_answer


REF = "Khoản 1 Điều 132 BLHS 2015"
CONDITION = "Người có điều kiện cứu giúp nhưng không cứu, làm nạn nhân chết."
JAIL = "Phạt tù từ 03 tháng đến 02 năm."
FINE = "Phạt tiền từ 30.000.000 đồng đến 200.000.000 đồng."
NEGATED_JAIL = "Không áp dụng phạt tù từ 03 tháng đến 02 năm trong tình huống giả định này."


@pytest.mark.parametrize(("rule", "sanction", "expected"), [
    (JAIL, NEGATED_JAIL, False),
    (JAIL, "Không áp dụng các khung sau:\n1. " + JAIL, False),
    (JAIL, "Không áp dụng\n" + JAIL, False),
    (JAIL, "Nếu không có điều kiện cứu giúp thì không áp dụng " + JAIL.lower(), False),
    (JAIL, "Không áp dụng " + JAIL[:-1].lower() + " hoặc " + FINE.lower(), False),
    (FINE, "Không áp dụng " + JAIL[:-1].lower() + " hoặc " + FINE.lower(), False),
    (JAIL, "Chỉ xem xét " + JAIL[:-1].lower() + " nếu có căn cứ về hậu quả.", False),
    (JAIL, JAIL[:-1] + ", trừ trường hợp có căn cứ loại trừ trách nhiệm.", False),
    (FINE, f"{NEGATED_JAIL} {FINE}", True),
    (JAIL, "Không áp dụng phạt tiền trong ví dụ. " + JAIL, True),
    (JAIL, "Có thể bị cải tạo không giam giữ đến 02 năm hoặc " + JAIL.lower(), True),
    (JAIL, "Căn cứ của khung này chưa đủ để kết luận.", False),
    ("Phải cứu giúp khi có điều kiện, trừ trường hợp không thể thực hiện. " + JAIL, JAIL, False),
    ("Nếu có điều kiện thì phải cứu giúp. " + JAIL, JAIL, False),
    (JAIL[:-1] + " và " + FINE.lower(), JAIL, False),
])
def test_schedule_scope(rule, sanction, expected):
    assert repeats_penalty_as_qppl_disposition(section_answer(REF, CONDITION, rule, sanction)) is expected


@pytest.mark.parametrize(("draft", "expected"), [
    (f"**Quy định** — {JAIL}\n**Chế tài** — {JAIL}", True),
    (f"2. **Quy định -** {JAIL}\n3. **Chế tài -** {JAIL}", True),
    (f"### Quy định\n1. {JAIL}\n2) {FINE}\n### Chế tài\n1. {JAIL}\n2) {FINE}", True),
    (f"**Quy định**: Bị phạt tù 03 tháng–02 năm.\n**Chế tài**: {JAIL}", True),
    (f"**Quy định**: {JAIL}\n**Chế tài**: Phạt tù đến 02 năm.", False),
    (f"**Quy định**: Trừ trường hợp không thể thực hiện, phải cứu giúp. {JAIL}\n**Chế tài**: {JAIL}", False),
])
def test_schedule_format(draft, expected):
    assert repeats_penalty_as_qppl_disposition(draft) is expected


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("positive", [False, True])
def test_auto_final_and_readback(corpus, tmp_path, stream, positive):
    sanction = JAIL if positive else NEGATED_JAIL
    draft = section_answer(REF, CONDITION, "1. " + JAIL, sanction)
    # Keep the scope test independent of the new list normalization.
    if not positive:
        draft = section_answer(REF, CONDITION, JAIL, sanction)
    visible, saved, posts = exchange(corpus, tmp_path / "scope.db", query=QPPL_132_AUTO,
                                     stream=stream, mode="AUTO", replies=(draft, RIGHT_132))
    final = RIGHT_132 if positive else draft
    assert posts == (2 if positive else 1)
    assert visible["provenance"]["mode"] == "QPPL_STRUCTURE"
    assert visible["telemetry"]["answer_source"] == ("llm_repaired" if positive else "llm")
    assert visible["answer"] == saved["content"] == final
