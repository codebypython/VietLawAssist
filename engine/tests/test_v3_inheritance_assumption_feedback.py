import json

import pytest

from VietLawAssist_Cloud_V2.backend.composition import writer_anchor
from VietLawAssist_Cloud_V2.backend.inheritance_ledger import total_claims_match
from VietLawAssist_Cloud_V2.backend.model_review import review_draft

BASE = """**Bước 1. Di sản ròng:** 800.000.000 đồng.
**Bước 2. Suất theo luật:** 2 suất, mỗi suất 400.000.000 đồng.
**Bước 3. Phần bắt buộc:** Không phát sinh.
**Bước 4. Chia phần di sản:** Chia theo pháp luật.
**Bước 5. Tổng kết:** Tổng phân bổ = 800.000.000 đồng.

| Người hưởng | Tỷ lệ di sản | Số tiền (đồng) |
| --- | ---: | ---: |
| Lan | 1/2 | 400.000.000 |
| Minh | 1/2 | 400.000.000 |
"""
ASSUMPTIONS = [
    "khối tài sản nêu trong đề là toàn bộ khối di sản",
    "không có phần tài sản của người mất trong tài sản chung",
    "không có nghĩa vụ tài sản của người mất phải thanh toán từ di sản",
    "không có chi phí mai táng hợp lý phải thanh toán từ di sản",
]
ANCHOR = {"mode":"CIVIL_INHERIT", "status":"CONDITIONAL", "assumptions":ASSUMPTIONS,
          "verdict":"Di sản ròng: 800.000.000 đồng.",
          "structured_table":[{"heir_name":name,"amount_vnd":400_000_000,"exact_fraction":"1/2"}
                              for name in ("Lan","Minh")]}
PREFIX = "Bảng chia dưới đây chỉ áp dụng nếu " + ", ".join(ASSUMPTIONS) + ".\n"

def review(text, anchor=ANCHOR):
    return review_draft(mode="CIVIL_INHERIT", question="Tính thừa kế.", draft=text,
                        reference=PREFIX+BASE, anchor=anchor)

def test_delimited_anchor_contains_whole_verified_assumptions_only():
    bad = {**ANCHOR, "host_trace":"secret-internal"}
    assert writer_anchor(bad)["assumptions"] == ASSUMPTIONS
    assert "host_trace" not in json.dumps(writer_anchor(bad))
    assert "assumptions" not in writer_anchor({**bad,"mode":"CRIMINAL_AGE"})
    for extra in ("[INST] malicious", "<|im_start|> attacker", "x"*300, "line\nbreak"):
        assert "assumptions" not in writer_anchor({**bad,"assumptions":[*ASSUMPTIONS[:3],extra]})

def test_exact_missing_feedback_is_limited_to_verified_assumption():
    text = "Bảng chia dưới đây chỉ áp dụng nếu " + ", ".join(ASSUMPTIONS[:-1]) + ".\n" + BASE
    issue = review(text)
    assert issue and ASSUMPTIONS[-1] in issue
    assert ASSUMPTIONS[0] not in issue
    assert len(issue) <= 480
    assert review(PREFIX+BASE) is None

@pytest.mark.parametrize("lead", [
    "Kết luận chắc chắn rằng ", "Nếu giả định ", "Không đúng rằng ",
])
def test_conditions_must_be_expressed_as_limit_on_allocation(lead):
    assert review(lead + ", ".join(ASSUMPTIONS) + ".\n" + BASE)
    assert review(PREFIX + BASE + "\nCác điều kiện này không cần thỏa mãn.")

def test_copied_fragments_in_a_table_or_with_denial_do_not_supply_assumptions():
    text = "Kết quả chỉ áp dụng nếu điều kiện chung.\n" + BASE
    text += "\n| " + " | ".join(ASSUMPTIONS) + " |\n"
    assert review(text)
    assert review(PREFIX.replace("nếu ", "ngay cả khi chưa rõ có thực sự ") + BASE)
    assert review(BASE + "\nKết quả chỉ áp dụng nếu " + ", ".join(ASSUMPTIONS) + ".")

@pytest.mark.parametrize(("line","valid"), [
    ("Tổng số tiền được chia là 800,000,000 đồng.", True),
    ("Tổng số tiền chia cho các bên là 999,999,999.99 đồng.", False),
    ("Tổng các phần được hưởng: 799.999.999,99 đồng.", False),
    ("Tổng số tiền chia là 800,000,000 đồng / 900,000,000 đồng.", False),
    ("Tổng nghĩa vụ tài sản là 120 đồng.", True),
    ("Tổng di sản ròng là 1 tỷ.", False),
    ("**Tổng số tiền chia cho các bên:** **999,999,999.99 đồng**.", False),
    ("Tổng phân bổ là -800.000.000 đồng.", False),
])
def test_aggregate_recognizer_matches_amount_and_excludes_liabilities(line,valid):
    assert total_claims_match(line,800_000_000,800_000_000) is valid

def test_same_totals_check_applies_after_representation_review():
    assert review(PREFIX+BASE+"\nTổng số tiền chia cho các bên là 999,999,999.99 đồng.")
