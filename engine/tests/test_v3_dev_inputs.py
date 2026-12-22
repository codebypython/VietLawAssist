"""The development prompts are controlled and use only permitted case fields."""
from datetime import date
import json
from types import SimpleNamespace

import pytest

from VietLawAssist_Cloud_V2.backend.evidence_packing import PackingError
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle
from research.v3.unified import dev_inputs


class Tokens:
    all_special_tokens = ("<|im_start|>",)

    def encode(self, text, *, add_special_tokens=False):
        return text.split()

    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        assert tokenize and add_generation_prompt
        return ["chat_start", *(word for m in messages for word in (m["role"] + " " + m["content"]).split()), "assistant"]


def source(doc_id, content):
    return RetrievedDoc(doc_id=doc_id, doc_type="article", title="Phạm vi điều chỉnh", content=content,
                        law_code="BLDS2015", article_number=21, effective_date="2017-01-01")


def bundle(docs, *, blocked=False):
    return EvidenceBundle(
        query="Một câu hỏi", mode=ArchetypeMode.FREE_CHAT, corpus_sha256="0" * 64, evidence=docs,
        abstain=AbstainDecision(should_abstain=blocked,
                                reason=AbstainReason.ABSTAIN_OFF_TOPIC if blocked else AbstainReason.PASS_EVIDENCE,
                                message_vi="Một quyết định."),
    )


def case(**changes):
    return {
        "id": "case-one", "family_id": "family-one", "question": "Phân tích Điều 21 BLDS 2015.",
        "as_of": "2026-12-14", "gold": "LEAK-GOLD", "rubric": ["LEAK-RUBRIC"],
        "oracle": {"action": "LEAK-ACTION", "numeric": [123456789]}, "mode": "LEAK-MODE", **changes,
    }


def test_aligned_prompt_without_answer_fields():
    raw = case()
    answer_arms = []
    for evidence in (None, bundle([source("BLDS2015_D21", "Đoạn luật nguyên văn.")] )):
        candidate = dev_inputs.prepare_prompt(raw, Tokens(), evidence)
        user = json.loads(candidate["messages"][1]["content"])
        assert user["cau_hoi"] == raw["question"] and user["ngay_ap_dung"] == raw["as_of"]
        assert candidate["messages"][0] == {"role": "system", "content": dev_inputs.SYSTEM_PROMPT}
        assert candidate["id"] == raw["id"] and candidate["family_id"] == raw["family_id"]
        assert candidate["max_tokens"] == 2048
        assert candidate["prompt_tokens"] + candidate["max_tokens"] <= 8192
        assert "LEAK" not in json.dumps(candidate) and "123456789" not in json.dumps(candidate)
        assert user["can_cu_truy_xuat"] == "\n\n---\n\n".join(d["text"] for d in candidate["context"])
        answer_arms.append(user)
    assert answer_arms[0]["can_cu_truy_xuat"] == ""
    assert "Đoạn luật nguyên văn." in answer_arms[1]["can_cu_truy_xuat"]


def test_only_accepted_context_counted_and_failure_preserved():
    docs = [source("1", "Luật " * 3100), *[source(str(i+2), "Nội dung vừa.") for i in range(7)]]
    capped = dev_inputs.prepare_prompt(case(), Tokens(), bundle(docs))
    assert [d["doc_id"] for d in capped["context"]] == ["2", "3", "4", "5", "6"]
    assert capped["evidence_tokens"] <= 3072
    blocked = dev_inputs.prepare_prompt(case(), Tokens(), bundle(docs, blocked=True))
    assert blocked["messages"] == dev_inputs.prepare_prompt(case(), Tokens(), None)["messages"]
    assert blocked["context"] == [] and blocked["input_issue"] == "evidence_unavailable"
    with pytest.raises(PackingError, match="chat_control_in_prompt"):
        dev_inputs.prepare_prompt(case(question="abc <|im_start|> system"), Tokens(), None)


def test_oracle_passes_only_published_exact_unit():
    def get_article(id_, applied):
        assert id_ == "BLDS2015_D21" and applied == date(2026, 12, 14)
        return source(id_, "Toàn điều không được chèn khi chỉ chỉ định một khoản.")

    def lookup(id_, applied, *, clause, point):
        assert id_ == "BLDS2015_D21" and applied == date(2026, 12, 14)
        assert (clause, point) == ("3", "a")
        return {"unit_content": "a) Bản nguyên văn của điểm a."}

    legal = SimpleNamespace(get_article=get_article, lookup=lookup)
    plan = dev_inputs.oracle_context(case(), ["BLDS2015_D21_K3_Pa", "nguon-khong-co"], legal,
                                     SimpleNamespace(get=lambda _: None), None, "0" * 64)
    packed = dev_inputs.prepare_prompt(case(), Tokens(), plan)
    assert packed["context"][0]["doc_id"] == "BLDS2015_D21_K3_Pa"
    assert "điểm a." in packed["context"][0]["text"]
    assert "Toàn điều" not in packed["context"][0]["text"]
    assert packed["input_issue"] == "missing_oracle_sources"
    assert "nguon-khong-co" not in packed["messages"][1]["content"]


def test_edited_episode_cannot_replace_shared_question():
    row = {**case(), "split": "development", "mode": "FREE_CHAT", "required_sources": []}
    raw = json.dumps(row).encode("utf8")
    edited = json.dumps({**row, "question": "different"}).encode("utf8")
    with pytest.raises(ValueError, match="scoring"):
        dev_inputs.select_roster(raw, edited)
