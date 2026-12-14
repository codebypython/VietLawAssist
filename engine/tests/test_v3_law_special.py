from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from research.v3.knowledge.legal import parse_structure
from research.v3.unified import law_special
from research.v3.unified.legal_corpus import Verification

INPUTS = Path(os.environ.get(
    "VLA_SPECIAL_SOURCE_DIR",
    Path.home() / ".codex/vietlaw-v3/unified/legal-special",
))


@pytest.fixture(scope="module")
def receipt(tmp_path_factory):
    if not all((INPUTS / marker.filename).is_file() for marker in law_special.SOURCES.values()):
        pytest.skip("The pinned official publications are missing from VLA_SPECIAL_SOURCE_DIR")
    data = law_special.build_receipt(INPUTS)
    raw = (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf8")
    output = tmp_path_factory.mktemp("law-special") / "verified.json"
    output.write_bytes(raw)
    assert sha256(raw).hexdigest() == law_special.RECEIPT_SHA256
    return output


def test_publication_stays_pinned_and_corpus_integrity_matches(receipt):
    articles = law_special.load_editions(receipt)
    assert len(articles) == 17
    assert sum(map(len, articles.values())) == 23
    for rows in articles.values():
        for row in rows:
            proof = Verification(
                row["method"], row["url"], "law_special", row["locator"], row["text_sha256"]
            )
            assert proof.matches(row["content"])
            assert sha256(row["content"].encode("utf8")).hexdigest() == row["raw_text_sha256"]


def test_historical_only_editions_exclude_replacement_days(receipt):
    rows = law_special.load_editions(receipt)
    historical = {k for k, editions in rows.items() if editions[-1]["end"] is not None}
    assert historical == {("LDD2013", "202"), *(("ND1442021", str(n)) for n in (5, 7, 15, 21, 54))}
    for law, no in historical:
        (row,) = rows[law, no]
        if law == "ND1442021":
            assert (row["start"], row["end"]) == ("2022-01-01", "2025-12-15")
            assert "Điều 70 Nghị định 282/2025/NĐ-CP" in row["applicability_note"]
        else:
            assert (row["start"], row["end"]) == ("2014-07-01", "2024-08-01")
            assert "Hòa giải tranh chấp đất đai" in row["title"]
    assert rows["ND2822025", "7"][0]["start"] == "2025-12-15"
    assert "người đã ly hôn" in rows["ND2822025", "7"][0]["title"]
    assert "trật tự công cộng" in rows["ND1442021", "7"][0]["title"]


def _units(row):
    return {
        (span.clause, span.point): row["content"][span.start:span.end]
        for span in parse_structure(row["content"])
        if span.kind in {"clause", "point"}
    }


def test_august_traffic_penalty_changes_only_two_points(receipt):
    before, after = law_special.load_editions(receipt)["ND1682024", "7"]
    assert [(r["start"], r["end"]) for r in (before, after)] == [
        ("2025-01-01", "2026-08-15"), ("2026-08-15", None),
    ]
    a, b = _units(before), _units(after)
    assert a.keys() == b.keys()
    changed = {key for key in a if a[key] != b[key]}
    assert changed == {("1", None), ("1", "e"), ("6", None), ("6", "b")}
    assert "khoảng cách an toàn với xe phía trước" not in a[("1", "e")]
    assert "khoảng cách an toàn với xe phía trước" in b[("1", "e")]
    assert "quy định cấm của cấp có thẩm quyền" in b[("6", "b")]


def test_anticorruption_amendments_follow_official_scope_and_dates(receipt):
    articles = law_special.load_editions(receipt)
    old, transitional, current = articles["PCTN2018", "3"]
    assert [(r["start"], r["end"]) for r in (old, transitional, current)] == [
        ("2019-07-01", "2021-01-01"), ("2021-01-01", "2026-07-01"), ("2026-07-01", None),
    ]
    assert "doanh nghiệp nhà nước" in _units(old)[("9", None)]
    assert "nắm giữ 100% vốn điều lệ" in _units(transitional)[("9", None)]
    assert "doanh nghiệp nhà nước" in _units(current)[("9", None)]
    assert current["url"].endswith("/luat132-2025.pdf")
    before7, after7 = articles["PCTN2018", "7"]
    assert "Ủy ban Tư pháp" in before7["content"]
    assert "Ủy ban Pháp luật và Tư pháp" in after7["content"]
    before8, after8 = articles["PCTN2018", "8"]
    assert ("3a", None) not in _units(before8)
    assert ("3a", None) in _units(after8)
    assert "gây áp lực" in _units(after8)[("2", "a")]
    assert "các dịch vụ công" in _units(after8)[("2", "đ")]


def test_land_rule_keeps_verbatim_and_qualifies_jurisdiction(receipt):
    articles = law_special.load_editions(receipt)
    (ownership,) = articles["LDD2024", "12"]
    assert ownership["start"] == "2024-08-01"
    assert "sở hữu toàn dân" in ownership["content"]
    old, current = articles["LDD2024", "236"]
    assert old["start"] == "2024-08-01"
    assert old["end"] == current["start"] == "2025-07-01"
    assert old["raw_text_sha256"] == current["raw_text_sha256"]
    assert "cấp huyện" in _units(current)[("3", "a")]
    assert "cấp xã" in current["applicability_note"]
    assert "đ2 khoản 3 Điều 16" in current["applicability_note"]


def test_tampered_receipt_is_rejected(receipt, tmp_path):
    tampered = tmp_path / "tampered.json"
    tampered.write_bytes(receipt.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="digest"):
        law_special.load_editions(tampered)
