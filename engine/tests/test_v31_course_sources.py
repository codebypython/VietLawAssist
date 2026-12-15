from dataclasses import replace
import hashlib
import json
import sqlite3

import pytest

from research.v3.unified import course_sources as course


def lines(*text, page=1):
    return [course.Line(course.Anchor("pdf", page, i, i), part) for i, part in enumerate(text, 1)]


def test_personal_details_and_watermarks_are_removed_without_altering_money():
    text = course.sanitize_lines(lines(
        "Downloaded by Name (person@example.com)", "lOMoARcPSD|12345",
        "Nợ 300.000.000 đồng. Liên hệ a.b@example.edu hoặc +84 912 345 678. Email c.d@example.vn.",
        "CCCD: 012345678901", "Ông A chết ngày 12/03/2026.",
    ))
    assert [part.anchor.first for part in text] == [3, 4, 5]
    joined = " ".join(part.text for part in text)
    for fragment in ("300.000.000", "12/03/2026"):
        assert fragment in joined
    for fragment in ("example", "912", "012345678901", "lOMoARcPSD"):
        assert fragment not in joined


def test_exam_questions_stay_separate_from_answer_between_pages():
    sample = course.SOURCES[1]
    row = lines("ĐỀ SỐ 01", "Câu 1: Bà A có những quyền nào?")
    row += lines("Giải thích từng quyền.", "Đáp án: Quyền thứ nhất là X.", "Quyền thứ hai là Y.",
                 "Câu 2: Giải bài không có khóa.", page=2)
    split = course.parse_exam(sample, row)
    question = split["questions"][0]
    answer = split["answers"][0]
    assert question["text"].startswith("Câu 1")
    assert "Quyền thứ nhất" not in question["text"]
    assert "Giải thích từng quyền." in question["text"]
    assert answer["question_id"] == question["id"] and answer["text"].startswith("Quyền thứ nhất")
    assert answer["locator"]["anchors"][0]["page"] == 2
    assert split["review"][0]["flags"] == ["undetermined_answer_boundary"]
    assert split["review"][0]["text"].startswith("Câu 2")
    assert split.get("passages", []) == []


def test_methodology_and_inline_worked_examples_have_different_outputs():
    row = lines("Dạng 1: Cấu trúc QPPL", "Phân biệt giả định với quy định.",
                "VD: A; đáp án minh họa B.", "Tiếp phần lời giải của ví dụ.",
                "+) Sau đó xác định chế tài.", "Có thể trình bày dưới dạng bảng.")
    split = course.parse_review_guide(course.SOURCES[2], row)
    assert [item["text"] for item in split["passages"]] == [
        "Dạng 1: Cấu trúc QPPL\nPhân biệt giả định với quy định.",
        "+) Sau đó xác định chế tài.\nCó thể trình bày dưới dạng bảng.",
    ]
    assert len(split["review"]) == 1
    assert "lời giải của ví dụ" in split["review"][0]["text"]


def test_age_conflict_and_law_version_are_flags_not_invented_answers():
    question = "Ngày 06/11/2011, Hoa đến nhà người quen. Hoa (sinh năm 1974) đã thực hiện hành vi."
    assert course.age_conflicts(question, "Hoa 43 tuổi.") == [
        {"type": "age_conflict", "event_year": 2011, "birth_year": 1974, "claimed_age": 43}
    ]
    assert not course.age_conflicts(question, "Hoa 36 tuổi.")
    assert not course.age_conflicts(question, "Hoa 37 tuổi.")
    assert "historical_law_reference" in course.text_flags("Theo BLDS 2005, xem Điều 132.")
    assert "historical_law_reference" not in course.text_flags("Sự việc diễn ra năm 2005.")


def test_manifest_detects_changes_and_existing_outputs_are_preserved(tmp_path, monkeypatch):
    course_dir = tmp_path / "course"
    course_dir.mkdir()
    specs = tuple(replace(src, sha256=hashlib.sha256(src.id.encode()).hexdigest()) for src in course.SOURCES)
    for spec in specs:
        (course_dir / spec.filename).write_bytes(spec.id.encode())
    monkeypatch.setattr(course, "SOURCES", specs)
    monkeypatch.setattr(course, "version", lambda package: "test-fixture")
    monkeypatch.setattr(course, "extract", lambda spec, data, ocr: {
        "passages": [
            course.record(spec, "passages", lines("Đoạn nguồn đã đối chiếu."), ref="sample")
        ]
    })
    ocr = tmp_path / "ocr"
    ocr.write_bytes(b"pdf source already bound")
    monkeypatch.setattr(course, "OCR_DB_SHA256", hashlib.sha256(ocr.read_bytes()).hexdigest())
    out = tmp_path / "compiled"
    manifest = course.build(course_dir, ocr, out)
    assert course.verify(out)["artifacts"]["passages.jsonl"]["count"] == 4
    with pytest.raises((ValueError, FileExistsError), match="exists"):
        course.build(course_dir, ocr, out)
    assert course.verify(out) == manifest
    forged = json.loads((out / "manifest.json").read_bytes())
    forged["sources"][0]["official_dut_exam"] = True
    (out / "manifest.json").write_text(json.dumps(forged), encoding="utf-8")
    with pytest.raises(ValueError, match="course manifest"):
        course.verify(out)
    (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (out / "passages.jsonl").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="passages.jsonl"):
        course.verify(out)


