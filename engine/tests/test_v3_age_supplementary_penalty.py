"""Check the offence bracket and any supplementary punishment independently."""

from datetime import date
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.backend.composition import writer_anchor
from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import governing_articles


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    path = tmp_path_factory.mktemp("principal-penalty") / "law.db"
    build_vietlaw_db(path)
    # Unit fixtures model the verified snapshot. The default DB builder also
    # loads texts that are marked as unverified and must be refused in production.
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE articles SET verification_status = 'verified_official', verification_source = ? "
            "WHERE law_code = 'BLHS2015' AND article_number IN (9, 12, 32, 168, 173, 175)",
            ("https://example.org/unit-fixture",),
        )
        # The legacy Article 168 fixture ends at clause 4. The dated edition
        # reads from the verified statute and includes the provision below.
        conn.execute(
            "UPDATE articles SET content = content || ? WHERE id = 'BLHS2015_D168'",
            ("\n6. Người phạm tội còn có thể bị phạt tiền từ 10.000.000 đồng đến 100.000.000 đồng, "
             "phạt quản chế, cấm cư trú từ 01 năm đến 05 năm hoặc tịch thu một phần hoặc toàn bộ tài sản.",),
        )
    return path


DAY = date(2023, 2, 12)
MODE = ArchetypeMode.CRIMINAL_AGE
QUESTIONS = [
    (173, 2, "Phạt tiền ở khoản 5 có làm thay đổi loại tội không?", 5, "50.000.000", "SERIOUS", False),
    (175, 1, "Khoản tiền phạt tối đa 100 triệu ở khoản 5 có thể làm đổi loại tội không?", 5,
     "100.000.000", "LESS_SERIOUS", False),
    (168, 1, "Giải thích vai trò của hình phạt bổ sung khoản 6 Điều 168 BLHS khi phân loại tội phạm.", 6,
     "100.000.000", "VERY_SERIOUS", True),
]


def question(article, clause, tail, age=15):
    return (f"An {age} tuổi khi thực hiện hành vi thuộc khoản {clause} Điều {article} BLHS. "
            f"Xét điều kiện tuổi. {tail}")


def resolve(law, q, *, article=173, transform=lambda docs: docs, day=DAY):
    with CorpusStore(law) as store:
        docs = [store.exact_article_lookup("BLHS2015", i)[0] for i in (9, 12, 32, article)]
    return resolve_symbolic_reply(MODE, q, db_path=law, evidence=transform(docs), as_of=day)


@pytest.mark.parametrize("article,clause,tail,additional_clause,maximum,severity,meets", QUESTIONS)
def test_article_9_uses_verified_principal_penalty(law, article, clause, tail, additional_clause, maximum, severity, meets):
    q = question(article, clause, tail)
    reply = resolve(law, q, article=article)
    assert reply.source == "symbolic"
    assert reply.anchor["severity_resolved"] == severity
    assert reply.anchor["age_requirement_met"] is meets
    assert reply.anchor["criminal_liability_determined"] is False
    proof = reply.anchor["penalty_classification"]
    assert proof["principal_clause"] == clause
    assert proof["supplemental_clause"] == additional_clause
    assert proof["as_of"] == DAY.isoformat()
    assert maximum in proof["supplemental_text"]
    assert "mức cao nhất của khung hình phạt chính" in reply.answer
    assert f"khoản {additional_clause} điều {article}" in reply.answer.lower()
    assert "khoản 2 Điều 32" in reply.answer
    assert "dưới 18 tuổi" in reply.answer
    assert writer_anchor(reply.anchor)["penalty_classification"] == proof
    assert "BLHS2015_D32" in governing_articles(parse_legal_query(q, mode=MODE))


@pytest.mark.parametrize("transform,day", [
    (lambda docs: docs[:2] + docs[3:], DAY),
    (lambda docs: docs[:-1], DAY),
    (lambda docs: docs[:-1] + [docs[-1].model_copy(update={"verification_status": "pending"})], DAY),
    (lambda docs: docs[:-1] + [docs[-1].model_copy(update={"effective_date": "2024-01-01"})], DAY),
    (lambda docs: docs[:-1] + [docs[-1].model_copy(
        update={"content": docs[-1].content.replace("còn có thể bị phạt tiền", "bị phạt tiền")}
    )], DAY),
    (lambda docs: docs, date(2017, 12, 31)),
])
def test_does_not_infer_supplementary_clause_from_a_prompt_or_stale_source(law, transform, day):
    q = question(173, 2, "Khoản tiền ở khoản 5 có làm thay đổi loại tội không?")
    reply = resolve(law, q, transform=transform, day=day)
    assert reply.source == "clarification"
    assert reply.missing_fields
    assert "50.000.000" not in reply.answer


def test_supplementary_clause_cannot_replace_principal_clause(law):
    q = question(173, 5, "Khoản tiền ở khoản 5 có làm thay đổi loại tội không?")
    assert resolve(law, q).source == "clarification"


def test_principal_clause_cannot_be_accepted_as_the_supplement(law):
    q = question(173, 2, "Phạt tiền ở khoản 4 có làm thay đổi loại tội không?")
    assert resolve(law, q).source == "clarification"


def test_bracket_of_another_offence_cannot_be_borrowed(law):
    q = question(173, 2, "Phạt tiền ở khoản 5 Điều 174 BLHS có làm thay đổi loại tội không?")
    assert resolve(law, q).source == "clarification"


def test_age_and_penalty_are_separate_from_sentencing(law):
    q = question(173, 2, "Có phải An đương nhiên bị áp dụng hình phạt bổ sung không?")
    reply = resolve(law, q)
    assert not (reply.anchor or {}).get("penalty_classification")


def test_qwen_review_detects_omission_and_preserves_verified_fine(law):
    q = question(173, 2, "Phạt tiền ở khoản 5 có làm thay đổi loại tội không?")
    reply = resolve(law, q)
    def review(draft):
        return review_draft(mode=MODE.value, question=q, draft=draft, reference=reply.answer,
                            anchor=reply.anchor)
    answer = ("Tuổi khi thực hiện hành vi là 15 tuổi. Mức cao nhất của khung hình phạt chính là 7 năm tù "
              "theo khoản 2 Điều 173 BLHS. Đây là tội nghiêm trọng theo Điều 9 BLHS. "
              "An không đáp ứng điều kiện tuổi theo khoản 2 Điều 12 BLHS.")
    assert review(answer)
    good = ("Khoản 5 Điều 173 BLHS quy định phạt tiền từ 5 triệu đến 50 triệu đồng là hình phạt bổ sung "
            "theo khoản 2 Điều 32 BLHS. Hình phạt bổ sung không làm thay đổi loại tội theo Điều 9 BLHS.")
    assert review(answer + " " + good) is None
    assert review(answer + " " + good.replace("50 triệu", "80 triệu"))
    assert review(answer + " " + good.replace("không làm thay đổi", "làm thay đổi"))
