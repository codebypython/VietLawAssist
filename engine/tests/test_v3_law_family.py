"""Check the signed family and labor evidence used to add dated SQLite editions."""

from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from research.v3.knowledge.legal import parse_structure
from research.v3.unified import law_family


@pytest.fixture(scope="module")
def artifact_dir():
    root = Path.home() / ".codex" / "vietlaw-v3" / "unified"
    if not (root / "legal-family" / "verified.json").is_file():
        pytest.skip("Local signed publication cache is not present.")
    return root


def test_publication_receipt_covers_all_family_and_labor_articles(artifact_dir):
    editions = law_family.load_editions(artifact_dir / "legal-family" / "verified.json")
    assert len(editions) == 25
    rows = [entries[0] for entries in editions.values()]
    assert sum(row["law"] == "HNGD2014" and row["start"] == "2015-01-01" for row in rows) == 19
    assert sum(row["law"] == "BLLD2019" and row["start"] == "2021-01-01" for row in rows) == 6
    assert [row["article"] for row in rows if row["end"] == "2027-03-01"] == [143]
    assert all(row["locator"]["signed_pdf"]["ocr_body_coverage"] >= .98
               for row in rows if row["law"] == "HNGD2014")


@pytest.mark.parametrize("law,number,clause,point,expected", [
    ("HNGD2014", "5", "4", None, "Danh dự, nhân phẩm"),
    ("HNGD2014", "8", "1", "a", "đủ 20 tuổi"),
    ("HNGD2014", "33", "3", None, "tài sản chung"),
    ("HNGD2014", "59", "2", "d", "vi phạm quyền, nghĩa vụ"),
    ("HNGD2014", "81", "3", None, "36 tháng tuổi"),
    ("BLLD2019", "36", "2", "c", "03 ngày làm việc"),
    ("BLLD2019", "143", "3", None, "Bộ Lao động - Thương binh và Xã hội"),
    ("BLLD2019", "169", "2", None, "đủ 62 tuổi"),
    ("BLLD2019", "188", "1", "e", "lao động thuê lại"),
])
def test_verified_text_keeps_legal_structure(artifact_dir, law, number, clause, point, expected):
    editions = law_family.load_editions(artifact_dir / "legal-family" / "verified.json")
    text = editions[law, number][0]["content"]
    scope = "point" if point else "clause"
    matches = [item for item in parse_structure(text)
               if item.kind == scope and item.clause == clause and item.point == point]
    assert len(matches) == 1
    match = matches[0]
    assert expected in text[match.start:match.end]


def test_publication_rebuild_is_byte_exact(artifact_dir):
    if not shutil.which("pdftotext"):
        pytest.skip("Poppler is required to replay the signed Gazette comparison.")
    original = artifact_dir / "legal-family" / "verified.json"
    rebuilt = law_family.build_receipt(original.parent, artifact_dir / "legal-social")
    assert rebuilt == original.read_bytes()
    assert law_family._digest(rebuilt) == law_family.REVIEWED_RECEIPT_SHA256


def test_unreviewed_receipt_cannot_add_an_edition(tmp_path):
    receipt = tmp_path / "verified.json"
    receipt.write_bytes(b'{"schema":1,"editions":[]}')
    with pytest.raises(ValueError, match="Unexpected publication digest"):
        law_family.load_editions(receipt)
