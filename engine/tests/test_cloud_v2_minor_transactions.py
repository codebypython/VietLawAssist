"""Confirm a minor's age bracket, the consent rule and the judicial remedy."""
from pathlib import Path
import os

import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.backend.tf_verifier import civil_test_source_requirements, verified_civil_test
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    if path := os.getenv("VLA_V2_CIVIL_LEGAL_DB"):
        return Path(path)
    path = tmp_path_factory.mktemp("minor-law") / "civil.db"
    build_vietlaw_db(path)
    return path


def question(statement):
    return f"Đúng hay sai: “{statement}” Nêu ngoại lệ cụ thể."


def parse(query):
    return parse_legal_query(query, mode=ArchetypeMode.TRUE_FALSE)


def docs(db_path):
    with CorpusStore(db_path) as store:
        return [*store.exact_article_lookup("BLDS2015", 21), *store.exact_article_lookup("BLDS2015", 125)]


def universal(age):
    return question(f"Tất cả các giao dịch dân sự do người {age} tuổi tự xác lập mà không được người đại diện theo pháp luật đồng ý đều đương nhiên vô hiệu.")


@pytest.mark.parametrize("age,clause", [(5, 2), (6, 3), (8, 3), (14, 3), (15, 4), (17, 4), ("mười hai", 3)])
def test_universal_claim_uses_only_the_appropriate_age_rule(corpus, age, clause):
    query = parse(universal(age))
    assert civil_test_source_requirements(query) == ((21, clause), (125, 1), (125, 2))
    verdict = verified_civil_test(query, docs(corpus))
    assert verdict.conclusion is False
    assert "theo yêu cầu của người đại diện" in verdict.explanation
    assert "Tòa án" in verdict.explanation
    if clause == 2:
        assert "nhu cầu thiết yếu" in verdict.explanation
    if clause == 3:
        assert "sinh hoạt hàng ngày phù hợp với lứa tuổi" in verdict.explanation
        assert "bất động sản" not in verdict.explanation
    if clause == 4:
        assert "động sản phải đăng ký" in verdict.explanation


@pytest.mark.parametrize("statement", [
    "Mọi giao dịch của người 18 tuổi thực hiện mà không có sự đồng ý của người đại diện đều vô hiệu.",
    "Mọi giao dịch của người chưa đủ 15 tuổi thực hiện mà không có sự đồng ý của người đại diện đều vô hiệu.",
    "Mọi giao dịch của người 10 đến 15 tuổi thực hiện mà không có sự đồng ý của người đại diện đều vô hiệu.",
    "Mỗi giao dịch của người 13 tuổi không có sự đồng ý của người giám hộ đều có hiệu lực.",
    "Bất kỳ giao dịch nào của người 11 tuổi thực hiện mà không có sự đồng ý của cha đều vô hiệu.",
    "Theo Điều 21 BLDS 2005, mọi giao dịch của người 12 tuổi thực hiện mà không có sự đồng ý của người đại diện đều vô hiệu.",
    "Mọi giao dịch của người 12 tuổi thực hiện mà không có sự đồng ý của người đại diện đều vô hiệu và phải bồi thường.",
    "Mọi giao dịch của người 12 tuổi thực hiện mà không có sự đồng ý của người đại diện đều vô hiệu khi Tòa án tuyên bố.",
    "Mọi giao dịch của người 12 tuổi thực hiện mà không có sự đồng ý của người đại diện đều vô hiệu theo khoản 4 Điều 21 BLDS.",
])
def test_ambiguous_law_or_multiple_predicates_do_not_enter_deterministic_path(statement):
    assert not civil_test_source_requirements(parse(question(statement)))


def test_missing_or_unverified_authority_prevents_symbolic_verdict(corpus):
    query = universal(6)
    age_doc, invalidity_doc = docs(corpus)
    malformed = invalidity_doc.model_copy(update={"content": invalidity_doc.content.replace("nhu cầu thiết yếu", "nhu cầu")})
    for incomplete in ([age_doc], [age_doc, malformed],
                       [age_doc, invalidity_doc.model_copy(update={"is_active": False})],
                       [age_doc, invalidity_doc.model_copy(update={"effective_date": "2028-01-01"})]):
        result = resolve_symbolic_reply(ArchetypeMode.TRUE_FALSE, query, db_path=corpus, evidence=incomplete)
        assert result.source == "clarification"
        assert result.anchor is None


GOOD = (
    "SAI. Theo khoản 3 Điều 21 BLDS 2015, người từ đủ 6 đến dưới 15 tuổi cần người đại diện theo pháp luật đồng ý "
    "khi giao dịch, trừ giao dịch sinh hoạt hằng ngày phù hợp với lứa tuổi. Theo khoản 1 và 2 Điều 125 BLDS 2015, "
    "khi luật đòi hỏi người đại diện xác lập hoặc đồng ý mà điều kiện đó vắng, Tòa án có thể tuyên bố giao dịch "
    "vô hiệu theo yêu cầu của người đại diện, trừ các trường hợp luật bảo vệ. Ví dụ, Lan 12 tuổi mua một quyển vở "
    "giá thông thường để đi học thì không cần xin sự đồng ý."
)
WRONG = (
    "SAI. Điều 21 cho phép người từ đủ sáu đến dưới mười lăm tuổi tự xác lập, thực hiện giao dịch dân sự trừ giao dịch "
    "liên quan đến bất động sản, động sản phải đăng ký. Theo Điều 125 BLDS 2015, giao dịch vô hiệu khi không có căn cứ "
    "yêu cầu Tòa án tuyên bố. Ví dụ học sinh mua vở với giá thường."
)


