from datetime import date

import pytest

from research.v3.knowledge.time_matrix import boundary_days, select_missing_history, verify_row


def test_half_open_time_boundary():
    assert boundary_days("2025-07-01") == ["2025-06-30", "2025-07-01", "2025-07-02"]
    with pytest.raises(ValueError):
        boundary_days("20250701")


def test_history_takes_only_selected_articles():
    text = """Điều 90. A
Nội dung không chọn.
Điều 91. B
1. Một.
2. Hai.
Điều 92. C
Điều 100. D
Điều 101. E
Dữ liệu kiểm.
Điều 102. F
"""
    assert select_missing_history(text)[91] == "1. Một. 2. Hai."
    assert select_missing_history(text)[101] == "Dữ liệu kiểm."
    with pytest.raises(ValueError):
        select_missing_history(text.replace("Điều 92. C", "Điều 91. Lặp"))


def test_verification_retains_technical_status():
    result = verify_row("BLHS2015", "91", "Văn bản.", "Văn bản.", "https://vbpl.vn/x", {"article":91})
    assert result["comparison"] == "MATCH_NFC_WHITESPACE"
    assert len(result["official_sha256"]) == 64
    assert result["publishable"] is False
    assert "body" not in result
