"""Protect case-specific roles in relationship analyses and composed answers."""

import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import (
    inspect_qhpl,
    qhpl_article_ids,
    qhpl_draft_issue,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


TRANSFER = (
    "Nhóm học tập chuyển nhầm 3,5 triệu đồng cho thủ quỹ cũ Dũng. "
    "Dũng nhận và không có căn cứ pháp luật để hưởng khoản tiền. "
    "Phân tích sự kiện, chủ thể, khách thể và nghĩa vụ phát sinh."
)
AGENCY = (
    "Hạnh ủy quyền hợp lệ cho Vân mua máy chiếu với giá đã thỏa thuận. "
    "Vân giao kết đúng phạm vi đại diện với đại lý. "
    "Ai là chủ thể có quyền và nghĩa vụ trong hợp đồng mua bán?"
)
GUARANTEE = (
    "Phong vay tiền Nhung. Hoài cam kết với Nhung trả thay tối đa mười hai triệu đồng "
    "khi Phong đến hạn mà không trả. Hãy xác định hai quan hệ và nghĩa vụ bảo lãnh."
)
SAFEKEEPING = (
    "Quỳnh giao chiếc máy ảnh cho cửa hàng của Đạt gửi giữ hai ngày theo mức tiền công đã thỏa thuận. "
    "Nêu căn cứ phát sinh, chủ thể, khách thể và nội dung chính."
)


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("qhpl-roles") / "articles.db")


@pytest.fixture(scope="module")
def documents(corpus):
    with CorpusStore(corpus) as store:
        return [store.get_doc_by_id("BLDS2015_D" + str(number), doc_type="article")
                for number in (138, 139, 141, 335, 336, 339, 340, 430, 463, 554, 555, 557, 559, 579, 580)]


@pytest.mark.parametrize("question, case, phrases", [
    (TRANSFER, "mistaken_transfer", ("Nhóm học tập", "Dũng", "3,5 triệu đồng", "khoản 2 Điều 579", "khoản 4 Điều 580")),
    (AGENCY, "represented_sale", ("Vân", "Hạnh", "đại lý", "khoản 1 Điều 139", "máy chiếu")),
    (GUARANTEE, "limited_guarantee", ("Phong", "Nhung", "Hoài", "mười hai triệu đồng", "Điều 340")),
    (SAFEKEEPING, "safekeeping", ("Quỳnh", "cửa hàng của Đạt", "chiếc máy ảnh", "hai ngày", "Điều 554")),
])
def test_resolution_uses_verified_sources_and_preserves_roles(question, case, phrases, documents, corpus):
    outcome = inspect_qhpl(question, documents)
    assert outcome is not None
    assert outcome.reason == case
    assert outcome.answer
    assert all(phrase.casefold() in outcome.answer.casefold() for phrase in phrases)
    assert outcome.source_ids == qhpl_article_ids(question)
    assert inspect_qhpl(question, []).answer is None
    assert qhpl_draft_issue(question, outcome.answer) is None
    with CorpusStore(corpus) as store:
        audit = audit_citations_against_corpus(
            outcome.answer, store, allowed_doc_ids=set(outcome.source_ids),
            query=question, mode=ArchetypeMode.QHPL_STRUCTURE,
        )["guardrail"]
    assert audit["total_citations"] == audit["verified_count"] > 0
    assert not audit.get("grounding_issue")
    assert audit.get("claim_entailment") != "CONTRADICTED"


