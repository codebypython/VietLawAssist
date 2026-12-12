"""Read the designated reward clause separately from a requested comparison."""
import pytest

from VietLawAssist_Cloud_V2.backend.qppl_rules import inspect_qppl, matches_exact_qppl_answer
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


PRIMARY = "Phân tích ba bộ phận của quy phạm ở khoản 2 Điều 572 Bộ luật Dân sự 2015."
IMPLICIT = " Nêu thêm cách chia thưởng nếu những người tham gia hoàn thành cùng lúc."
EXPLICIT = " Đối chiếu với khoản 3 Điều 572 về thời điểm hoàn thành."
EXCLUDED = " Không cần đối chiếu với khoản 3 Điều 572."
PARALLEL = "Phân tích đầy đủ cả khoản 2 và 3 Điều 572 Bộ luật Dân sự 2015."


@pytest.fixture(scope="module")
def clauses(tmp_path_factory):
    path = tmp_path_factory.mktemp("reward") / "corpus.db"
    build_vietlaw_db(path)
    with CorpusStore(path) as store:
        (doc,) = store.exact_article_lookup("BLDS2015", 572, clause_number=2)
        parts = {
            clause.clause_number: clause.content.partition("] ")[2]
            for clause in store.get_clauses_for_article(doc.doc_id)
        }
        return doc.model_copy(update={"content": f"Khoản 2. {parts[2]}"}), f"Khoản 3. {parts[3]}"


def test_closing_the_clause_without_a_comparison(clauses):
    doc, _ = clauses
    reply = inspect_qppl(PRIMARY, [doc])
    assert reply.outcome == "answer"
    assert reply.reason == "reward_entitlement"
    assert "công việc được hứa thưởng" in reply.answer
    assert "độc lập với nhau" in reply.answer
    assert "người hoàn thành đầu tiên được nhận thưởng" in reply.answer
    assert "Khoản này không quy định chế tài trực tiếp" in reply.answer
    assert "Khoản 3" not in reply.answer
    assert matches_exact_qppl_answer(PRIMARY, [doc], reply.answer)


@pytest.mark.parametrize("other", [IMPLICIT, EXPLICIT, " Hãy so sánh với khoản 3."])
def test_requested_comparison_uses_a_separate_passage(clauses, other):
    doc, comparison = clauses
    selected = doc.model_copy(update={"comparison_content": comparison})
    reply = inspect_qppl(PRIMARY + other, [selected])
    assert reply.reason == "reward_entitlement"
    main, appendix = reply.answer.split("**Đối chiếu**")
    assert "Khoản 3" not in main and "chia đều" not in main
    assert comparison.removeprefix("Khoản 3. ") in appendix
    assert "Khoản 3 Điều 572 BLDS 2015" in appendix
    assert matches_exact_qppl_answer(PRIMARY + other, [selected], reply.answer)


@pytest.mark.parametrize("bad_excerpt", [
    None,
    "Khoản 4. Trường hợp nhiều người cùng cộng tác thì chia theo mức đóng góp.",
    "Khoản 3. Dù hoàn thành cùng lúc, người được chọn nhận toàn bộ phần thưởng.",
])
def test_mismatched_or_unavailable_comparison_is_never_invented(clauses, bad_excerpt):
    doc, _ = clauses
    doc = doc.model_copy(update={"comparison_content": bad_excerpt})
    reply = inspect_qppl(PRIMARY + IMPLICIT, [doc])
    assert reply.reason == "reward_comparison_missing"
    assert "người hoàn thành đầu tiên được nhận thưởng" in reply.answer
    assert "chưa có đoạn chính văn" in reply.answer.lower()
    assert "chia đều" not in reply.answer


@pytest.mark.parametrize("query,expected", [
    (PRIMARY + IMPLICIT, True),
    (PRIMARY + EXPLICIT, True),
    (PRIMARY + " Hãy so sánh với khoản 3.", True),
    (PRIMARY + " Lưu ý đến khoản 3.", True),
    (PRIMARY + " Lưu ý trường hợp cùng hoàn thành vào cùng một thời điểm.", True),
    (PRIMARY + EXCLUDED, False),
    (PRIMARY, False),
    (PARALLEL, False),
    (PRIMARY + " Phân tích riêng khoản 3 Điều 572.", False),
    (PRIMARY + " So sánh với khoản 1 Điều 572 về trường hợp hoàn thành cùng lúc.", False),
    (PRIMARY.replace("2015", "2005") + IMPLICIT, False),
    (PRIMARY.replace("572", "571") + IMPLICIT, False),
    (PRIMARY.replace("khoản 2", "khoản 3") + IMPLICIT, False),
    (PRIMARY + ' Giữ nguyên trích dẫn “Hãy đối chiếu khoản 3”.', False),
])
def test_compare_only_when_the_question_sets_the_primary_scope(query, expected):
    from VietLawAssist_Cloud_V2.rag.qppl_comparison import reward_contrast

    assert reward_contrast(parse_legal_query(query, mode=ArchetypeMode.QPPL_STRUCTURE)) is expected


def test_two_equally_requested_clauses_keep_the_scope_check(clauses):
    doc, comparison = clauses
    reply = inspect_qppl(PARALLEL, [doc.model_copy(update={"comparison_content": comparison})])
    assert (reply.outcome, reply.reason) == ("clarification", "scope")


def test_conflicting_quote_does_not_gain_support_from_the_comparison(clauses):
    doc, comparison = clauses
    query = PRIMARY + IMPLICIT + f' Trích dẫn “{comparison.removeprefix("Khoản 3. ")}”.'
    reply = inspect_qppl(query, [doc.model_copy(update={"comparison_content": comparison})])
    assert (reply.outcome, reply.reason, reply.early) == ("clarification", "quote_mismatch", True)
