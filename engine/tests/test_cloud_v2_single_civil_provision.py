"""Whole-article scope is appropriate only if the evidence actually has a single rule."""
import pytest

from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.qppl_rules import inspect_qppl
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    db = tmp_path_factory.mktemp("single") / "test.db"
    build_vietlaw_db(db)
    return db


def question(n):
    return f"Phân tích giả định, quy định và chế tài theo Điều {n} Bộ luật Dân sự 2015."


def inspect_article(corpus, q, alter=None):
    with CorpusStore(corpus) as store:
        result = RAGPipelineV2(store).retrieve(q, mode=ArchetypeMode.QPPL_STRUCTURE)
        docs = result.evidence
        if alter is not None:
            docs = [docs[0].model_copy(update=alter)]
        return inspect_qppl(q, docs)


@pytest.mark.parametrize(("article", "party", "consequence"), [
    (359, "Bên có quyền", "kể từ thời điểm chậm tiếp nhận"),
    (360, "bên có nghĩa vụ", "toàn bộ thiệt hại"),
    (363, "bên vi phạm", "tương ứng với mức độ lỗi"),
    (602, "Chủ thể", "kể cả trường hợp chủ thể đó không có lỗi"),
    (608, "Cá nhân, pháp nhân", "bồi thường"),
])
def test_unnumbered_compensation_scope(corpus, article, party, consequence):
    decision = inspect_article(corpus, question(article))
    assert decision.outcome == "answer"
    assert decision.reference == f"Điều {article} BLDS 2015"
    assert "Khoản" not in decision.reference
    assert party.casefold() in decision.answer.casefold()
    assert consequence in decision.answer
    assert "phạt tiền hành chính" in decision.answer
    if article == 359:
        assert "tiếp nhận" in decision.answer.split("**Quy định**")[1].split("**Chế tài**")[0]
        assert "mọi rủi ro, chi phí" in decision.answer
        assert "trừ trường hợp luật có quy định khác" in decision.answer


@pytest.mark.parametrize("article", [117, 230, 332, 361, 364, 443, 584, 587, 594, 657])
def test_do_not_invent_a_single_provision(corpus, article):
    assert inspect_article(corpus, question(article)).outcome == "clarification"


@pytest.mark.parametrize("update", [
    {"is_active": False},
    {"exact_match": False},
    {"content": "Khoản 1. Bên nhận chậm thì phải bồi thường."},
    {"content": "1. Bên mua gây thiệt hại thì phải bồi thường."},
    {"content": "Người gây thiệt hại thì bị phạt 500 đồng."},
    {"content": "Bên mua gây thiệt hại thì phải bồi thường. Bên bán được miễn."},
    {"content": "Bên mua gây thiệt hại thì không phải bồi thường."},
    {"content": "Bên mua gây thiệt hại thì phải bồi thường và bị phạt hành chính."},
])
def test_reject_wrong_scope_or_unsupported_consequences(corpus, update):
    assert inspect_article(corpus, question(359), update).outcome != "answer"


def test_no_whole_article_override_of_quotes_and_dates(corpus):
    result = inspect_article(corpus, question(359) + " “Bên có nghĩa vụ chậm trả tiền”.")
    assert result.reason == "quote_mismatch" and result.early
    assert inspect_article(corpus, question(359).replace("2015", "2005")).outcome != "answer"
    assert inspect_article(corpus, question(359).replace("Điều", "khoản 1 Điều")).outcome != "answer"


@pytest.mark.parametrize("stream", [False, True])
def test_unnumbered_answer_survives_audit_and_history(corpus, tmp_path, stream):
    response, last, count = exchange(corpus, tmp_path / "readback.db", mode="AUTO",
                                      query=question(359), stream=stream)
    assert count == 2 and response["telemetry"]["answer_source"] == "evidence_rule"
    text = response["answer"]
    assert text == last["content"] == inspect_article(corpus, question(359)).answer
    assert "Khoản 1" not in text and "Điều 359" in text
    assert all(k in text for k in ["**Giả định**", "**Quy định**", "**Chế tài**"])


VALID = """**Giả định**

Bên có quyền chậm tiếp nhận việc thực hiện nghĩa vụ gây thiệt hại cho bên có nghĩa vụ.

**Quy định**

Bên có quyền phải tiếp nhận đúng thời hạn.

**Chế tài**

Bên có quyền phải bồi thường thiệt hại và chịu mọi rủi ro, chi phí từ khi chậm tiếp nhận, trừ khi luật quy định khác. Điều luật không có phạt tiền hành chính.

**Căn cứ** Điều 359 BLDS 2015."""


@pytest.mark.parametrize(("old", "new"), [
    ("Bên có quyền phải bồi thường", "Bên có nghĩa vụ phải bồi thường"),
    ("từ khi chậm tiếp nhận", "từ khi ký hợp đồng"),
    ("không có phạt tiền hành chính", "quy định phạt tiền hành chính 5 triệu đồng"),
    (", trừ khi luật quy định khác", ""),
    ("phải tiếp nhận đúng thời hạn", "phải trả nợ đúng thời hạn"),
    ("chịu mọi rủi ro", "không chịu mọi rủi ro"),
])
def test_wrong_direction_or_remedy_with_true_reference(corpus, tmp_path, old, new):
    wrong = VALID.replace(old, new)
    assert wrong != VALID
    result, _, _ = exchange(corpus, tmp_path / "wrong.db", mode="AUTO", query=question(359), replies=(wrong,))
    assert result["telemetry"]["answer_source"] == "evidence_rule"
    assert result["answer"] == inspect_article(corpus, question(359)).answer


