"""Verify the pinned dated constitutional and administrative article additions."""
from pathlib import Path
import os
import shutil

import pytest

from research.v3.knowledge.legal import parse_structure, verify_span
from research.v3.unified import law_public


@pytest.fixture(scope="module")
def data_root():
    root = Path(os.environ.get("VLA_V3_DATA_HOME", Path.home() / ".codex/vietlaw-v3")) / "unified"
    if not (root / "legal-public/verified.json").is_file():
        pytest.skip("Pinned public law publications have not been prepared")
    return root


@pytest.fixture(scope="module")
def editions(data_root):
    return law_public.load_editions(data_root / "legal-public/verified.json")


def test_replay_exact_pinned_receipt(data_root):
    if not shutil.which("pdftotext"):
        pytest.skip("PDF publication replay needs Poppler")
    assert law_public.build_receipt(data_root / "legal-social") == (
        data_root / "legal-public/verified.json"
    ).read_bytes()


def test_coverage_and_clause_offsets(editions):
    assert len(editions) == 40
    assert sum(map(len, editions.values())) == 49
    assert len([key for key in editions if key[0] == "HP2013"]) == 30
    for versions in editions.values():
        for version in versions:
            body = version["content"]
            assert all(verify_span(body, span) for span in parse_structure(body))
            assert "CÔNG BÁO/" not in body
            assert "Điều này được sửa đổi, bổ sung theo quy định" not in body


def test_constitution_effectivity_and_unchanged_paragraphs(editions):
    [version] = editions["HP2013", "14"]
    assert version["start"] == "2014-01-01" and version["end"] is None
    assert "Quyền con người, quyền công dân chỉ có thể bị hạn chế" in version["content"]
    assert [span.clause for span in parse_structure(version["content"]) if span.kind == "clause"] == ["1", "2"]
    assert version["locator"]["amended_articles"] == [9, 10, 84, 110, 111]
    assert ("HP2013", "9") not in editions


def test_article_6_repeated_amendments_and_point_repeal(editions):
    original, updated_2022, updated_2025, updated_2026 = editions["XLVPHC2012", "6"]
    assert [(row["start"], row["end"]) for row in editions["XLVPHC2012", "6"]] == [
        ("2013-07-01", "2022-01-01"), ("2022-01-01", "2025-07-01"),
        ("2025-07-01", "2026-07-01"), ("2026-07-01", None),
    ]
    assert "quản lý thuế" not in law_public._point(original["content"], 1, "a")
    assert "hóa đơn" in law_public._point(updated_2022["content"], 1, "a")
    assert "kiểm toán độc lập" not in law_public._point(updated_2022["content"], 1, "a")
    assert "kiểm toán độc lập" in law_public._point(updated_2025["content"], 1, "a")
    assert "được kéo dài thêm 01 năm" in law_public._point(updated_2025["content"], 1, "c")
    assert "xã, phường, thị trấn" in law_public._point(updated_2025["content"], 2, "a")
    assert "xã, phường, đặc khu" in law_public._point(updated_2026["content"], 2, "a")
    assert law_public._point(updated_2026["content"], 2, "d") == "d) (được bãi bỏ)"
    assert "cơ sở cai nghiện bắt buộc" in law_public._point(updated_2025["content"], 2, "d")


def test_admin_other_amendments(editions):
    [before, after] = editions["XLVPHC2012", "3"]
    assert "được Chính phủ quy định là tình tiết tăng nặng" not in before["content"]
    assert "được Chính phủ quy định là tình tiết tăng nặng" in after["content"]
    origin, updated, retitled = editions["XLVPHC2012", "21"]
    assert origin["title"] == updated["title"] != retitled["title"]
    assert updated["content"] == retitled["content"]
    assert "trừ trường hợp quy định tại khoản 2 Điều 65" in updated["content"]
    assert "trực thuộc trung ương" in editions["XLVPHC2012", "23"][1]["content"]
    assert "trực thuộc trung ương" not in editions["XLVPHC2012", "23"][2]["content"]
    assert "đưa vào cơ sở cai nghiện bắt buộc" in editions["XLVPHC2012", "119"][0]["content"]
    assert "đưa đi cai nghiện bắt buộc" in editions["XLVPHC2012", "119"][1]["content"]


def test_tampered_receipt_fails_closed(data_root, tmp_path):
    corrupt = tmp_path / "tampered.json"
    corrupt.write_bytes((data_root / "legal-public/verified.json").read_bytes() + b" ")
    with pytest.raises(ValueError, match="sha256"):
        law_public.load_editions(corrupt)
