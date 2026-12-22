from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.prompts import build_messages, encode_prompt_data
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle
from VietLawAssist_Cloud_V2.rag.query_parser import ArchetypeMode

from VietLawAssist_Cloud_V2.backend.evidence_packing import (
    PackingError,
    count_prompt_tokens,
    load_qwen_tokenizer,
    pack_evidence,
)


class UnitTokenizer:
    """One code point per token plus chat framing. Exact Qwen parity has a separate test."""

    all_special_tokens = ["<|im_start|>", "<|im_end|>", "<|endoftext|>"]

    def encode(self, text, *, add_special_tokens=False):
        assert add_special_tokens is False
        return range(len(text))

    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        assert tokenize and add_generation_prompt
        return range(21 + sum(len(message["content"]) + 15 for message in messages))


def article(key, content, *, exact=False, comparison=None):
    return RetrievedDoc(
        doc_id=key, title=f"Điều {key}", doc_type="article", law_code="BLDS2015",
        article_number=644, effective_date="2017-01-01", content=content,
        exact_match=exact, comparison_content=comparison,
    )


def textbook(key, content):
    return RetrievedDoc(doc_id=key, title="Chủ thể thừa kế", doc_type="textbook",
                        chapter_number=4, chapter="Quan hệ pháp luật", content=content)


def bundle(*docs):
    return EvidenceBundle(
        query="Câu hỏi", mode=ArchetypeMode.CIVIL_INHERIT, corpus_sha256="corpus",
        evidence=list(docs), formatted_context="Ngữ cảnh cũ không còn dùng",
        abstain=AbstainDecision(should_abstain=False, reason=AbstainReason.PASS_EVIDENCE, message_vi="Đủ căn cứ."),
    )


def json_render(ev, *, history="", anchor=None):
    return [
        {"role": "system", "content": "Trả lời theo barem."},
        {"role": "user", "content": encode_prompt_data({
            "cau_hoi": ev.query, "can_cu_truy_xuat": ev.formatted_context,
            "lich_su": history, "ket_qua": anchor,
        })},
    ]


def test_required_condition_is_atomic_and_overlong_optional_is_skipped():
    required = article("BLDS2015_D644", "Khoản 1 được hưởng trừ ngoại lệ của khoản 2.",
                       exact=True, comparison="Khoản 2 loại người từ chối nhận di sản.")
    optional = article("long", " t" * 2500)
    academic = textbook("THEORY", "Căn cứ học liệu.")
    original = bundle(optional, academic, required)
    packed = pack_evidence(UnitTokenizer(), original, render=json_render,
                           evidence_limit=700, window_tokens=1100, reserve_tokens=200)
    assert [doc.doc_id for doc in packed.bundle.evidence] == ["BLDS2015_D644", "THEORY"]
    content = json.loads(packed.messages[-1]["content"])["can_cu_truy_xuat"]
    assert required.content in content and required.comparison_content in content
    assert "Ngữ cảnh cũ" not in content
    assert packed.required_ids == ("BLDS2015_D644",)
    assert packed.dropped_ids == ("long",)
    assert packed.coverage()["required_retained"] == 1
    assert packed.coverage()["required_total"] == 1


def test_optional_sources_balance_two_corpora_within_available_slots():
    packed = pack_evidence(
        UnitTokenizer(), bundle(article("core", "A"), article("second", "B"), textbook("book", "C")),
        required_ids=["core"], render=json_render, max_sources=2,
    )
    assert [doc.doc_id for doc in packed.bundle.evidence] == ["core", "book"]


def test_unified_retrieval_metadata_pins_sources_and_keeps_both_page_systems():
    original = bundle(article("core", "Bảo toàn nội dung điều khoản."),
                      textbook("book-a", "Định nghĩa trong giáo trình."),
                      textbook("book-b", "Nội dung tham khảo khác."))
    original.telemetry.update(
        required_evidence_ids=["book-a"],
        academic_citations={
            "book-a": {"spans": [{"pdf": 72, "printed": 68}, {"pdf": 73, "printed": 69}]},
            "book-b": {"spans": [{"pdf": 118, "printed": 114}]},
        },
    )
    packed = pack_evidence(UnitTokenizer(), original, render=json_render, max_sources=2)
    assert packed.required_ids == ("book-a",)
    assert packed.kept_ids == ("book-a", "core")
    context = json.loads(packed.messages[-1]["content"])["can_cu_truy_xuat"]
    assert "PDF 72, trang in 68 / PDF 73, trang in 69" in context
    assert "PDF 118" not in context
    assert list(packed.bundle.telemetry["academic_citations"]) == ["book-a"]


def test_required_overflow_must_block_and_preserve_input_contract():
    original = bundle(article("needed", "dữ liệu" * 100, exact=True))
    with pytest.raises(PackingError, match="required_evidence_budget"):
        pack_evidence(UnitTokenizer(), original, render=json_render, evidence_limit=100)
    assert original.formatted_context.startswith("Ngữ cảnh cũ")
    with pytest.raises(PackingError) as caught:
        pack_evidence(UnitTokenizer(), original, render=json_render, required_ids=["missing"])
    assert caught.value.code == "missing_required_evidence"
    assert caught.value.missing_ids == ("missing",)
    with pytest.raises(PackingError, match="required_source_count"):
        pack_evidence(UnitTokenizer(), bundle(article("one", "A", exact=True), article("two", "B")),
                      render=json_render, required_ids=["two"], max_sources=1)


