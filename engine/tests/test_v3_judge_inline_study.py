"""The evaluator must check source IDs even without response metadata."""
from datetime import date
import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Citation, Prediction
from research.v3.unified.judge_sources import Source, SourceCatalog, canonical

DAY = date(2026, 12, 15)
NOTE = "F-LEARNING:section:1.2.3"
UNIT = "TH_CH02_SEC01_LAW"
CHAPTER = "TB_CH03_3.1.1_3.1.2"
EXERCISE = "PR_TMU_PLDC_CH3_QPPL"
OCR = "textbook_2023:GT298_CH03_P099_L009"
IDS = (NOTE, UNIT, CHAPTER, EXERCISE, OCR)


def evaluate(text, required=(), provided=()):
    catalog = SourceCatalog(Source(key, "academic", "Trích đoạn", None, None, True) for key in IDS)
    case = Case(id="study1", family_id="lesson1", question="Phân tích khái niệm quy phạm.",
                mode="GENERAL_THEORY", gold="Phần giải thích", required_sources=list(required),
                rubric=["Giải thích"], as_of=DAY)
    answer = Prediction(id=case.id, answer=text, citations=list(provided))
    return deterministic_check(case, answer, catalog)


@pytest.mark.parametrize("key", IDS)
def test_inline_study_id_is_verified_once_with_or_without_metadata(key):
    checks = evaluate(f"Giải thích bằng [{key.lower()}]. Xem lại {key}.", [key])
    assert (checks.recalled, checks.valid_citations) == (1, 1)
    assert checks.citations[0].source_id == canonical(key)
    assert not checks.critical
    assert evaluate(f"Giải thích bằng [{key}].", [key], [key]).citations == checks.citations


@pytest.mark.parametrize("key,tail", [
    (UNIT, ":section:1.2.3"), (EXERCISE, ":Chương 3"), (CHAPTER, ":56"),
    (OCR, ":GIÁO TRÌNH"), (NOTE, "0"), (NOTE, ".4"),
])
def test_spliced_labels_do_not_recall_their_parent(key, tail):
    checks = evaluate(f"Lập luận [{key}{tail}].", [key])
    assert checks.critical and checks.fabricated_sources == 1
    assert "missing_required_citation" in checks.failures and checks.recalled == 0


def test_same_code_in_metadata_does_not_erase_an_invalid_visible_claim():
    checks = evaluate(f"Tham khảo [{UNIT}] và [{UNIT}:II.1].", [UNIT], [UNIT])
    assert checks.recalled == 1 and checks.fabricated_sources == 1 and checks.critical


def test_visible_id_does_not_cancel_misquotation_in_metadata():
    checks = evaluate(f"Đã dẫn [{NOTE}].", [NOTE], [Citation(source_id=NOTE, quote="Không có")])
    assert checks.critical and checks.recalled == 0
    assert [c.status for c in checks.citations] == ["misquoted"]


@pytest.mark.parametrize("text", ["Mục 1.2.3 của giáo trình.", "Chủ thể có quyền yêu cầu.",
                                  "Tên nhãn MY_PR_FAKE, abcTH_CH02_SEC01_LAW"])
def test_normal_prose_is_not_a_citation(text):
    assert evaluate(text).citations == ()


def test_extremely_long_suffix_does_not_crash_or_turn_into_a_real_reference():
    checks = evaluate(f"[{UNIT}:" + "x" * 900 + "]", [UNIT])
    assert checks.critical and checks.recalled == 0
    assert len(checks.citations[0].source_id) <= 200
