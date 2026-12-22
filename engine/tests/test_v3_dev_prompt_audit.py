import json
from types import SimpleNamespace
from pathlib import Path

import pytest
from research.v3.unified import dev_prompt_audit as audit


def frames(context, *, history=(), repair=False):
    base = [{"role": "system", "content": "Hướng dẫn và barem"},
            {"role": "user", "content": json.dumps({
                "cau_hoi": "Bài giả",
                "can_cu_truy_xuat": context,
                "ngu_canh_da_xac_minh": list(history),
                "ket_qua_bo_giai": {"ket_qua": "Kết quả giả"},
                "du_kien_doi_chieu": "Dữ kiện giả",
            }, ensure_ascii=False)}]
    if repair:
        base.append({"role": "user", "content": json.dumps({
            "cau_hoi": "Bài giả",
            "ban_nhap_can_sua": "Nguồn GHOST99 và BLDS2015:651.3.a",
            "yeu_cau_doi_chieu": "Đối chiếu",
        })})
    return base


def test_passage_is_required_for_clause_or_point_and_pdf_label_is_preserved():
    context = (
        "[Nguồn BLDS2015_D651]\n[BLDS2015 | Điều 651]\nĐiều 651\n"
        "Khoản 1. Quy định chung.\n"
        "a) Vợ, chồng.\nb) Cha, mẹ.\n"
        "Khoản 2. Quy định khác.\n"
        "\n\n---\n\n[Nguồn GT123 | PDF 14, trang in 10 | Học liệu dùng để giải thích lý luận]\n"
        "Tài liệu giả.\nGhi nhắc riêng [Nguồn GHOST99]"
    )
    blocks = audit.source_blocks(context)
    assert list(blocks) == ["BLDS2015_D651", "GT123"]
    assert audit.covered(blocks, "BLDS2015:651")
    assert audit.covered(blocks, "BLDS2015:651.1.a")
    assert audit.covered(blocks, "BLDS2015_D651.2")
    assert not audit.covered(blocks, "BLDS2015:651.2.a")
    assert not audit.covered(blocks, "GHOST99")


def test_worker_measures_full_chat_and_repair_without_storing_text():
    token_lengths = []
    def tokens(messages):
        token_lengths.append(len(messages))
        return len(messages) * 100

    context = "[Nguồn GT123 | PDF 14]\nTrích đoạn giả"
    drafts = frames(context, history=[{"role": "user", "content": "Nguồn GHOST99"}])
    repairs = frames(context, history=[{"role": "user", "content": "Nguồn GHOST99"}], repair=True)
    observer = audit.PromptObserver(tokens)
    observer.capture("request1", 1, drafts, 2048)
    observer.capture("request1", 2, repairs, 2048)
    trace = observer.project("request1", ("GT123", "GHOST99"))
    assert token_lengths == [2, 3]
    assert [r["sources"] for r in trace] == [["GT123"], ["GT123"]]
    assert [r["required_matched"] for r in trace] == [["GT123"], ["GT123"]]
    assert [r["required_matched_direct"] for r in trace] == [["GT123"], ["GT123"]]
    assert [r["prompt_tokens"] for r in trace] == [200, 300]
    assert all(r["trusted_history_turns"] == 1 and r["solver_anchor"] for r in trace)
    assert len({r["context_sha256"] for r in trace}) == 1
    assert len({r["prompt_sha256"] for r in trace}) == 2
    serialized = json.dumps(trace, ensure_ascii=False)
    assert not any(word in serialized for word in ("Trích đoạn giả", "Bài giả", "GHOST99", "Dữ kiện giả"))


@pytest.mark.parametrize("change", ["context", "system", "oversize", "sequence", "untagged", "reserve"])
def test_worker_rejects_unbound_repair_or_token_drift(change):
    observer = audit.PromptObserver(lambda _: 6200 if change == "oversize" else 200)
    context = "[Nguồn GT123]\nTài liệu giả"
    if change in {"oversize", "untagged", "reserve"}:
        with pytest.raises(ValueError):
            observer.capture("request1", 1, frames(context if change != "untagged" else "tuỳ ý"),
                             1024 if change == "reserve" else 2048)
        return
    observer.capture("request1", 1, frames(context), 2048)
    repair = frames(context if change != "context" else "[Nguồn GT124]\nNội dung khác", repair=True)
    if change == "system":
        repair[0]["content"] += " drift"
    with pytest.raises(ValueError):
        observer.capture("request1", 3 if change == "sequence" else 2, repair, 2048)


