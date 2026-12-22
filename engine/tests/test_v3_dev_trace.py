from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from research.v3.unified import dev_trace


CASE = {
    "id": "d80-synthetic",
    "family_id": "family-synthetic",
    "question": "Nêu các hình thức thực hiện pháp luật.",
    "as_of": "2026-12-14",
    "mode": "GENERAL_THEORY",
}


def test_projection_only_accepts_dispatch_fields_and_canonical_dates():
    assert dev_trace.validate_cases([CASE]) == [CASE]
    for changed in (
        {**CASE, "oracle": {"value": 10}},
        {**CASE, "as_of": "20261214"},
        {**CASE, "mode": "AUTO"},
        {**CASE, "question": "  "},
    ):
        with pytest.raises(ValueError):
            dev_trace.validate_cases([changed])
    with pytest.raises(ValueError):
        dev_trace.validate_cases([CASE, {**CASE, "id": "different-id"}])


def test_packed_context_and_solver_data_are_read_from_the_draft_prompt():
    draft = [
        {"role": "system", "content": "Hướng dẫn"},
        {"role": "user", "content": """{
        "cau_hoi":"Tình huống A",
        "can_cu_truy_xuat":"[Điều 644] Nội dung đã cắt",
        "ket_qua_bo_giai":{"phan_so":"2/3"},
        "du_kien_doi_chieu":"Giả định A",
        "gia_dinh":["Hợp đồng còn hiệu lực"]
        }"""},
    ]
    expected = (
        "[Điều 644] Nội dung đã cắt",
        {"ket_qua_bo_giai": {"phan_so": "2/3"}, "du_kien_doi_chieu": "Giả định A",
         "gia_dinh": ["Hợp đồng còn hiệu lực"]},
    )
    assert dev_trace.packed_data(draft) == expected
    repaired = [*deepcopy(draft), {"role": "user", "content": '{"ban_nhap_can_sua":"Sai"}'}]
    assert dev_trace.packed_data(repaired) == expected
    with pytest.raises(ValueError):
        dev_trace.packed_data(draft[:1])


def test_observation_preserves_every_http_result_and_does_not_spoof_a_model_answer():
    key = "bcd8ca77-ad3b-473c-9212-dbbcdc14e9be"
    assert UUID(key).version == 4
    telemetry = {"outcome": "error", "model_attempted": True}
    attempt = {"text": None, "finish_reason": None, "max_tokens": 2048}
    result = dev_trace.observation(CASE, key, 503, {
        "telemetry": telemetry, "answer": "Mô hình chưa trả lời.", "error": {"code": "LLM_TIMEOUT"}
    }, [attempt], "nguồn A", {"ket_qua_bo_giai": None})
    assert result["draft"] is result["repair"] is None
    assert result["model_attempts"] == 1 and result["http"] == 503
    assert result["final"] == "Mô hình chưa trả lời." and result["error"] == "LLM_TIMEOUT"
    assert result["telemetry"] == telemetry
    empty = dev_trace.observation(CASE, key, 422, {}, [], "", None)
    assert empty["final"] is None and empty["model_attempts"] == 0 and empty["error"] == "HTTP_422"
    clarify = dev_trace.observation(CASE, key, 200, {
        "telemetry": {"outcome": "clarification", "model_attempted": False}, "answer": "Cần ngày giao kết."
    }, [], "", None)
    assert clarify["final"] == "Cần ngày giao kết." and clarify["status"] == "clarification"



def test_observation_counts_cited_ids_and_discards_uncited_retrieved_sources():
    result = dev_trace.observation(CASE, "id", 200, {
        "answer": "Nội dung HLP-009 và Điều 644 BLDS năm 2015.",
        "telemetry": {"answer_source": "llm", "model_eligible": True},
        "provenance": {
            "statutory_hits": [{"doc_id": "BLDS2015_D645"}],
            "claim_links": [{"source_id": "BLDS2015_D644", "clause_number": 1, "point": "a"}],
            "verified_parts": {
                "source_ids": ["BLDS2015_D644", "BLDS2015_D651", "BLDS2015_D644"],
                "textbook_ids": ["HLP-009", "HLP-00", "HLP-011"],
            },
        },
    }, [], "", None)
    assert result["citations"] == ["BLDS2015_D644_K1_Pa", "HLP-009"]
    assert result["answer_source"] == "llm" and result["model_eligible"] is True


@pytest.mark.parametrize(("answer", "cited"), [
    ("Theo F-LEARNING:section:2.3.1.", True),
    ("Theo f-learning:section:2.3.1 và F-LEARNING:section:2.3.1.", True),
    ("Theo F-LEARNING:section:2.3.10.", False),
    ("Theo F-LEARNING:section:2.3.1.1.", False),
    ("Theo F-LEARNING:section:2.3.1.signature.", False),
    ("Theo khác:F-LEARNING:section:2.3.1.", False),
])
def test_observation_counts_study_notes_before_sentence_punctuation(answer, cited):
    note_id = "F-LEARNING:section:2.3.1"
    result = dev_trace.observation(CASE, "id", 200, {
        "answer": answer, "provenance": {"verified_parts": {"textbook_ids": [note_id]}},
    }, [], "", None)
    assert result["citations"] == ([note_id] if cited else [])


def test_package_environment_accepts_namespace_from_same_verified_package_only(tmp_path, monkeypatch):
    runtime = tmp_path / "package"
    # Other test modules import the checkout during collection. Isolate this module registry.
    isolated = SimpleNamespace(modules={}, path=[])
    monkeypatch.setattr(dev_trace, "sys", isolated)
    module = f"{dev_trace.APP_NAMESPACE}.artificial_namespace"
    monkeypatch.setitem(isolated.modules, module, SimpleNamespace(
        __path__=[str(runtime / "VietLawAssist_Cloud_V2" / "artificial_namespace")],
    ))
    with dev_trace.package_environment(runtime, {}):
        assert str(runtime) in isolated.path
    monkeypatch.setitem(isolated.modules, module, SimpleNamespace(__path__=[str(tmp_path / "wrong")]))
    with pytest.raises(RuntimeError, match="fresh Python process"):
        with dev_trace.package_environment(runtime, {}):
            pytest.fail("loaded an unrelated backend namespace")


@pytest.mark.parametrize("source_id", [
    "TH_CH04_SEC03_QHPL_ELEMENTS",
    "TB_CH03_3.1.1_3.1.2",
    "PR_TMU_PLDC_CH3_QPPL",
    "textbook_2023:GT298_CH03_P099_L009",
])
@pytest.mark.parametrize(("pattern", "expected"), [
    ("Theo {}.", True),
    ("Theo {}. Đoạn sau có ví dụ.", True),
    ("Theo {}.suffix", False),
    ("Theo {}_extension.", False),
    ("Theo sai:{}.", False),
])
def test_observation_keeps_complete_lesson_code_before_period(source_id, pattern, expected):
    trace = dev_trace.observation(CASE, "id", 200, {
        "answer": pattern.format(source_id),
        "provenance": {"verified_parts": {"textbook_ids": [source_id]}},
    }, [], "", None)
    assert trace["citations"] == ([source_id] if expected else [])