@pytest.mark.parametrize("bad", [
    WRONG,
    GOOD.replace("theo yêu cầu của người đại diện", "ngay cả khi không có yêu cầu của người đại diện"),
    GOOD.replace("Tòa án có thể tuyên bố giao dịch vô hiệu theo yêu cầu của người đại diện", "giao dịch đương nhiên vô hiệu"),
    GOOD.replace("phù hợp với lứa tuổi", "không giới hạn giá trị hay mức độ phù hợp"),
    "SAI. Điều 21 và 125 BLDS. Ví dụ mua vở.",
])
def test_right_verdict_with_wrong_or_missing_legal_explanation_requires_repair(corpus, bad):
    query = universal(12)
    reply = resolve_symbolic_reply(ArchetypeMode.TRUE_FALSE, query, db_path=corpus, evidence=docs(corpus))
    assert review_draft(mode="TRUE_FALSE", question=query, draft=bad, reference=reply.answer, anchor=reply.anchor)
    assert review_draft(mode="TRUE_FALSE", question=query, draft=GOOD, reference=reply.answer, anchor=reply.anchor) is None


def test_pre_effective_case_cannot_use_the_current_corpus(corpus):
    from datetime import date
    result = resolve_symbolic_reply(
        ArchetypeMode.TRUE_FALSE, universal(14), db_path=corpus, evidence=docs(corpus), as_of=date(2016, 12, 31),
    )
    assert result.source == "clarification"
    assert result.anchor is None


def test_article_review_handles_affirmative_and_denied_automatic_invalidity(corpus):
    query = universal(12)
    reply = resolve_symbolic_reply(ArchetypeMode.TRUE_FALSE, query, db_path=corpus, evidence=docs(corpus))
    for suffix, accepted in [
        ("Không đương nhiên vô hiệu.", True),
        ("Giao dịch đương nhiên vô hiệu.", False),
        ("Tòa án không được tuyên bố giao dịch vô hiệu theo yêu cầu của người đại diện.", False),
    ]:
        assert (review_draft(mode="TRUE_FALSE", question=query, draft=GOOD + " " + suffix,
                             reference=reply.answer, anchor=reply.anchor) is None) is accepted

@pytest.mark.parametrize("good_second_pass", [True, False])
def test_v3_repairs_once_and_stores_one_delivered_answer(corpus, tmp_path, monkeypatch, good_second_pass):
    import json
    import uuid
    from fastapi.testclient import TestClient
    from VietLawAssist_Cloud_V2.backend import evidence_packing
    from VietLawAssist_Cloud_V2.backend.app import create_app
    from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings

    class Tokens:
        all_special_tokens = ()

        def apply_chat_template(self, messages, **_):
            return " ".join(row["content"] for row in messages).split()

        def encode(self, text, **_):
            return text.split()

    class Worker:
        calls = 0

        async def stream_chat(self, **_):
            self.calls += 1
            assert self.calls <= 2
            answer = GOOD if self.calls == 2 and good_second_pass else WRONG
            yield {"type": "delta", "content": answer}
            yield {"type": "finish", "done": True, "finish_reason": "stop"}

    monkeypatch.setattr(evidence_packing, "load_qwen_tokenizer", lambda *_a, **_kw: Tokens())
    config = CloudV2Settings(
        corpus_db_path=corpus, sessions_db_path=tmp_path / "state.db", v3_enabled=True,
        v3_tokenizer_path=tmp_path, load_neural_models=False,
    )
    worker = Worker()
    query = universal(12)
    payload = dict(query=query, request_id=str(uuid.uuid4()), stream=True, as_of="2026-12-14", archetype_mode="AUTO")
    with TestClient(create_app(settings=config, llm_client=worker)) as client:
        reply = client.post("/api/v1/chat", json=payload)
        assert reply.status_code == 200
        events = [json.loads(row[6:]) for row in reply.text.splitlines() if row.startswith("data: {")]
        assert [row["type"] for row in events].count("symbolic_anchor") == 1
        meta, = [row["data"] for row in events if row["type"] == "telemetry"]
        answer, = [row["content"] for row in events if row["type"] == "answer"]
        assert WRONG not in reply.text and "SAI" in answer.splitlines()[0]
        assert worker.calls == 2 and meta["self_repair_attempted"]
        assert meta["answer_source"] == ("llm_repaired" if good_second_pass else "symbolic")
        replay = client.post("/api/v1/chat", json={**payload, "stream": False}).json()
        turns = client.app.state.session_store.get_session_turns(replay["session_id"])
        assert [turn["content"] for turn in turns] == [query, answer]
        assert worker.calls == 2
