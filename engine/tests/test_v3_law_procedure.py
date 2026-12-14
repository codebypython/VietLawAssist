from datetime import date
import os
from pathlib import Path
import shutil

import pytest

from research.v3.unified import law_procedure as law


ROOT = Path(os.getenv("VLA_V3_DATA_HOME", Path.home() / ".codex" / "vietlaw-v3")) / "unified" / "legal-procedure"


@pytest.fixture
def editions():
    if not (ROOT / "verified.json").is_file():
        pytest.skip("Pinned procedure receipt is not in VLA_V3_DATA_HOME")
    return law.load_editions(ROOT / "verified.json")


def test_rebuild_procedure_receipt():
    if not all((ROOT / source.filename).is_file() for source in law.SOURCES.values()):
        pytest.skip("Pinned procedure publications are not in VLA_V3_DATA_HOME")
    if not shutil.which("pdftotext"):
        pytest.skip("Poppler is required to replay the procedure publication checks")
    assert law.build_receipt(ROOT) == (ROOT / "verified.json").read_bytes()


def test_reject_tampered_receipt(tmp_path):
    path = tmp_path / "verified.json"
    path.write_bytes(b'{"schema":1,"editions":[]}\n')
    with pytest.raises(ValueError, match="SHA256"):
        law.load_editions(path)


def test_historical_editions_never_open_at_cutoff(editions):
    assert len(editions) == 14
    assert sum(map(len, editions.values())) == 19
    for (code, _), versions in editions.items():
        if code in ("BLHS2015", "BLTTHS2015"):
            assert versions[-1]["end"] == "2026-01-01"
        elif code == "VBQPPL2015":
            assert versions[-1]["end"] == "2025-04-01"
        else:
            assert versions[-1]["end"] is None
        for v in versions:
            assert date.fromisoformat(v["start"]) < (date.fromisoformat(v["end"]) if v["end"] else date.max)


def test_2025_article_four_replaced_at_july_boundary(editions):
    original, amended = editions["VBQPPL2025", "4"]
    assert original["end"] == amended["start"] == "2025-07-01"
    assert "Ủy ban nhân dân cấp huyện." in original["content"]
    assert "15. Quyết định của Ủy ban nhân dân cấp xã." in amended["content"]
    assert "12. Quyết định của Chủ tịch Ủy ban nhân dân cấp tỉnh." in amended["content"]


def test_court_organization_and_authority_both_complete(editions):
    original, amended = editions["TCTAND2024", "4"]
    assert original["end"] == amended["start"] == "2025-07-01"
    assert "\nb) Tòa án nhân dân cấp cao;" in original["content"]
    assert "\nc) Tòa án nhân dân khu vực;" in amended["content"]
    assert "\nd) Ủy ban Thường vụ Quốc hội quyết định thành lập, giải thể" in amended["content"]
    assert "Bộ trưởng Bộ Quốc phòng." in amended["content"]


def test_amendments_retain_unchanged_clauses(editions):
    original, amended = editions["VBQPPL2015", "153"]
    assert original["end"] == amended["start"] == "2021-01-01"
    assert "trong một thời hạn nhất định" in original["content"]
    assert "kịp thời bảo vệ lợi ích" in amended["content"]
    assert original["content"].split("\n2. ")[-1] == amended["content"].split("\n2. ")[-1]
    old4, new4 = editions["VBQPPL2015", "4"]
    assert "\n8a." not in old4["content"]
    assert "\n8a. Thông tư liên tịch" in new4["content"]


def test_juvenile_historical_has_verified_exact_numbering(editions):
    procedure, = editions["BLTTHS2015", "417"]
    assert "\nd) Trường hợp xác định được năm" in procedure["content"]
    assert "\n3. Trường hợp không xác định được năm sinh" in procedure["content"]
    criminal, = editions["BLHS2015", "91"]
    assert "\nb) Người từ đủ 14 tuổi đến dưới 16 tuổi phạm tội rất nghiêm trọng quy định" in criminal["content"]
    assert "\n7. Án đã tuyên" in criminal["content"]
