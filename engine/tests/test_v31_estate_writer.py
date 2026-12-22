"""Verify dated sources and constrained Qwen drafting for estate exams."""

from datetime import date, timedelta
import json
import os
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
import pytest

from research.v3.unified.legal_corpus import LegalCorpus
from VietLawAssist_Cloud_V2.backend.estate_exam_writer import write_estate
from VietLawAssist_Cloud_V2.backend.evidence_packing import load_qwen_tokenizer
from VietLawAssist_Cloud_V2.backend.exam_estate import solve_estate_exam
from VietLawAssist_Cloud_V2.backend.v3_chat import ChatTrace, references_applicable
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc


_CASES = Path(__file__).resolve().parents[2] / "research/v3/unified/exam_dev_data/cases.jsonl"
_HOME = Path(os.environ.get("VLA_V3_DATA_HOME") or Path.home() / ".codex/vietlaw-v3")
_STAGE_DB = _HOME / "unified/ops-007/integration-037/quality-clean/webroot/civil.db"
_TOKENIZER = _HOME / "03-knowledge/locks/tokenizer-cpu/assets"
_DAY = date(2026, 12, 14)
_STAGE_SHA = "906d7f38e982b671e23fac3763ac27819b232e9dd0026b2164c904581e3adbc4"


class StubTokenizer:
    all_special_tokens = ("<|im_start|>", "<|im_end|>")

    def encode(self, text, **kwargs):
        return text.split()

    def apply_chat_template(self, messages, **kwargs):
        return " ".join(message["content"] for message in messages).split()


class Worker:
    def __init__(self, *replies):
        self.replies = replies
        self.calls = []

    async def stream_chat(self, **kwargs):
        draft = self.replies[len(self.calls)]
        self.calls.append(kwargs)
        content = draft(json.loads(kwargs["messages"][-1]["content"])) if callable(draft) else draft
        yield {"type": "delta", "content": "<think>internal</think>"}
        yield {"type": "delta", "content": content}
        yield {"type": "usage", "prompt_tokens": 72, "completion_tokens": 4}
        if content != "incomplete":
            yield {"type": "finish", "done": True, "finish_reason": "stop"}


def _valid(data):
    return json.dumps({
        "explanations": {item["label"]: item["options"][0]["id"] for item in data["guidance"]}
    })


def _question(shared=True):
    question = json.loads(_CASES.read_text(encoding="utf8").splitlines()[0])["question"]
    if shared:
        return question
    return (
        question.split("\nc)")[0].replace(
            "Trong thời kỳ hôn nhân, ông A và bà B tạo lập được một căn nhà trị giá 2,4 tỷ đồng. ",
            "",
        )
        .replace("300 triệu đồng và không nhập", "900 triệu đồng và không nhập")
        .replace("Tài sản chung được xác định mỗi người sở hữu một nửa. ", "")
    )


@pytest.fixture(scope="module")
def stage_037():
    if not _STAGE_DB.exists():
        pytest.skip("Verified local 037 corpus required")
    return LegalCorpus(_STAGE_DB, expected_sha256=_STAGE_SHA)


@pytest.fixture(scope="module")
def tokenizer_real():
    if not _TOKENIZER.exists():
        pytest.skip("Verified local Qwen tokenizer required")
    pytest.importorskip("jinja2")
    pytest.importorskip("tokenizers")
    return load_qwen_tokenizer(_TOKENIZER)


def _app(legal, worker, tokenizer):
    app = FastAPI()
    app.state.unified_rag = SimpleNamespace(legal=legal)
    app.state.tokenizer = tokenizer
    app.state.llm_client = worker
    return app


def _stub_legal():
    class Stub:
        checked_through = _DAY

        def get_article(self, doc_id, day):
            code, number = doc_id.split("_D")
            return RetrievedDoc(
                doc_id=doc_id, doc_type="article", title=f"Điều {number}", content="Một đoạn luật thử nghiệm.",
                law_code=code, article_number=int(number), effective_date="2017-01-01",
                is_active=True, verification_status="verified_official",
                verification_source="https://vbpl.vn/fixture",
            )

        def lookup(self, doc_id, day, **kwargs):
            return {"edition_id": f"{doc_id}@2017-01-01"}

    return Stub()


