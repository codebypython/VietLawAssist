from pathlib import Path
import os
import shutil

import pytest

from research.v3.knowledge.legal import parse_structure
from research.v3.unified import law_social

INPUTS = Path(os.environ.get("VLA_SOCIAL_SOURCE_DIR", Path.home() / ".codex/vietlaw-v3/unified/legal-social"))


@pytest.fixture(scope="module")
def review(tmp_path_factory):
    if not all((INPUTS / source.filename).is_file() for source in law_social.SOURCES.values()):
        pytest.skip("Pinned publication bytes are not in VLA_SOCIAL_SOURCE_DIR")
    if not shutil.which("pdftotext"):
        pytest.skip("Poppler pdftotext is required to replay publication checks")
    output = tmp_path_factory.mktemp("verified-social") / "verified.json"
    output.write_bytes(law_social.build_receipt(INPUTS, "pdftotext"))
    return output


def test_labor_retains_exceptions_and_precise_period(review):
    rows = law_social.load_social_editions(review)
    assert sum(law == "BLLD2019" for law, _ in rows) >= 11
    assert rows["BLLD2019", "122"][0]["start"] == "2021-01-01"
    assert "nuôi con dưới 12 tháng tuổi" in rows["BLLD2019", "122"][0]["content"]
    dismiss = rows["BLLD2019", "125"][0]["content"]
    assert "05 ngày cộng dồn trong thời hạn 30 ngày" in dismiss
    assert "cơ sở khám bệnh, chữa bệnh có thẩm quyền" in dismiss
    assert "Phạt tiền, cắt lương" in rows["BLLD2019", "127"][0]["content"]


def test_constitution_current_and_historical(review):
    rows = law_social.load_social_editions(review)
    for number in ("2", "69", "102"):
        (row,) = rows["HP2013", number]
        assert row["start"] == "2014-01-01"
        assert row["end"] is None
    assert "kiểm soát" in rows["HP2013", "2"][0]["content"]
    assert "giám sát tối cao" in rows["HP2013", "69"][0]["content"]
    assert "thực hiện quyền tư pháp" in rows["HP2013", "102"][0]["content"]


def test_administrative_definitions_observe_three_amendment_boundaries(review):
    values = law_social.load_social_editions(review)["XLVPHC2012", "2"]
    assert [(entry["start"], entry["end"]) for entry in values] == [
        ("2013-07-01", "2022-01-01"), ("2022-01-01", "2025-07-01"),
        ("2025-07-01", "2026-07-01"), ("2026-07-01", None),
    ]
    old, amended, regional, current = map(lambda value: value["content"], values)
    assert "đã bị xử lý vi phạm hành chính" in old
    assert "biện pháp giáo dục dựa vào cộng đồng" not in old
    assert "biện pháp giáo dục dựa vào cộng đồng" in amended
    assert "xã, phường, thị trấn" in amended
    assert "xã, phường, đặc khu" in regional and "đưa vào cơ sở cai nghiện" in regional
    assert "đưa đi cai nghiện bắt buộc" in current and "16. (được bãi bỏ)" in current
    assert "17. Người đại diện hợp pháp" in current
    assert "CÔNG BÁO" not in current


def test_loader_rejects_modified_edition(review, tmp_path):
    tampered = tmp_path / "tampered.json"
    tampered.write_text(review.read_text(encoding="utf8").replace("giám sát tối cao", "giám sát"), encoding="utf8")
    with pytest.raises(ValueError, match="sha256"):
        law_social.load_social_editions(tampered)


def test_citation_units_follow_official_paragraphs(review):
    rows = law_social.load_social_editions(review)
    for law, number, count in (("HP2013", "2", 3), ("BLLD2019", "122", 6),
                               ("BLLD2019", "125", 4), ("BLLD2019", "127", 3),
                               ("XLVPHC2012", "2", 17)):
        for row in rows[law, number]:
            actual = [x.clause for x in parse_structure(row["content"]) if x.kind == "clause"]
            assert actual == [str(n) for n in range(1, count + 1)]
    assert [(x.clause, x.point) for x in parse_structure(rows["BLLD2019", "122"][0]["content"])
            if x.kind == "point"] == [(str(n), p) for n in (1, 4) for p in "abcd"]