def test_ocr_uses_pinned_source_and_content_provenance(tmp_path, monkeypatch):
    spec = course.SOURCES[0]
    path = tmp_path / "book.sqlite"
    text = "Nhà nước thực thi pháp luật."
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE corpus_metadata(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE textbook_chunks(chunk_id TEXT PRIMARY KEY, content TEXT);
            CREATE TABLE provenance(chunk_id TEXT PRIMARY KEY, section TEXT, sha256 TEXT, review TEXT);
            CREATE TABLE spans(chunk_id TEXT, pdf INTEGER, printed INTEGER, first_line INTEGER, last_line INTEGER);
            CREATE TABLE pages(pdf INTEGER, confidence REAL);
        """)
        db.executemany("INSERT INTO corpus_metadata VALUES (?,?)", [
            ("source_sha256", spec.sha256),
            ("corpus_sha256", course.OCR_CORPUS_SHA256),
            ("schema_version", "textbook-c/1.0"),
        ])
        db.execute("INSERT INTO textbook_chunks VALUES ('fixture-1', ?)", (text,))
        db.execute(
            "INSERT INTO provenance VALUES ('fixture-1','2.1', ?, 'pending')",
            (hashlib.sha256(text.encode()).hexdigest(),),
        )
        db.execute("INSERT INTO spans VALUES ('fixture-1',12,11,8,12)")
        db.execute("INSERT INTO pages VALUES (12,79.1)")
    monkeypatch.setattr(course, "OCR_CHUNK_COUNT", 1)
    monkeypatch.setattr(course, "OCR_DB_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    row = course.read_ocr(spec, path)["passages"][0]
    assert row["locator"]["anchors"][0]["printed_page"] == 11
    assert "ocr_low_confidence" in row["flags"]
    assert "ocr_needs_image_review" in row["flags"]
    with sqlite3.connect(path) as db:
        db.execute("UPDATE textbook_chunks SET content = 'changed'")
    with pytest.raises(ValueError, match="OCR database SHA-256"):
        course.read_ocr(spec, path)
    monkeypatch.setattr(course, "OCR_DB_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="provenance"):
        course.read_ocr(spec, path)


def test_search_only_reads_verified_passages_and_excludes_low_confidence(tmp_path, monkeypatch):
    course_dir = tmp_path / "course"
    course_dir.mkdir()
    specs = tuple(replace(src, sha256=hashlib.sha256(src.id.encode()).hexdigest()) for src in course.SOURCES)
    for spec in specs:
        (course_dir / spec.filename).write_bytes(spec.id.encode())
    monkeypatch.setattr(course, "SOURCES", specs)
    monkeypatch.setattr(course, "version", lambda package: "test-fixture")
    monkeypatch.setattr(course, "extract", lambda spec, data, ocr: {
        "passages": [
            course.record(spec, "passages", lines("Quy phạm pháp luật gồm giả định, quy định, chế tài."), ref="a"),
            course.record(spec, "passages", lines("Giả định giả định giả định, chế tài."), ref="b",
                          flags=("ocr_low_confidence",)),
        ],
    })
    ocr = tmp_path / "ocr"
    ocr.write_bytes(b"fixture")
    monkeypatch.setattr(course, "OCR_DB_SHA256", hashlib.sha256(ocr.read_bytes()).hexdigest())
    out = tmp_path / "compiled"
    course.build(course_dir, ocr, out)
    pin = course.digest_file(out / "manifest.json")
    protected = {"answers.jsonl", "questions.jsonl", "review.jsonl"}
    read = type(out).read_bytes

    def reject_protected(path):
        assert path.name not in protected, f"Protected corpus partition read: {path.name}"
        return read(path)

    monkeypatch.setattr(type(out), "read_bytes", reject_protected)
    rows = course.search_passages(out, "gia dinh che tai", manifest_sha256=pin, limit=2)
    assert len(rows) == 2
    assert all(row["id"].endswith(":a") and "giả định" in row["text"] for row in rows)
    with pytest.raises(ValueError, match="manifest SHA-256"):
        course.search_passages(out, "chế tài", manifest_sha256="0" * 64)