@pytest.mark.asyncio
async def test_official_corpus_with_real_tokenizer_and_worker_stub(stage_037, tokenizer_real):
    worker = Worker(_valid)
    query = _question(shared=False)
    solved = solve_estate_exam(query)
    assert solved["status"] == "solved", solved
    trace = ChatTrace("test-request", 15)
    answer = await write_estate(
        query, solved, app=_app(stage_037, worker, tokenizer_real), as_of=_DAY, trace=trace,
    )
    assert answer["status"] == "answer", answer
    assert answer["source"] == "symbolic"
    assert answer["draft_source"] == "llm"
    assert answer["attempted"] and not answer["repaired"] and not answer["fallback"]
    assert answer["model_contribution"] == "selected_explanations"
    assert answer["as_of"] == "2025-03-01" and answer["as_of_until"] == "2025-03-31"
    assert answer["answer"].count("**Cách đọc kết quả.**") == 2
    assert len(answer["docs"]) == len(solved["required_sources"])
    assert references_applicable(
        answer["docs"], {s.replace(":", "_D") for s in solved["required_sources"]}, date(2025, 3, 31),
    )
    assert answer["prompt_tokens"] == 72 and answer["completion_tokens"] == 4
    assert answer["usage_receipts"] == 1
    assert len(worker.calls) == 1
    assert "internal" not in answer["answer"]
    for line in solved["answer"].splitlines():
        if line.strip():
            assert line in answer["answer"]


@pytest.mark.asyncio
async def test_037_gap_prevents_emitting_unsupported_citation(stage_037):
    assert stage_037.get_article("HNGD2014_D66", date(2025, 3, 1)) is None
    worker = Worker()
    query = _question()
    answer = await write_estate(
        query, solve_estate_exam(query), app=_app(stage_037, worker, StubTokenizer()), as_of=_DAY, trace=None,
    )
    assert answer["status"] == "abstain"
    assert answer["source"] == "retrieval_abstain"
    assert not worker.calls and not answer["attempted"] and not answer["fallback"]
    assert "HNGD2014_D66" in answer["missing_ids"]
    assert "1,400,000,000" not in answer["answer"]


@pytest.mark.asyncio
async def test_all_original_facts_with_additive_candidate_and_real_tokenizer(tokenizer_real):
    candidate = os.environ.get("VLA_V31_ESTATE_LEGAL_DB")
    digest = os.environ.get("VLA_V31_ESTATE_LEGAL_SHA256")
    if not (candidate and digest):
        pytest.skip("Set VLA_V31_ESTATE_LEGAL_DB and VLA_V31_ESTATE_LEGAL_SHA256 to test the additive edition")
    legal = LegalCorpus(Path(candidate), expected_sha256=digest)
    worker = Worker(_valid)
    query = _question()
    solved = solve_estate_exam(query)
    answer = await write_estate(
        query, solved, app=_app(legal, worker, tokenizer_real), as_of=_DAY, trace=ChatTrace("original", 15),
    )
    assert answer["status"] == "answer", answer
    assert answer["draft_source"] == "llm" and answer["model_contribution"] == "selected_explanations", (
        answer.get("warnings"), answer.get("evidence_tokens"),
    )
    assert len(worker.calls) == 1
    assert all(ref in answer["answer"] for ref in ("1,400,000,000", "1,500,000,000", "khoản 2 Điều 66"))
    assert any(doc.doc_id == "HNGD2014_D66" for doc in answer["docs"])
    assert 0 < answer["evidence_tokens"] <= 3072
    request = json.loads(worker.calls[0]["messages"][-1]["content"])
    by_id = {source["id"]: source for source in request["sources"]}
    assert set(by_id) == {ref.replace(":", "_D") for ref in solved["required_sources"]}
    for ref, clause in (("BLDS2015_D21", "1"), ("BLDS2015_D643", "1"), ("HNGD2014_D66", "2")):
        unit = legal.lookup(ref, date(2025, 3, 1), clause=clause)
        assert by_id[ref]["clauses"] == [clause]
        assert by_id[ref]["text"] == unit["unit_content"]
    assert any("Điều 688" in source["title"] for source in request["sources"])
    assert {"BLDS2015_D21", "BLDS2015_D643", "BLDS2015_D688", "BLDS2015_D689"} <= set(by_id)