@pytest.mark.parametrize("question, draft, phrase", [
    (TRANSFER, "Dũng chuyển nhầm tiền cho nhóm học tập.", "chuyển nhầm"),
    (TRANSFER, "Dũng đã nhận nhầm tiền. Nhóm học tập có nghĩa vụ trả lại tiền cho Dũng.", "hoàn trả"),
    (TRANSFER, "Nhóm học tập là một tổ chức phi chính phủ, có tư cách pháp nhân.", "pháp nhân"),
    (AGENCY, "Do Vân ký hợp đồng, Vân sẽ chịu nghĩa vụ trả tiền cho đại lý.", "Hạnh"),
    (AGENCY, "**Vân**: Nghĩa vụ thanh toán và quyền sở hữu máy chiếu.", "Hạnh"),
    (AGENCY, "Hạnh từ đủ 15 tuổi đến chưa đủ 18 tuổi.", "độ tuổi"),
    (GUARANTEE, "Phong nợ Nhung 12 triệu đồng.", "tiền vay"),
    (GUARANTEE, "Phạm vi bảo lãnh của Hoài là toàn bộ nghĩa vụ.", "giới hạn"),
    (GUARANTEE, "Hoài có quyền đòi Phong hoàn trả trước khi Hoài trả thay.", "đã thực hiện"),
    (SAFEKEEPING, "Đạt có quyền yêu cầu cửa hàng của Đạt trả lại máy ảnh.", "Quỳnh"),
    (SAFEKEEPING, "**Cửa hàng của Đạt** có tư cách pháp nhân.", "pháp nhân"),
])
def test_rejects_specific_case_contradictions(question, draft, phrase):
    assert phrase in (qhpl_draft_issue(question, draft) or "")


@pytest.mark.parametrize("question, draft", [
    (TRANSFER, "Dũng nhận nhầm tiền do nhóm học tập chuyển. Chưa đủ dữ kiện kết luận nhóm có tư cách pháp nhân."),
    (AGENCY, "Vân không có nghĩa vụ thanh toán bằng tư cách cá nhân. Hạnh là bên có nghĩa vụ trả giá."),
    (AGENCY, "Điều 138 cho phép người từ đủ 15 tuổi đến chưa đủ 18 tuổi đại diện trong phạm vi luật cho phép."),
    (GUARANTEE, "Nếu Phong không trả khi đến hạn thì Hoài trả thay trong giới hạn 12 triệu đồng. Hoài chỉ đòi hoàn trả phần đã thực hiện."),
    (GUARANTEE, "Chưa xác định khoản nợ gốc là 12 triệu đồng. Nghĩa vụ bảo lãnh có giới hạn."),
    (SAFEKEEPING, "Cửa hàng có quyền yêu cầu Quỳnh trả tiền công. Chưa xác định tư cách pháp nhân của cửa hàng."),
])
def test_valid_paraphrases_remain_eligible(question, draft):
    assert qhpl_draft_issue(question, draft) is None


@pytest.mark.parametrize("case", [
    TRANSFER.replace("chuyển nhầm", "dự định chuyển nhầm"),
    TRANSFER.replace("không có căn cứ pháp luật", "có căn cứ pháp luật"),
    AGENCY.replace("đúng phạm vi", "vượt phạm vi"),
    AGENCY.replace("hợp lệ", "vô hiệu"),
    GUARANTEE.replace("mà không trả", "và đã trả đủ"),
    GUARANTEE.replace("cam kết", "dự định cam kết"),
    SAFEKEEPING.replace("gửi giữ", "sửa chữa"),
    SAFEKEEPING.replace("giao chiếc", "chưa giao chiếc"),
])
def test_unestablished_or_conflicting_facts_have_no_symbolic_answer(case):
    assert not qhpl_article_ids(case)


def test_different_explicit_principal_is_preserved(documents):
    question = GUARANTEE.replace("vay tiền Nhung", "vay Nhung 50 triệu đồng")
    case = inspect_qhpl(question, documents)
    assert case and "50 triệu đồng" in case.answer
    assert "mười hai triệu đồng" in case.answer
    assert not qhpl_draft_issue(question, "Phong nợ Nhung 50 triệu đồng.")


def test_missing_clause_disables_symbolic_answer(documents):
    partial = [doc.model_copy(update={"content": doc.content.split("4. ", 1)[0]})
               if doc.doc_id == "BLDS2015_D580" else doc for doc in documents]
    case = inspect_qhpl(TRANSFER, partial)
    assert case and not case.answer and "580" in case.guidance


def test_scope_with_imperative_and_suffix_omitted(documents):
    question = (GUARANTEE.replace("mười hai triệu đồng", "mười hai triệu")
                .replace("Hãy xác định hai quan hệ", "Tách hai quan hệ và nêu"))
    case = inspect_qhpl(question, documents)
    assert case and case.answer and "mười hai triệu" in case.answer
    assert qhpl_draft_issue(question, "Phong nợ Nhung 12 triệu đồng.")
