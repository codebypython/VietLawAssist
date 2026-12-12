"""Verify quoted passages, including numbered but unquoted blocks and parallel duties."""
import pytest
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.qppl_rules import inspect_qppl
from VietLawAssist_Cloud_V2.backend.qppl_clause_structure import split_statutory_clause
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("exact-block") / "law.db")


def quoted(db, n, k):
    # exact_article_lookup returns the parent article even when given the
    # clause number. Take only the requested clause, before any later one.
    with CorpusStore(db) as store:
        article, = store.exact_article_lookup("BLDS2015", n)
    clauses = ("\n" + article.content).partition(f"\n{k}. ")
    assert clauses[1]
    text = clauses[2].partition(f"\n{k + 1}. ")[0].strip()
    return (f"Áp dụng BLDS 2015 tại ngày 08/04/2024. Đọc toàn văn khoản {k} Điều {n}:\n\n"
            f"{k}. {text}\n\nXác định giả định, quy định và chế tài, nếu được thể hiện trong đoạn trích.")


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("n,k", [(166,1),(177,2)])
def test_distinguish_both_sides_and_each_independent_obligation(db, tmp_path, n, k, stream):
    text = quoted(db, n, k)
    reply, _, calls = exchange(db, tmp_path / "s.db", query=text, stream=stream, mode="AUTO")
    assert calls == 0 and reply["telemetry"]["answer_source"] == "evidence_rule"
    result = reply["answer"].casefold()
    condition, disposition = result.split("**quy định**")
    duty, penalty = disposition.split("**chế tài**")
    assert "không nêu chế tài trực tiếp" in penalty
    if n == 166:
        assert all(t in condition for t in ("chủ sở hữu", "chủ thể có quyền khác", "người sử dụng",
                                            "người được lợi", "không có căn cứ pháp luật"))
        assert "có quyền đòi lại tài sản" in duty
    else:
        assert "đào giếng" in condition and "công trình vệ sinh" in condition
        assert condition.count("đoạn ") == duty.count("đoạn ") == 2
        assert "vị trí hợp lý" not in duty.partition("đoạn 2")[0]
        assert "vệ sinh, an toàn" in duty.partition("đoạn 2")[2]


def test_disputed_unquoted_text_clarifies_instead_of_silently_substituting(db):
    edited = quoted(db, 166, 1).replace("không có căn cứ", "có căn cứ")
    with CorpusStore(db) as store:
        evidence = RAGPipelineV2(store).retrieve(edited, mode=ArchetypeMode.QPPL_STRUCTURE).evidence
    policy = inspect_qppl(edited, evidence)
    assert policy.early and policy.reason == "quote_mismatch"


def test_no_extension_of_structural_extraction_to_new_facts(db):
    from VietLawAssist_Cloud_V2.backend.qppl_rules import requests_clause_structure_only
    extra = quoted(db, 166, 1) + " Nếu Hà đã mua ngay tình, Hà có phải trả máy không?"
    assert not requests_clause_structure_only(extra)


@pytest.mark.parametrize("text", [
    "Khi đến hạn, bên thuê phải trả tiền. Nếu vi phạm, bên thuê bị phạt tiền.",
    "Khi mua, người mua phải trả tiền. Khi không trả, người mua phải bồi thường.",
    "Khi vi phạm hợp đồng, bên mua phải bồi thường. Khi vi phạm hợp đồng, bên bán phải bồi thường.",
])
def test_no_parallel_duties_for_conditional_remedies(text):
    rule = split_statutory_clause(text, "BLDS2015")
    assert rule is None or "Đoạn 1" not in rule.condition