@pytest.mark.parametrize("draft", [
    'C được 800 đồng theo Điều 9999.',
    '{"explanations":{"a":"lineage","b":"priority","x":"https://arbitrary.test"}}',
    '{"explanations":{"a":"lineage","a":"priority","b":"priority"}}',
    '{"explanations":{"a":"lineage","b":"wrong_selection"}}',
    '{"explanations":{"a":"lineage","b":"priority"},"valuation":400000000}',
    "incomplete",
])
@pytest.mark.asyncio
async def test_reject_unchecked_drafts_and_attempt_one_repair(draft):
    worker = Worker(draft, _valid)
    query = _question()
    solved = solve_estate_exam(query)
    trace = ChatTrace("test-request", 10)
    answer = await write_estate(
        query, solved, app=_app(_stub_legal(), worker, StubTokenizer()), as_of=_DAY, trace=trace,
    )
    assert answer["status"] == "answer"
    assert answer["repaired"] and not answer["fallback"]
    assert answer["draft_source"] == "llm_repaired"
    assert len(worker.calls) == 2
    assert draft not in answer["answer"]
    replay_data = json.loads(worker.calls[1]["messages"][-1]["content"])
    assert replay_data["repair"] is True and draft not in str(replay_data)
    assert "**Cách đọc kết quả.**" in answer["answer"]


@pytest.mark.asyncio
async def test_on_repeat_failure_publishes_original_solver_reply_only():
    worker = Worker("invalid", "invalid")
    query = _question()
    solved = solve_estate_exam(query)
    answer = await write_estate(
        query, solved, app=_app(_stub_legal(), worker, StubTokenizer()), as_of=_DAY, trace=None,
    )
    assert answer["answer"] == solved["answer"]
    assert answer["source"] == "symbolic" and answer["draft_source"] is None
    assert answer["attempted"] and answer["fallback"] and not answer["repaired"]
    assert len(worker.calls) == 2


@pytest.mark.parametrize("problem", ["title_id_mismatch", "inactive", "edition_change", "missing_clause", "no_snapshot"])
@pytest.mark.asyncio
async def test_sources_fail_closed_before_model(problem, monkeypatch):
    worker = Worker()
    legal = _stub_legal()
    get_article, lookup = legal.get_article, legal.lookup

    def bad_article(doc_id, day):
        doc = get_article(doc_id, day)
        if doc_id == "BLDS2015_D611":
            if problem == "title_id_mismatch":
                return doc.model_copy(update={"article_number": 600})
            if problem == "inactive":
                return doc.model_copy(update={"is_active": False})
        return doc

    def bad_lookup(doc_id, day, **kwargs):
        if doc_id == "HNGD2014_D66":
            if kwargs.get("clause") and problem == "missing_clause":
                return None
            if day.day == 31 and problem == "edition_change":
                return {"edition_id": "changed"}
        return lookup(doc_id, day, **kwargs)

    monkeypatch.setattr(legal, "get_article", bad_article)
    monkeypatch.setattr(legal, "lookup", bad_lookup)
    query = _question()
    answer = await write_estate(
        query, solve_estate_exam(query), app=_app(None if problem == "no_snapshot" else legal, worker,
                                                  StubTokenizer()), as_of=_DAY, trace=None,
    )
    assert answer["status"] == "abstain"
    assert not worker.calls
    assert "ngày mở thừa kế" in answer["answer"]


@pytest.mark.asyncio
async def test_expired_request_keeps_verified_solver_answer():
    worker = Worker()
    query = _question()
    solved = solve_estate_exam(query)
    answer = await write_estate(
        query, solved, app=_app(_stub_legal(), worker, StubTokenizer()), as_of=_DAY,
        trace=ChatTrace("expired", 0),
    )
    assert answer["answer"] == solved["answer"]
    assert answer["fallback"] and not answer["attempted"] and not worker.calls


