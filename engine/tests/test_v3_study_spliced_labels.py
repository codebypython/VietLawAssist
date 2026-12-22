"""Study codes copied by the model must stay bound to one complete source label."""
import json

import pytest

from engine.tests.test_v3_chat import body, db, server
from engine.tests.test_v3_study_links import ANSWER, QUESTION, NOTE_ID, add_study_note, doc
from VietLawAssist_Cloud_V2.backend import v3_chat

COURSE = "TH_CH04_SEC03_QHPL_ELEMENTS"
BOOK = "TB_CH03_3.1.1_3.1.2"
OCR = "textbook_2023:GT298_CH03_P099_L009"
HANDOUT = "PR_TMU_PLDC_CH3_QPPL"


@pytest.mark.parametrize("key,suffix", [
    (COURSE, ":section:3.4"),
    (BOOK, ":45"),
    (OCR, ":GIÁO TRÌNH"),
    (HANDOUT, ":Chương 3"),
    (COURSE.lower(), ":II.1"),
])
def test_repair_points_to_whole_issued_label_without_accepting_spliced_code(key, suffix):
    canonical = key if key != COURSE.lower() else COURSE
    sources = [doc(canonical), doc()]
    draft = f"{ANSWER} [{key}{suffix}] [{NOTE_ID}]"
    assert v3_chat.check_study_references(draft, sources) == ([NOTE_ID], True)
    issue = v3_chat.study_reference_issue(draft, sources, set())
    assert f"[{canonical}]" in issue
    assert suffix not in issue
    assert "đối chiếu" in issue
    assert v3_chat.study_reference_issue(f"{ANSWER} [{canonical}]", sources, set()) is None


@pytest.mark.parametrize("source,claim", [
    (doc(COURSE), COURSE + "_UNKNOWN:section:3"),
    (doc(COURSE, content=" "), COURSE + ":1"),
    (doc(COURSE, doc_type="article"), COURSE + ":1"),
    (doc(COURSE), HANDOUT + ":2"),
    (doc(), NOTE_ID + "0"),
    (doc(), NOTE_ID + ":also"),
    (doc(BOOK), BOOK + ".3"),
    (doc(COURSE), COURSE + ".extra"),
])
def test_no_guess_from_similar_ids_or_unusable_sources(source, claim):
    issue = v3_chat.study_reference_issue(f"[{claim}]", [source], set())
    assert issue == "Chỉ ghi mã học liệu nguyên vẹn từ căn cứ đã cấp."


def test_only_trusted_labels_are_quoted_once_and_the_repair_remains_bounded():
    draft = " ".join(f"[{key}:INJECT]" for key in [COURSE, COURSE, BOOK, HANDOUT, OCR])
    issue = v3_chat.study_reference_issue(draft, [doc(k) for k in [COURSE, BOOK, HANDOUT, OCR]], set())
    assert "INJECT" not in issue
    assert issue.count(f"[{COURSE}]") == 1
    assert f"[{BOOK}]" in issue and f"[{HANDOUT}]" in issue
    assert f"[{OCR}]" not in issue


@pytest.mark.parametrize("succeeds", [True, False])
def test_chat_retry_rebuilds_from_sources_without_posthoc_citation_replacement(server, monkeypatch, succeeds):
    client, worker = server
    add_study_note(client, monkeypatch, required=False, source_id=COURSE)
    wrong = f"{ANSWER} [{COURSE}:section:3.4]"
    correct = f"{ANSWER} [{COURSE}]"
    worker.drafts = [wrong, correct if succeeds else wrong]
    payload = body(QUESTION, archetype_mode="GENERAL_THEORY", as_of="2026-12-14")
    response = client.post("/api/v1/chat", json=payload).json()
    assert len(worker.calls) == 2
    retry = json.loads(worker.calls[1][-1]["content"])
    assert retry["ban_nhap_can_sua"] == ""
    assert ":section:3.4" not in retry["yeu_cau_doi_chieu"]
    assert "mã gốc" in retry["yeu_cau_doi_chieu"]
    assert wrong not in response["answer"]
    if succeeds:
        assert response["answer"] == correct
        assert response["provenance"]["answer_source"] == "llm_repaired"
        assert response["provenance"]["verified_parts"]["textbook_ids"] == [COURSE]
    else:
        assert response["provenance"]["answer_source"] != "llm_repaired"
        assert COURSE not in response["provenance"]["verified_parts"].get("textbook_ids", [])