def test_valid_repair_preserved(corpus, tmp_path):
    wrong = VALID.replace("từ khi chậm tiếp nhận", "kể từ ngày có phán quyết")
    result, _, count = exchange(corpus, tmp_path / "right.db", mode="AUTO", query=question(359),
                                replies=(wrong, VALID))
    assert count == 2 and result["telemetry"]["answer_source"] == "llm_repaired"
    assert result["answer"] == VALID


@pytest.mark.parametrize(("clause", "focus", "included", "absent"), [
    ("1 Điều 230", "nếu biết địa chỉ của người bỏ quên", "trả lại", "giao nộp"),
    ("1 Điều 230", "nếu không biết địa chỉ của người bỏ quên", "giao nộp", "trực tiếp cho người đánh rơi"),
    ("1 Điều 657", "về việc kiêm nhiệm", "thỏa thuận", "thù lao"),
])
def test_focus_holds_through_history(corpus, tmp_path, clause, focus, included, absent):
    q = f"Phân tích cấu trúc quy phạm tại khoản {clause} BLDS 2015 {focus}."
    result, last, _ = exchange(corpus, tmp_path / "scope.db", mode="AUTO", query=q, stream=True)
    assert result["telemetry"]["answer_source"] == "evidence_rule"
    text = last["content"]
    assert included in text and absent not in text and "không quy định chế tài" in text


@pytest.mark.parametrize(("article", "circumstances", "wrong"), [
    (657, "về người quản lý di sản", "Người quản lý di sản mặc nhiên là người phân chia trong mọi trường hợp."),
    (657, "về người quản lý di sản", "Chỉ một người thừa kế được tự cử người phân chia làm quản lý."),
    (230, "khi chưa biết địa chỉ người bỏ quên", "Người phát hiện được giữ tài sản vĩnh viễn."),
    (230, "nếu biết địa chỉ chủ tài sản", "Bắt buộc phải giao cho cơ quan công an trong mọi trường hợp."),
])
def test_valid_clause_cannot_legitimize_reversed_roles(corpus, tmp_path, article, circumstances, wrong):
    q = f"Phân tích quy phạm tại khoản 1 Điều {article} Bộ luật Dân sự 2015 {circumstances}."
    intended = inspect_article(corpus, q).answer
    draft = intended.split("**Quy định**")[0] + "**Quy định**\n\n" + wrong + "\n\n**Chế tài**" + intended.split("**Chế tài**")[1]
    result, _, _ = exchange(corpus, tmp_path / "rev.db", mode="AUTO", query=q, replies=(draft,))
    assert result["answer"] == intended
    assert result["telemetry"]["answer_source"] == "evidence_rule"


@pytest.mark.parametrize(("article", "focus", "replace", "substitute"), [
    (657, "về người quản lý di sản", "có thể kiêm vai trò", "có thể đồng thời là"),
    (230, "khi chưa biết địa chỉ", "Ủy ban nhân dân cấp xã", "UBND cấp xã"),
    (230, "khi biết địa chỉ", "trực tiếp cho người", "cho người"),
])
def test_equivalent_roles_can_pass(corpus, tmp_path, article, focus, replace, substitute):
    q = f"Phân tích quy phạm tại khoản 1 Điều {article} Bộ luật Dân sự 2015 {focus}."
    decision = inspect_article(corpus, q)
    draft = decision.answer.replace(replace, substitute)
    assert draft != decision.answer
    result, _, calls = exchange(corpus, tmp_path / "paraphrase.db", mode="AUTO", query=q, replies=(draft,))
    assert result["answer"] == draft and calls == 1
    assert result["telemetry"]["answer_source"] == "llm"


@pytest.mark.parametrize(("query", "mode"), [
    ("Phân tích quy phạm tại khoản 1 Điều 230 BLDS 2015.", "QPPL_STRUCTURE"),
    ("Phân tích QPPL ở Điều 360 Bộ luật Dân sự.", "QPPL_STRUCTURE"),
    ("Hãy phân tích quy phạm pháp luật tại khoản 1 Điều 657 BLDS.", "QPPL_STRUCTURE"),
    ("Đúng hay sai? Phân tích quy phạm ở Điều 360 BLDS.", "TRUE_FALSE"),
    ("So sánh hai cách phân tích quy phạm tại Điều 360 BLDS.", "GENERAL_THEORY"),
    ("Phân tích quy phạm xã hội và các vấn đề đạo đức.", "FREE_CHAT"),
    ("Phân tích quy phạm tại Điều 360 BLDS so với Điều 363 BLDS.", "FREE_CHAT"),
])
def test_cited_rule_analysis_intent(query, mode):
    from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
    assert detect_archetype_mode(query).value == mode