@pytest.mark.asyncio
async def test_solver_citation_must_be_covered_even_if_missing_from_its_anchors():
    query = _question()
    solved = solve_estate_exam(query)
    solved["answer"] += "\n\nĐiều 9999 BLDS 2015."
    worker = Worker()
    answer = await write_estate(
        query, solved, app=_app(_stub_legal(), worker, StubTokenizer()), as_of=_DAY, trace=None,
    )
    assert answer["status"] == "abstain" and not worker.calls
    assert any("9999" in item for item in answer["missing_ids"])


@pytest.mark.asyncio
async def test_data_after_finish_is_rejected_and_remote_stream_is_closed():
    class LateWorker:
        calls = 0
        closed = 0

        async def stream_chat(self, **kwargs):
            self.calls += 1
            try:
                yield {"type": "delta", "content": _valid(json.loads(kwargs["messages"][-1]["content"]))}
                yield {"type": "finish", "done": True, "finish_reason": "stop"}
                yield {"type": "delta", "content": "không đưa nội dung này ra ngoài"}
                raise AssertionError("data after finish must close the stream")
            finally:
                self.closed += 1

    worker = LateWorker()
    query = _question()
    solved = solve_estate_exam(query)
    answer = await write_estate(
        query, solved, app=_app(_stub_legal(), worker, StubTokenizer()), as_of=_DAY, trace=None,
    )
    assert answer["fallback"] and answer["answer"] == solved["answer"]
    assert worker.calls == worker.closed == 2


@pytest.mark.asyncio
async def test_generation_budget_does_not_drop_source_text_or_start_worker():
    class LongTokenizer(StubTokenizer):
        def apply_chat_template(self, messages, **kwargs):
            return [0] * 8100

    worker = Worker()
    query = _question()
    solved = solve_estate_exam(query)
    answer = await write_estate(
        query, solved, app=_app(_stub_legal(), worker, LongTokenizer()), as_of=_DAY, trace=None,
    )
    assert not worker.calls
    assert answer["fallback"] and answer["answer"] == solved["answer"]
    assert answer["usage_receipts"] == 0



@pytest.mark.parametrize("days_after_review", [1, 30, 365])
@pytest.mark.asyncio
async def test_writer_binds_post_review_opening_to_law_in_force(days_after_review):
    day = _DAY + timedelta(days=days_after_review)
    query = _question().replace("Tháng 3/2025", f"Ngày {day:%d/%m/%Y}")
    solved = solve_estate_exam(query)
    assert solved["status"] == "solved", solved
    legal = _stub_legal()
    worker = Worker(_valid)
    answer = await write_estate(
        query, solved, app=_app(legal, worker, StubTokenizer()), as_of=day, trace=None,
    )
    assert answer["status"] == "answer", answer
    assert answer["as_of"] == answer["as_of_until"] == day.isoformat()
    assert len(worker.calls) == 1
    assert all(number in answer["answer"] for number in ("1,400,000,000", "1,500,000,000"))


@pytest.mark.parametrize("amendment", ["no_active_edition", "month_crosses_transition"])
@pytest.mark.asyncio
async def test_writer_still_withholds_citation_when_law_does_not_cover_opening(amendment, monkeypatch):
    query = _question().replace("Tháng 3/2025", "Tháng 1/2027")
    solved = solve_estate_exam(query)
    legal = _stub_legal()
    lookup = legal.lookup
    worker = Worker()

    def dated_lookup(key, day, **kwargs):
        if key == "HNGD2014_D66" and day == date(2027, 1, 31):
            if amendment == "no_active_edition":
                return None
            return {"edition_id": f"{key}@2027-01-15"}
        return lookup(key, day, **kwargs)

    monkeypatch.setattr(legal, "lookup", dated_lookup)
    answer = await write_estate(
        query, solved, app=_app(legal, worker, StubTokenizer()), as_of=date(2027, 2, 1), trace=None,
    )
    assert answer["status"] == "abstain"
    assert "HNGD2014_D66" in answer["missing_ids"]
    assert not worker.calls