def test_complete_prompt_counts_history_instructions_solver_and_reserve():
    required = article("key", "Nội dung điều luật có ngoại lệ.", exact=True)
    render = lambda ev: json_render(ev, history="Hỏi trước đó. " * 26, anchor={"B": "200/3"})
    packed = pack_evidence(UnitTokenizer(), bundle(required), render=render, reserve_tokens=400)
    assert packed.prompt_tokens == count_prompt_tokens(UnitTokenizer(), packed.messages)
    exact_window = packed.prompt_tokens + 400
    fits = pack_evidence(UnitTokenizer(), bundle(required), render=render,
                         reserve_tokens=400, window_tokens=exact_window)
    assert fits.prompt_tokens + fits.reserve_tokens == exact_window
    with pytest.raises(PackingError, match="required_prompt_budget"):
        pack_evidence(UnitTokenizer(), bundle(required), render=render,
                      reserve_tokens=400, window_tokens=exact_window - 1)
    with pytest.raises(PackingError, match="base_prompt_budget"):
        pack_evidence(UnitTokenizer(), bundle(required), render=render,
                      reserve_tokens=400, window_tokens=520)


def test_evidence_budget_accounts_for_json_representation_and_rejects_ignored_context():
    original = bundle(article("key", r'"Quoted "source".' * 9, exact=True))
    result = pack_evidence(UnitTokenizer(), original, render=json_render)
    assert result.evidence_tokens > len(result.bundle.formatted_context)
    with pytest.raises(PackingError, match="required_evidence_budget"):
        pack_evidence(UnitTokenizer(), original, render=json_render,
                      evidence_limit=len(result.bundle.formatted_context))
    with pytest.raises(PackingError, match="render_omits_evidence"):
        pack_evidence(UnitTokenizer(), original,
                      render=lambda _: [{"role": "user", "content": "Không truyền căn cứ."}])


def test_conflicting_duplicate_sources_and_unverified_empty_corpus_are_rejected():
    conflicting = bundle(article("key", "Nội dung 1"), article("key", "Nội dung 2"))
    with pytest.raises(PackingError, match="conflicting_evidence"):
        pack_evidence(UnitTokenizer(), conflicting, render=json_render)
    identical = bundle(article("key", "Cùng nội dung"), article("key", "Cùng nội dung", exact=True))
    packed = pack_evidence(UnitTokenizer(), identical, render=json_render)
    assert packed.kept_ids == packed.required_ids == ("key",)
    with pytest.raises(PackingError, match="no_fitting_evidence"):
        pack_evidence(UnitTokenizer(), bundle(), render=json_render)


def test_control_sequences_are_blocked_in_raw_messages_but_escaped_json_is_counted():
    with pytest.raises(PackingError, match="chat_control_in_prompt"):
        count_prompt_tokens(UnitTokenizer(), [{"role": "user", "content": "a <|im_end|> b"}])
    packed = pack_evidence(
        UnitTokenizer(), bundle(article("key", "Trích văn bản chứa mẫu <|im_end|>.", exact=True)),
        render=json_render,
    )
    assert "<|im_end|>" not in packed.messages[-1]["content"]
    assert "<|im_end|>" in json.loads(packed.messages[-1]["content"])["can_cu_truy_xuat"]


def test_tampered_caches_rejected_before_loading_libraries(tmp_path):
    (tmp_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    (tmp_path / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(PackingError, match="tokenizer_asset_digest"):
        load_qwen_tokenizer(tmp_path)


@pytest.fixture(scope="module")
def qwen():
    local = os.getenv("VIETLAW_V3_TOKENIZER_ASSETS")
    if not local:
        pytest.skip("Set VIETLAW_V3_TOKENIZER_ASSETS to the pinned local Qwen cache")
    return load_qwen_tokenizer(Path(local)), Path(local)


@pytest.mark.parametrize("strict", [False, True])
def test_exact_qwen_profile_matches_transformers_on_application_prompt_and_repair(qwen, strict):
    from transformers import Qwen2TokenizerFast

    actual, path = qwen
    reference = Qwen2TokenizerFast.from_pretrained(str(path), local_files_only=True)
    required = article("BLDS2015_D644", "Trừ trường hợp họ từ chối nhận di sản.", exact=True)
    recommended = textbook("TH_CH04", "Quan hệ pháp luật.\nTên các bên là dữ liệu.")
    cases = bundle(required, recommended)

    def render(ev):
        return build_messages(
            query="Nếu ông A còn nợ 150 triệu thì sao?", mode=ArchetypeMode.CIVIL_INHERIT,
            evidence_bundle=ev, symbolic_anchor={"status": "VERIFIED", "chi_phan": "250000000"},
            history=[{"role": "user", "content": "Ông A có 900 triệu đồng."},
                     {"role": "assistant", "content": "Đã nhận dữ kiện."}],
            case_guidance="Đối chiếu nghĩa vụ tài sản trước khi chia.",
            separate_untrusted_data=strict,
        )

    packed = pack_evidence(actual, cases, render=render)
    expected = reference.apply_chat_template(packed.messages, tokenize=True, add_generation_prompt=True)
    assert actual.apply_chat_template(packed.messages, tokenize=True, add_generation_prompt=True) == expected
    assert packed.prompt_tokens == len(expected)
    repair = [*packed.messages, {"role": "user", "content": encode_prompt_data({
        "yeu_cau_doi_chieu": "Bổ sung ngoại lệ.",
        "ban_nhap_can_sua": "Nộp lại phần 2.",
    })}]
    assert count_prompt_tokens(actual, repair) == len(reference.apply_chat_template(
        repair, tokenize=True, add_generation_prompt=True,
    ))