def test_coverage_has_eligible_all_and_conditional_repair_denominators():
    one = lambda key: {"required_matched": [key]}
    rows = [
        dict(model_eligible=True, expected_action="answer", automatic_mode_matches=True,
             required=["GT123", "GT124"], attempts=[one("GT123"), one("GT123")]),
        dict(model_eligible=True, expected_action="answer", automatic_mode_matches=False,
             required=["GT123"], attempts=[]),
        dict(model_eligible=False, expected_action="clarify", automatic_mode_matches=True,
             required=["GT123"], attempts=[]),
        dict(model_eligible=False, expected_action="answer", automatic_mode_matches=True,
             required=[], attempts=[]),
    ]
    result = audit.summarize(rows)
    assert result["all"]["initial"] == {"requests": 4, "attempted": 1, "matched": 1, "required": 4}
    assert result["eligible"]["initial"] == {"requests": 2, "attempted": 1, "matched": 1, "required": 3}
    assert result["expected_answer"]["initial"] == {"requests": 3, "attempted": 1, "matched": 1, "required": 3}
    assert result["called_repair"]["repair"] == {"requests": 1, "attempted": 1, "matched": 1, "required": 2}
    assert result["automatic_mode_matches"] == 3


def test_backend_token_and_id_telemetry_must_agree():
    case = SimpleNamespace(id="dev1", mode="CIVIL_INHERIT", required_sources=["GT123"],
                           oracle=SimpleNamespace(action="answer"))
    observer = audit.PromptObserver(lambda _: 200)
    observer.capture("request1", 1, frames("[Nguồn GT123]\nTài liệu giả"), 2048)
    row = dict(id="dev1", request_id="request1", http=200, predicted_mode=case.mode,
               model_attempts=1, model_eligible=True, status="answer", answer_source="symbolic",
               telemetry=dict(model_attempted=True, self_repair_attempted=False, fallback_reason=None,
                              evidence_coverage=dict(kept_ids=["GT123"], prompt_tokens=200,
                                                     evidence_tokens=100, reserve_tokens=2048, window_tokens=8192,
                                                     tokenizer_revision=audit.TOKENIZER_REVISION)))
    projected = audit.project(case, row, observer)
    assert projected["attempts"][0]["required_matched"] == ["GT123"]
    row["telemetry"]["evidence_coverage"]["prompt_tokens"] -= 1
    with pytest.raises(ValueError, match="telemetry"):
        audit.project(case, row, observer)


def test_optional_package_pin_is_passed_without_emitting_private_fields(monkeypatch):
    monkeypatch.setattr(audit, "read_roster", lambda *_: ([], {}))
    seen = []
    def collector(package, pin, cases, generate, *, model_revision):
        seen.append((pin, model_revision))
        return []
    monkeypatch.setattr(audit.dev_trace, "iter_traces", collector)
    for kwargs, expected in [({}, audit.MANIFEST_SHA256), ({"manifest_sha256": "a"*64}, "a"*64)]:
        result = audit.run(Path("pack"), Path("dispatch"), Path("scores"), qrels=Path("qrels"), **kwargs)
        assert result["package_sha256"] == expected
        assert not result["acceptance_evidence"]
        assert seen.pop() == (expected, audit.TOKENIZER_REVISION)
    with pytest.raises(ValueError, match="manifest"):
        audit.run(Path("pack"), Path("dispatch"), Path("scores"), qrels=Path("qrels"), manifest_sha256="AUTO")


def test_academic_aliases_count_only_if_verified_for_that_case():
    observer = audit.PromptObserver(lambda _: 200)
    observer.capture("request1", 1, frames("[Nguồn PR_1]\nNội dung học liệu"), 2048)
    canonical = "F-LEARNING:section:2.1"
    missing = "F-LEARNING:section:2.2"
    attempt, = observer.project("request1", (canonical, missing), {canonical: ("PR_1",)})
    assert attempt["required_matched_direct"] == []
    assert attempt["required_matched"] == [canonical]
    assert attempt["alias_matched"] == {canonical: "PR_1"}


def test_no_source_alias_may_target_a_different_legal_reference():
    with pytest.raises(ValueError):
        audit.case_aliases({"BLDS2015:656": "BLDS2015:657"}, ("BLDS2015:657",))
