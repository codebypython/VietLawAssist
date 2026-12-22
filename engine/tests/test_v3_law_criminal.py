"""Regression checks for primary-source BLHS edition extraction."""
from datetime import date
from hashlib import sha256
import os
from pathlib import Path
import shutil

import pytest

from research.v3.knowledge.legal import normal, parse_structure
from research.v3.unified.law_criminal import (
    D80_ARTICLES, JUVENILE_START, LAW86_START, START, _pinned_pdf,
    _structured_body, verified_criminal_editions,
)


@pytest.fixture(scope="module")
def editions():
    root = Path(os.getenv("VLA_V3_CRIMINAL_SOURCES", Path.home() / ".codex/vietlaw-v3/unified/legal-criminal"))
    if not root.is_dir() or not all(shutil.which(executable) for executable in ("pdftohtml", "pdftotext")):
        pytest.skip("Primary-source fixture or Poppler unavailable")
    return verified_criminal_editions(root)


def test_article_wrapped_clauses_and_orphan_punctuation_keep_offsets():
    text = _structured_body(["Dẫn nhập:", "1.", "Khoản có", "hai dòng.", "2. Có các điểm:",
                             "a) Điểm có chữ", ".", "đ) Điểm dùng chữ đ."])
    assert text == "Dẫn nhập:\n1. Khoản có hai dòng.\n2. Có các điểm:\na) Điểm có chữ.\nđ) Điểm dùng chữ đ."
    assert [(row.kind, row.clause, row.point) for row in parse_structure(text)] == [
        ("article", None, None), ("lead", None, None), ("clause", "1", None),
        ("clause", "2", None), ("point", "2", "a"), ("point", "2", "đ"),
    ]


def test_invalid_primary_pdf_fails_closed(tmp_path):
    (tmp_path / "135-vbhn-vpqh.pdf").write_bytes(b"%PDF- wrong data")
    with pytest.raises(ValueError, match="byte pin"):
        _pinned_pdf(tmp_path, "135/VBHN-VPQH")


def test_all_d80_qrels_have_complete_official_authority(editions):
    assert D80_ARTICLES <= editions.keys()
    assert len(editions) == 68
    assert not {"91", "101"} & editions.keys()
    for number in D80_ARTICLES:
        rows = editions[number]
        assert rows[0].start == START
        assert rows[-1].through_exclusive is None
        for edition in rows:
            body = edition.content
            assert edition.text_sha256 == sha256(normal(body).encode("utf-8")).hexdigest()
            assert edition.location["last_body_pdf_page"] >= edition.location["pdf_page"] >= 1
            assert edition.url.startswith("https://datafiles.chinhphu.vn/")
            assert "\ufffd" not in body
            assert len([span for span in parse_structure(body) if span.kind == "clause"]) >= 2


def test_article_134_single_word_transition(editions):
    old, current = editions["134"]
    assert old.through_exclusive == current.start == JUVENILE_START
    assert old.content.count("biện pháp tư pháp giáo dục") == 1
    assert old.content.replace("biện pháp tư pháp giáo dục", "biện pháp giáo dục") == current.content
    assert "59/2024/QH15" in current.instrument
    assert any(row.kind == "point" and row.clause == "1" and row.point == "g"
               for row in parse_structure(current.content))
    assert {marker["marker"] for marker in current.location["markers"]} == {42, 43}


def test_articles_173_and_174_keep_thresholds_and_repealed_markers(editions):
    theft = editions["173"][0].content
    fraud = editions["174"][0].content
    assert "dưới 50.000.000 đồng hoặc dưới 2.000.000 đồng" in theft
    assert "đ) Tài sản là di vật, cổ vật." in theft
    assert "là phương tiện kiếm sống chính của người bị hại và gia đình họ." in fraud
    repealed = [
        (row.clause, row.point) for row in parse_structure(fraud)
        if row.kind == "point" and "(được bãi bỏ)" in fraud[row.start:row.end]
    ]
    assert repealed == [("2", "g"), ("3", "b"), ("4", "b")]


def test_law86_current_editions_do_not_backfill_old_words(editions):
    for number in ("40", "248", "249", "251", "353", "354"):
        row, = editions[number]
        assert row.start == LAW86_START
        assert row.location["amended_2025"]
    assert editions["123"][0].start == date(2018, 1, 1)
    assert not editions["123"][0].location["amended_2025"]




def test_article_169_rejoins_clause_marker_split_by_note_87(editions):
    article, = editions["169"]
    spans = parse_structure(article.content)
    clause2, = (span for span in spans if span.kind == "clause" and span.clause == "2")
    assert article.content[clause2.start:clause2.end].startswith(
        "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 05 năm đến 12 năm:"
    )
    assert "note 87" in article.location["layout_repair"]
