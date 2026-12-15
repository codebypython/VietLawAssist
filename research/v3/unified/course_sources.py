"""Build a local course-evaluation corpus from the four owner-selected originals."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from hashlib import file_digest, sha256
from importlib.metadata import version
import io
import json
from math import log1p
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import unicodedata


SCHEMA = "vietlaw-course-corpus/1"
OUTPUTS = ("passages", "questions", "answers", "review")
OCR_DB_SHA256 = "89c1b3a598aa4243989600525a2c3f1b4f85af6139305c1792bf0095494e3cd7"
OCR_CORPUS_SHA256 = "29099c1eb77530ef441436d2dd1d22098218e9103cb68df925783200b896f705"
OCR_CHUNK_COUNT = 1348


@dataclass(frozen=True)
class Source:
    id: str
    filename: str
    sha256: str
    role: str
    origin: str


SOURCES = (
    Source(
        "COURSE-TEXTBOOK-2023",
        "pdf-giao-trinh-phap-luat-dai-cuong-nguyen-thi-tuyet-mai-nguyen-minh-thu-nguyen-thi-tuyet-nga-vo-thi-my-huongpdf.pdf",
        "021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff",
        "textbook_ocr",
        "Giáo trình Pháp luật đại cương, 2023, ISBN 978-604-73-9848-5",
    ),
    Source(
        "COURSE-SAMPLE-EXAMS",
        "[studocu.com] - Đề thi tự luận pháp luật đại cương có đáp án chi tiết.pdf",
        "47d8597c39451317fcb898ce2441e7fae62651fe7448837baa48957582bed064",
        "practice_exams",
        "Tài liệu chia sẻ qua StuDocu, bìa ghi Học viện Chính sách và Phát triển",
    ),
    Source(
        "COURSE-REVIEW-HUST",
        "[studocu.com] - Tự Luận Cuối Kỳ - Ôn Thi BT Tình Huống Pháp Luật Cơ Bản.pdf",
        "8625a17d501ead8e45babcd4dcdbeae18bdf3dbca9db7dcb522bf81b4757ed49",
        "study_guide",
        "Tài liệu chia sẻ qua StuDocu, bìa ghi Đại học Bách khoa Hà Nội",
    ),
    Source(
        "COURSE-EXERCISE-GUIDE",
        "MỘT SỐ DẠNG BÀI TẬP PHÁP LUẬT ĐẠI CƯƠNG.docx",
        "2b01b00704936a901da5cd25c69a689c3f2846a97e426ee396992b7d5a7c861e",
        "worked_exercise_guide",
        "Tài liệu Word trong thư mục được chỉ định, chưa xác thực tác giả hay đơn vị",
    ),
)


@dataclass(frozen=True)
class Anchor:
    kind: str
    page: int
    first: int
    last: int
    printed_page: int | None = None

    def to_dict(self) -> dict:
        if self.kind == "docx":
            return {"kind": "docx_block", "block": self.page,
                    "first_line": self.first, "last_line": self.last}
        data = {"kind": "pdf_text" if self.kind == "pdf" else "pdf_ocr",
                "page": self.page, "first_line": self.first, "last_line": self.last}
        if self.printed_page is not None:
            data["printed_page"] = self.printed_page
        return data


@dataclass(frozen=True)
class Line:
    anchor: Anchor
    text: str


WATERMARK = re.compile(
    r"^\s*(?:downloaded by\b|lOMoARcPSD\b|scan to open on\b"
    r"|studocu is not sponsored\b|(?:đã )?tải xuống bởi\b)", re.I,
)
EMAIL = re.compile(r"(?<![\w.+-])[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w-]|\.\w)")
PHONE = re.compile(r"(?<![\w.,])(?:\+84[\s.()-]*|0)[35789](?:[\s.()-]*\d){8}(?!\w|[.,]\d)")
ID_NUMBER = re.compile(
    r"(\b(?:CCCD|CMND|căn cước(?: công dân)?|chứng minh nhân dân|hộ chiếu)"
    r"(?:\s+số)?\s*[:#]?\s*)([A-Z]{0,2}\d{7,12})(?!\d)", re.I,
)
HISTORICAL = re.compile(
    r"\b(?:BLDS|BLHS|Bộ luật Dân sự|Bộ luật Hình sự)"
    r"\s*(?:(?:năm|1999\s+sửa đổi)\s+)?(?:1985|1995|1999|2005|2009)\b", re.I,
)
STATUTE = re.compile(r"\b(?:Điều\s+\d+|BLDS|BLHS|Bộ luật (?:Dân sự|Hình sự))\b", re.I)
EXAM_HEADING = re.compile(r"^đề\s+số\s+0*(\d+)\s*[:.]?\s*$", re.I)
QUESTION = re.compile(r"^câu\s+0*(\d+)\s*[:.)]\s*", re.I)
ANSWER = re.compile(r"^(?:đáp án|lời giải|bài giải|giải)(?:\s*[:.]\s*|\s*$)", re.I)
EXAMPLE = re.compile(r"(?:\b(?:vd|ví dụ)\s*:|\btình huống (?=\d|:))", re.I)
TEXTBOOK_EXERCISE = re.compile(
    r"^\s*(?:(?:câu hỏi (?:ôn tập|thảo luận)|bài tập|đáp án|lời giải)\b|câu\s+\d+\s*[:.)])",
    re.I | re.M,
)
BIRTH = re.compile(r"(?P<name>[^\W\d_]+)\s*[\s,(]*\bsinh\s+năm\s+(?P<year>\d{4})\b", re.I)
EVENT_DATE = re.compile(r"\bngày\s+\d{1,2}/\d{1,2}/(\d{4})\b", re.I)


def sanitize_lines(lines: list[Line]) -> list[Line]:
    cleaned = []
    for line in lines:
        text = unicodedata.normalize("NFC", line.text)
        if WATERMARK.match(text):
            continue
        text = "".join(
            char for char in text
            if char in "\n\t" or unicodedata.category(char) not in ("Cc", "Cf")
        )
        text = EMAIL.sub("[email đã ẩn]", text)
        text = PHONE.sub("[số điện thoại đã ẩn]", text)
        text = ID_NUMBER.sub(r"\1[số định danh đã ẩn]", text)
        if text.strip():
            cleaned.append(Line(line.anchor, text.strip()))
    return cleaned


def text_flags(text: str) -> list[str]:
    flags = []
    if HISTORICAL.search(text):
        flags.append("historical_law_reference")
    if STATUTE.search(text):
        flags.append("effective_date_unverified")
    return flags


def age_conflicts(question: str, answer: str) -> list[dict]:
    """Check a single dated event and identified year of birth against a claimed age."""
    dates = {int(year) for year in EVENT_DATE.findall(question)}
    birth_years = {(m.group("name"), int(m.group("year"))) for m in BIRTH.finditer(question)}
    if len(dates) != 1 or len(birth_years) != 1:
        return []
    event_year = next(iter(dates))
    (name, birth_year), = birth_years
    if birth_year > event_year:
        return []
    ages = {
        int(value)
        for value in re.findall(rf"\b{re.escape(name)}\s+(\d{{1,3}})\s+tuổi\b", answer, re.I)
    }
    return [
        {"type": "age_conflict", "event_year": event_year, "birth_year": birth_year, "claimed_age": age}
        for age in sorted(ages)
        if age not in (event_year - birth_year, event_year - birth_year - 1)
    ]


def digest_text(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _anchors(lines: list[Line]) -> list[dict]:
    ranges: dict[tuple[str, int, int | None], tuple[int, int]] = {}
    for line in lines:
        anchor = line.anchor
        key = (anchor.kind, anchor.page, anchor.printed_page)
        previous_first, previous_last = ranges.get(key, (anchor.first, anchor.last))
        ranges[key] = min(previous_first, anchor.first), max(previous_last, anchor.last)
    return [
        Anchor(kind, page, first, last, printed).to_dict()
        for (kind, page, printed), (first, last) in ranges.items()
    ]


def record(source: Source, kind: str, lines: list[Line], *, ref: str, flags=(), **extra) -> dict:
    text = "\n".join(line.text for line in lines)
    if not text.strip():
        raise ValueError(f"Empty course record {source.id}/{ref}")
    return {
        "id": f"{source.id}:{kind}:{ref}",
        "source_id": source.id,
        "text": text,
        "text_sha256": digest_text(text),
        "locator": {"anchors": _anchors(lines), **extra.pop("locator_extra", {})},
        "flags": sorted(set((*flags, *text_flags(text)))),
        **extra,
    }


def _remaining(line: Line, match: re.Match) -> list[Line]:
    tail = line.text[match.end():].strip()
    return [Line(line.anchor, tail)] if tail else []


def _pair(
    result: dict[str, list[dict]], source: Source, ref: str,
    question: list[Line], answer: list[Line], *, flags=(),
) -> None:
    if not question or not answer:
        if question or answer:
            result["review"].append(record(
                source, "review", question + answer, ref=ref,
                flags=("undetermined_answer_boundary", *flags),
            ))
        return
    q = record(source, "questions", question, ref=ref, flags=flags)
    answer_text = "\n".join(line.text for line in answer)
    age_issues = age_conflicts(q["text"], answer_text)
    answer_flags = {"answer_key_unverified", *flags}
    if age_issues:
        answer_flags.add("source_answer_conflict")
    a = record(source, "answers", answer, ref=ref, flags=answer_flags,
               question_id=q["id"], issues=age_issues)
    result["questions"].append(q)
    result["answers"].append(a)


def parse_exam(source: Source, lines: list[Line]) -> dict[str, list[dict]]:
    result = defaultdict(list)
    question: list[Line] = []
    answer: list[Line] = []
    exam_no = question_no = None
    in_answer = False

    def flush() -> None:
        if exam_no is not None and question_no is not None:
            _pair(result, source, f"D{exam_no}-C{question_no}", question, answer)
        question.clear()
        answer.clear()

    for line in lines:
        if marker := EXAM_HEADING.fullmatch(line.text):
            flush()
            exam_no, question_no = int(marker.group(1)), None
            in_answer = False
        elif marker := QUESTION.match(line.text):
            flush()
            if exam_no is None:
                raise ValueError("Question precedes exam heading")
            question_no = int(marker.group(1))
            question.append(line)
            in_answer = False
        elif question_no is not None:
            if marker := ANSWER.match(line.text):
                in_answer = True
                answer.extend(_remaining(line, marker))
            elif in_answer:
                answer.append(line)
            else:
                question.append(line)
    flush()
    return dict(result)


def parse_review_guide(source: Source, lines: list[Line]) -> dict[str, list[dict]]:
    result = defaultdict(list)
    pending: list[Line] = []
    example = False

    def flush() -> None:
        if pending:
            kind = "review" if example else "passages"
            first = pending[0].anchor
            flags = ("mixed_example_and_explanation",) if example else ()
            result[kind].append(record(source, kind, pending, ref=f"P{first.page}-L{first.first}", flags=flags))
        pending.clear()

    for line in lines:
        boundary = re.match(r"^(?:dạng\s+\d+\s*:|bài tập về lỗi|[+]\))", line.text, re.I)
        is_example = bool(EXAMPLE.search(line.text))
        if boundary or (is_example and not example):
            flush()
            example = False
        example = example or is_example
        pending.append(line)
    flush()
    return dict(result)


def parse_exercise_guide(source: Source, lines: list[Line]) -> dict[str, list[dict]]:
    """Split the verified DOCX at its method headings and explicit example/answer labels."""
    result = defaultdict(list)
    headings = (
        "Phân tích cấu trúc quy phạm pháp luật",
        "Phân tích cơ cấu của quan hệ pháp luật",
        "Các dạng bài tập về vi phạm pháp luật",
    )
    groups: list[list[Line]] = []
    for line in lines:
        if any(line.text.startswith(heading) for heading in headings):
            groups.append([])
        if groups:
            groups[-1].append(line)
    if len(groups) != len(headings):
        raise ValueError("Exercise-guide structure differs from the reviewed source")

    for number, group in enumerate(groups, 1):
        example = next((i for i, line in enumerate(group)
                        if re.match(r"^(?:một số bài tập ví dụ|ví dụ)", line.text, re.I)), None)
        if example is None:
            raise ValueError("Exercise-guide example heading missing")
        result["passages"].append(record(source, "passages", group[:example], ref=f"M{number}"))
        cases = group[example + 1:]
        if number < 3:
            starts = [i for i, line in enumerate(cases) if re.match(r"^\d+/\s", line.text)]
            answer_pattern = re.compile(r"^(?:giả định|chủ thể)\s*:", re.I)
            if not starts or starts[0] != 0:
                raise ValueError("Exercise-guide numbering is unexpected")
        else:
            starts = [0]
            answer_pattern = re.compile(r"^giải\s*[:.]?\s*$", re.I)
        for case_no, (begin, end) in enumerate(zip(starts, (*starts[1:], len(cases))), 1):
            case = cases[begin:end]
            marker = next((i for i, line in enumerate(case) if answer_pattern.match(line.text)), len(case))
            if number == 3:
                answer = case[marker + 1:]
            else:
                answer = case[marker:]
            flags = ("named_case_review",) if number == 3 else ()
            _pair(result, source, f"M{number}-C{case_no}", case[:marker], answer, flags=flags)
    return dict(result)


def _docx_lines(data: bytes) -> list[Line]:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(io.BytesIO(data))
    lines = []
    for block_no, element in enumerate(document.element.body.iterchildren(), 1):
        if element.tag == qn("w:p"):
            block_lines = Paragraph(element, document).text.splitlines()
        elif element.tag == qn("w:tbl"):
            block_lines = []
            for row in Table(element, document).rows:
                # _tc is the OOXML cell element, used to avoid duplicating merged cells.
                seen = set()
                entries = []
                for cell in row.cells:
                    if cell._tc not in seen:
                        entries.append(" ".join(cell.text.splitlines()))
                        seen.add(cell._tc)
                block_lines.append(" | ".join(entries))
        else:
            continue
        lines.extend(
            Line(Anchor("docx", block_no, i, i), part) for i, part in enumerate(block_lines, 1)
        )
    return sanitize_lines(lines)


def _pdf_lines(data: bytes, page_count: int) -> list[Line]:
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(data))
    if len(pdf.pages) != page_count:
        raise ValueError("Unexpected number of course PDF pages")
    lines = []
    # Page 1 attributes the two shared compilations and includes an account watermark.
    for number, page in enumerate(pdf.pages, 1):
        if number == 1:
            continue
        lines.extend(
            Line(Anchor("pdf", number, i, i), part)
            for i, part in enumerate((page.extract_text() or "").splitlines(), 1)
        )
    return sanitize_lines(lines)


def read_ocr(source: Source, path: Path) -> dict[str, list[dict]]:
    if digest_file(path) != OCR_DB_SHA256:
        raise ValueError("OCR database SHA-256 differs from the verified edition")
    result = defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        metadata = dict(db.execute("SELECT key,value FROM corpus_metadata"))
        for key, expected in (("source_sha256", source.sha256), ("corpus_sha256", OCR_CORPUS_SHA256),
                              ("schema_version", "textbook-c/1.0")):
            if metadata.get(key) != expected:
                raise ValueError(f"Verified OCR metadata differs: {key}")
        spans = defaultdict(list)
        for key, page, printed, first, last, confidence in db.execute(
            "SELECT s.chunk_id,s.pdf,s.printed,s.first_line,s.last_line,p.confidence "
            "FROM spans AS s JOIN pages AS p ON p.pdf=s.pdf ORDER BY s.chunk_id,s.pdf"
        ):
            spans[key].append((Anchor("ocr", page, first, last, printed), confidence))
        chunks = db.execute(
            "SELECT t.chunk_id,t.content,p.section,p.sha256,p.review "
            "FROM textbook_chunks AS t LEFT JOIN provenance AS p USING(chunk_id) ORDER BY t.chunk_id"
        ).fetchall()
        if len(chunks) != OCR_CHUNK_COUNT:
            raise ValueError("Unexpected number of textbook chunks")
        for key, raw, section, raw_pin, reviewed in chunks:
            if not spans[key] or not raw or not section or digest_text(raw) != raw_pin:
                raise ValueError(f"Missing or changed OCR provenance: {key}")
            flags = []
            if reviewed != "image_checked_by_C":
                flags.append("ocr_needs_image_review")
            if any(score is None or score < 85 for _, score in spans[key]):
                flags.append("ocr_low_confidence")
            lines = sanitize_lines([Line(spans[key][0][0], raw)])
            if not lines:
                raise ValueError(f"OCR chunk has no text after sanitization: {key}")
            kind = "review" if TEXTBOOK_EXERCISE.search(lines[0].text) else "passages"
            if kind == "review":
                flags.append("unclassified_textbook_exercise")
            entry = record(source, kind, lines, ref=key, flags=flags,
                           locator_extra={"section": section})
            entry["locator"]["anchors"] = [anchor.to_dict() for anchor, _ in spans[key]]
            result[kind].append(entry)
    if digest_file(path) != OCR_DB_SHA256:
        raise ValueError("Verified OCR database changed during extraction")
    return dict(result)


def extract(source: Source, data: bytes, ocr: Path) -> dict[str, list[dict]]:
    match source.role:
        case "textbook_ocr":
            return read_ocr(source, ocr)
        case "practice_exams":
            return parse_exam(source, _pdf_lines(data, 17))
        case "study_guide":
            return parse_review_guide(source, _pdf_lines(data, 6))
        case "worked_exercise_guide":
            return parse_exercise_guide(source, _docx_lines(data))
        case _:
            raise ValueError(f"Unknown source role: {source.role}")


def _canonical(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def build(course_dir: Path, ocr: Path, output: Path) -> dict:
    course_dir, ocr, output = course_dir.resolve(strict=True), ocr.resolve(strict=True), output.resolve()
    if output.exists():
        raise FileExistsError("Output bundle already exists")
    if output.is_relative_to(course_dir):
        raise ValueError("Place the generated bundle outside the directory with the course originals")
    if digest_file(ocr) != OCR_DB_SHA256:
        raise ValueError("OCR database SHA-256 differs from the verified edition")

    all_rows = {key: [] for key in OUTPUTS}
    sources = []
    for source in SOURCES:
        path = course_dir / source.filename
        if path.resolve(strict=True).parent != course_dir or path.is_symlink():
            raise ValueError(f"Course original resolves outside its expected root: {source.id}")
        data = path.read_bytes()
        if sha256(data).hexdigest() != source.sha256:
            raise ValueError(f"Course original SHA-256 differs: {source.id}")
        source_rows = extract(source, data, ocr)
        if not source_rows or set(source_rows) - set(OUTPUTS):
            raise ValueError(f"Unexpected extraction result: {source.id}")
        for kind, rows in source_rows.items():
            all_rows[kind].extend(rows)
        sources.append({
            "id": source.id,
            "filename": source.filename,
            "source_sha256": source.sha256,
            "bytes": len(data),
            "role": source.role,
            "origin": source.origin,
            "official_dut_exam": False,
            "counts": {kind: len(rows) for kind, rows in source_rows.items()},
        })

    artifacts = {}
    manifest = {
        "schema": SCHEMA, "scope": "local_academic_evaluation",
        "publication_authorized": False,
        "sources": sources, "artifacts": artifacts,
        "answers_storage": "grading_only",
        "review_storage": "inspection_only",
        "ocr_db_sha256": OCR_DB_SHA256, "ocr_corpus_sha256": OCR_CORPUS_SHA256,
        "extractors": {"pypdf": version("pypdf"), "python-docx": version("python-docx")},
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".course-build-", dir=output.parent) as tmp:
        staging = Path(tmp) / "bundle"
        staging.mkdir()
        for kind, rows in all_rows.items():
            filename = kind + ".jsonl"
            data = "".join(_canonical(row) for row in rows).encode("utf-8")
            (staging / filename).write_bytes(data)
            artifacts[filename] = {"sha256": sha256(data).hexdigest(), "count": len(rows), "bytes": len(data)}
        (staging / "manifest.json").write_bytes(_canonical(manifest).encode("utf-8"))
        verify(staging)
        staging.rename(output)
    return manifest


def _load_manifest(bundle: Path, manifest_sha256: str | None) -> dict:
    manifest_path = bundle / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Unexpected manifest link")
    raw = manifest_path.read_bytes()
    if manifest_sha256 is not None and sha256(raw).hexdigest() != manifest_sha256:
        raise ValueError("Course manifest SHA-256 differs")
    manifest = json.loads(raw)
    expected_sources = {
        source.id: (source.filename, source.sha256, source.role, source.origin, False)
        for source in SOURCES
    }
    observed_sources = {
        item["id"]: (item["filename"], item["source_sha256"], item["role"],
                     item["origin"], item["official_dut_exam"])
        for item in manifest["sources"]
    }
    if (
        manifest.get("schema") != SCHEMA
        or manifest.get("scope") != "local_academic_evaluation"
        or manifest.get("publication_authorized") is not False
        or manifest.get("answers_storage") != "grading_only"
        or manifest.get("review_storage") != "inspection_only"
        or observed_sources != expected_sources
        or any(item["official_dut_exam"] is not False for item in manifest["sources"])
        or len(manifest["sources"]) != len(expected_sources)
        or manifest.get("ocr_db_sha256") != OCR_DB_SHA256
        or manifest.get("ocr_corpus_sha256") != OCR_CORPUS_SHA256
        or set(manifest["artifacts"]) != {kind + ".jsonl" for kind in OUTPUTS}
    ):
        raise ValueError("Unexpected course manifest")
    return manifest


def _read_records(bundle: Path, manifest: dict, kind: str):
    filename = kind + ".jsonl"
    path = bundle / filename
    if path.is_symlink():
        raise ValueError(f"Unexpected course data link: {filename}")
    data = path.read_bytes()
    artifact = manifest["artifacts"][filename]
    if sha256(data).hexdigest() != artifact["sha256"] or len(data) != artifact["bytes"]:
        raise ValueError(f"Course artifact differs: {filename}")
    rows = data.splitlines()
    if len(rows) != artifact["count"]:
        raise ValueError(f"Unexpected course record count: {filename}")
    known_sources = {item["id"] for item in manifest["sources"]}
    seen = set()
    for line in rows:
        row = json.loads(line)
        row_id, source_id = row["id"], row["source_id"]
        if (
            source_id not in known_sources or row_id in seen
            or not row_id.startswith(f"{source_id}:{kind}:")
            or not row["text"].strip() or digest_text(row["text"]) != row["text_sha256"]
            or not row["locator"]["anchors"]
        ):
            raise ValueError(f"Invalid course record in {filename}")
        seen.add(row_id)
        yield row


def verify(bundle: Path, *, manifest_sha256: str | None = None) -> dict:
    manifest = _load_manifest(bundle, manifest_sha256)
    questions = {}
    answered = set()
    counts: dict[str, Counter] = defaultdict(Counter)
    for kind in OUTPUTS:
        for row in _read_records(bundle, manifest, kind):
            row_id, source_id = row["id"], row["source_id"]
            counts[source_id][kind] += 1
            if kind == "questions":
                questions[row_id] = source_id
            elif kind == "answers":
                question_id = row.get("question_id")
                if questions.get(question_id) != source_id or question_id in answered:
                    raise ValueError("Invalid answer to question link")
                answered.add(question_id)
    if set(questions) != answered or any(
        item["counts"] != dict(counts[item["id"]]) for item in manifest["sources"]
    ):
        raise ValueError("Course manifest counts or answer links differ")
    return manifest


STOP_WORDS = frozenset(
    "la va hay cua cho thi tu sau nay cho trong cac theo nhung ve voi co "
    "khong mot tai gi nao duoc de neu khi nhu tren thi hay".split()
)


def _terms(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return [word for word in re.findall(r"[^\W_]+", folded)
            if word not in STOP_WORDS and len(word) > 1]


def search_passages(
    bundle: Path, query: str, *, manifest_sha256: str, limit: int = 8,
    require_image_review: bool = False,
) -> list[dict]:
    """Rank local source passages. This reader never opens the other partitions."""
    if not 1 <= limit <= 30 or not re.fullmatch(r"[0-9a-f]{64}", manifest_sha256):
        raise ValueError("Set a manifest SHA-256 and a result limit between 1 and 30")
    manifest = _load_manifest(bundle, manifest_sha256)
    terms = set(_terms(query))
    if not terms:
        return []
    candidates = []
    document_frequency: Counter = Counter()
    for row in _read_records(bundle, manifest, "passages"):
        if ("ocr_low_confidence" in row["flags"]
                or require_image_review and "ocr_needs_image_review" in row["flags"]):
            continue
        words = _terms(row["text"])
        counts = Counter(words)
        shared = terms.intersection(counts)
        document_frequency.update(shared)
        candidates.append((row, len(words), counts, shared))
    if not candidates:
        return []
    average_length = sum(length for _, length, _, _ in candidates) / len(candidates) or 1
    weights = {term: log1p((len(candidates) - freq + 0.5) / (freq + 0.5))
               for term, freq in document_frequency.items()}
    ranked = []
    for row, length, counts, shared in candidates:
        if not shared:
            continue
        normalization = 1.2 * (0.25 + 0.75 * length / average_length)
        score = sum(weights[term] * counts[term] / (counts[term] + normalization)
                    for term in sorted(shared))
        ranked.append((score, row))
    return [row for _, row in sorted(ranked, key=lambda hit: (-hit[0], hit[1]["id"]))[:limit]]



def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    builder = actions.add_parser("build")
    builder.add_argument("--course-dir", required=True, type=Path)
    builder.add_argument("--ocr-db", required=True, type=Path)
    builder.add_argument("--output", required=True, type=Path)
    verifier = actions.add_parser("verify")
    verifier.add_argument("--bundle", required=True, type=Path)
    verifier.add_argument("--manifest-sha256")
    searcher = actions.add_parser("search")
    searcher.add_argument("--bundle", required=True, type=Path)
    searcher.add_argument("--manifest-sha256", required=True)
    searcher.add_argument("--query", required=True)
    searcher.add_argument("--limit", type=int, default=8)
    searcher.add_argument("--require-ocr-image-review", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "build":
            result = build(args.course_dir, args.ocr_db, args.output)
            bundle = args.output
        elif args.command == "verify":
            result = verify(args.bundle, manifest_sha256=args.manifest_sha256)
            bundle = args.bundle
        else:
            rows = search_passages(
                args.bundle, args.query, manifest_sha256=args.manifest_sha256, limit=args.limit,
                require_image_review=args.require_ocr_image_review,
            )
            for row in rows:
                print(_canonical(row), end="")
            return
    except (ValueError, OSError, KeyError, TypeError, ImportError, sqlite3.DatabaseError) as error:
        parser.exit(2, f"Course corpus: {error}\n")
    print(_canonical({
        "scope": result["scope"],
        "manifest_sha256": digest_file(bundle / "manifest.json"),
        "record_counts": {key: value["count"] for key, value in result["artifacts"].items()},
    }), end="")


if __name__ == "__main__":
    main()
