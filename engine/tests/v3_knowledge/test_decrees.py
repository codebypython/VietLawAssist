"""Synthetic and pinned-corpus checks for the road and public-order laws."""
from pathlib import Path

import pytest

from research.v3.knowledge.decrees import (
    AuditError, parse_paragraphs, population, transition_282,
)


def test_article_boundary_does_not_treat_quoted_reference_as_heading():
    lines = [
        "Nghị định số 282/2025/NĐ-CP",
        "Điều 1. Phạm vi",
        "Dẫn chiếu Điều 3. Đây là một câu trong khoản.",
        "Chương II",
        "Điều 2. Hiệu lực thi hành",
        "Có hiệu lực kể từ ngày 15 tháng 12 năm 2025.",
        "TM. CHÍNH PHỦ",
        "Danh mục nguồn",
    ]
    articles = parse_paragraphs(lines, "282/2025/NĐ-CP", 2)
    assert articles[1].body == "Dẫn chiếu Điều 3. Đây là một câu trong khoản."
    assert articles[2].body.endswith("2025.")
    with pytest.raises(AuditError):
        parse_paragraphs(lines, "144/2021/NĐ-CP", 2)
    with pytest.raises(AuditError):
        parse_paragraphs(lines[:2] + ["Điều 1. Duplicated"] + lines[2:], "282/2025/NĐ-CP", 2)


def test_transition_requires_number_boundary_and_pre_effective_rule():
    article = (
        "Nghị định này có hiệu lực thi hành từ ngày 15 tháng 12 năm 2025. "
        "Nghị định số 144/2021/NĐ-CP hết hiệu lực kể từ ngày Nghị định này có hiệu lực thi hành."
    )
    transition = (
        "Đối với hành vi vi phạm hành chính xảy ra "
        "và kết thúc trước, xử lý theo quy định tại thời điểm thực hiện hành vi. Nếu vẫn đang diễn ra thì áp dụng luật mới. Khiếu nại xử lý theo quy định tại thời điểm ban hành quyết định."
    )
    assert transition_282(article, transition)["effective_from"] == "2025-12-15"
    with pytest.raises(AuditError):
        transition_282(article.replace("15 tháng", "16 tháng"), transition)
    with pytest.raises(AuditError):
        transition_282(article, "Không có bằng chứng")


def test_advertised_keys_are_exact():
    base = Path.home() / ".codex/vietlaw-v3"
    assert {code: set(rows) for code, rows in population(base).items()} == {
        "ND1442021": {5, 7, 15, 21, 54},
        "ND2822025": {5, 7},
        "ND1682024": {7},
        "TTATGTDB2024": {9, 33},
    }
