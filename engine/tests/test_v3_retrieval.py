from datetime import date

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainGate, AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle
from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever


AS_OF = date(2026, 12, 14)


def article(number, *, law="BLDS2015", effective="2017-01-01", active=True):
    return RetrievedDoc(
        doc_id=f"{law}_D{number}", doc_type="article", title=f"Điều {number}. Quyền và nghĩa vụ",
        content="1. Người này phải thực hiện nghĩa vụ.\na) Có sự đồng ý.\nb) Trừ trường hợp được miễn.\n2. Điều kiện đi kèm có thể thay đổi kết luận.",
        article_number=number, law_code=law, is_active=active, effective_date=effective,
        verification_status="verified_official", verification_source="https://example.org/law",
    )


class Store:
    corpus_sha256 = "fixture"

    def __init__(self, docs):
        self.docs = docs

    def exact_article_lookup(self, law, number, *, include_inactive=False):
        return [
            doc.model_copy(update={"exact_match": True})
            for doc in self.docs
            if (law is None or doc.law_code == law) and doc.article_number == number
            and (include_inactive or doc.is_active)
        ]


class Legacy:
    max_context_chars = 6500
    abstain_gate = AbstainGate()
    reranker = None

    def __init__(self, docs, *, rubric=(), reason=AbstainReason.ABSTAIN_LOW_CONFIDENCE):
        self.store = Store(docs)
        self.reason = reason
        self.rubric = list(rubric)
        self.docs = docs

    def retrieve(self, query, *, mode, top_k):
        docs = self.docs[:top_k]
        return EvidenceBundle(
            query=query, mode=mode, corpus_sha256=self.store.corpus_sha256,
            evidence=docs,
            abstain=AbstainDecision(
                should_abstain=self.reason != AbstainReason.PASS_EVIDENCE,
                reason=self.reason, message_vi="fixtures",
            ),
            telemetry={"rubric_context_ids": self.rubric, "reranker_degraded": True},
        )


class Academic:
    def search(self, query, *, limit):
        return [{
            "doc_id": "textbook_2023:414",
            "source_id": "textbook_2023",
            "title": "Quan hệ pháp luật",
            "chapter": 4,
            "chapter_title": "Quan hệ pháp luật",
            "content": "Quan hệ pháp luật là quan hệ xã hội được quy phạm pháp luật điều chỉnh.",
            "spans": [{"pdf": 47, "printed": 39, "first_line": 6, "last_line": 14}],
            "review_status": "verified",
        }]


def test_explicit_point_keeps_scope_and_sibling_exception():
    rag = UnifiedRetriever(Legacy([article(123), article(644)]))
    result = rag.retrieve("Phân tích điểm a khoản 1 Điều 644 BLDS 2015.", as_of=AS_OF)
    assert not result.abstain.should_abstain
    assert result.evidence[0].doc_id == "BLDS2015_D644"
    assert "Trừ trường hợp" in result.formatted_context
    assert result.telemetry["required_evidence_ids"] == ["BLDS2015_D644"]
    assert result.telemetry["resolved_explicit_refs"][0]["point"] == "a"


def test_nonexistent_point_blocks_without_sibling_substitution():
    result = UnifiedRetriever(Legacy([article(644)])).retrieve(
        "Điểm z khoản 1 Điều 644 BLDS 2015 quy định gì?", as_of=AS_OF,
    )
    assert result.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE
    assert result.formatted_context == ""
    assert any("Điểm z" in label for label in result.missing_citations)


def test_temporal_binding_and_ambiguous_number():
    original = article(9, law="BLHS2015")
    competing = article(9, law="BLDS2015", effective="2024-01-01")
    rag = UnifiedRetriever(Legacy([original, competing]))
    assert rag.retrieve("Điều 9 nói gì?", as_of=AS_OF).abstain.should_abstain
    dated = rag.retrieve("Điều 9 BLDS 2015 nói gì?", as_of=date(2020, 1, 1))
    assert dated.abstain.should_abstain
    assert "BLDS2015_D9" not in {d.doc_id for d in dated.evidence}


def test_authorized_resolver_gates_applicability_and_preserves_provenance():
    class Legal:
        def resolve(self, doc, as_of):
            if doc.doc_id == "BLDS2015_D9" and as_of.year == 2024:
                return doc.model_copy(update={"content": "1. Bản chính thức.", "effective_date": "2024-01-01"})
            return None

    rag = UnifiedRetriever(Legacy([article(9), article(8)]), legal=Legal())
    result = rag.retrieve("Giải thích Điều 9 BLDS 2015.", as_of=date(2024, 7, 1))
    assert [doc.doc_id for doc in result.evidence] == ["BLDS2015_D9"]
    assert "Bản chính thức" in result.formatted_context
    assert rag.retrieve("Điều 9 BLDS 2015", as_of=AS_OF).abstain.should_abstain


def test_pin_all_mandatory_beyond_top_k_and_report_separate_ranks():
    docs = [article(i) for i in range(611, 618)]
    rag = UnifiedRetriever(Legacy(docs, rubric=[doc.doc_id for doc in docs]))
    result = rag.retrieve("Chia di sản theo pháp luật", mode=ArchetypeMode.CIVIL_INHERIT, as_of=AS_OF, top_k=3)
    assert len(result.evidence) == len(docs)
    assert len(result.telemetry["top_k_ids"]) == 3
    assert len(result.telemetry["required_evidence_ids"]) == len(docs)


def test_academic_passage_opens_theory_with_source_role_and_dual_pages():
    rag = UnifiedRetriever(Legacy([]), academic=Academic())
    result = rag.retrieve("Quan hệ pháp luật là gì?", mode=ArchetypeMode.GENERAL_THEORY, as_of=AS_OF)
    assert result.abstain.reason == AbstainReason.PASS_EVIDENCE
    key = result.evidence[0].doc_id
    assert result.telemetry["academic_citations"][key]["citation_role"] == "academic"
    assert "47" in result.formatted_context and "39" in result.formatted_context


def test_academic_cannot_replace_missing_law_or_out_of_scope_citation():
    rag = UnifiedRetriever(Legacy([]), academic=Academic())
    for q in ("Điều 800 BLDS 2015", "Điều 7 Luật Đầu tư nói gì?"):
        result = rag.retrieve(q, mode=ArchetypeMode.GENERAL_THEORY, as_of=AS_OF)
        assert result.abstain.should_abstain
        assert not result.formatted_context


def test_academic_does_not_alone_ground_concrete_inheritance():
    rag = UnifiedRetriever(Legacy([]), academic=Academic())
    result = rag.retrieve("Quan hệ pháp luật về chia di sản", mode=ArchetypeMode.CIVIL_INHERIT, as_of=AS_OF)
    assert result.abstain.should_abstain


def test_absent_mandatory_support_causes_abstention():
    docs = [article(612), article(615, effective="2030-01-01")]
    rag = UnifiedRetriever(Legacy(docs, rubric=[doc.doc_id for doc in docs]))
    result = rag.retrieve("Chia di sản sau khi thanh toán nợ", mode=ArchetypeMode.CIVIL_INHERIT, as_of=AS_OF)
    assert result.abstain.should_abstain
    assert result.telemetry["missing_required_evidence_ids"] == ["BLDS2015_D615"]


def test_qppl_keeps_target_clause_in_solver_compatible_shape():
    raw = article(644).model_copy(update={
        "comparison_content": "Khoản 2. Điều kiện đi kèm có thể thay đổi kết luận.",
    })
    result = UnifiedRetriever(Legacy([raw])).retrieve(
        "Phân tích điều kiện và quy định của khoản 1 Điều 644 BLDS 2015.",
        mode=ArchetypeMode.QPPL_STRUCTURE, as_of=AS_OF,
    )
    assert result.evidence[0].content.startswith("Khoản 1.")
    assert "Trừ trường hợp" in result.formatted_context
    assert "Điều kiện đi kèm" in result.formatted_context


def test_benchmark_separates_top_five_from_packed_retention_and_records_missing_scores():
    from research.v3.unified.retrieval_benchmark import score_case, summarize

    docs = [article(i) for i in range(611, 618)]
    rag = UnifiedRetriever(Legacy(docs, rubric=[doc.doc_id for doc in docs]))
    case = {
        "id": "fixture", "mode": "CIVIL_INHERIT", "question": "Điều kiện thực hiện nghĩa vụ là gì?",
        "required_sources": ["BLDS2015:611.1.a", "BLDS2015:611.1.z", "BLDS2015:617"],
    }

    without_prompt = score_case(rag, case, AS_OF)
    assert without_prompt["found_at_5"] == ["BLDS2015:611.1.a"]
    assert summarize([without_prompt])["prompt_retention"]["rate"] is None
    scored = score_case(rag, case, AS_OF, pack=lambda bundle: {doc.doc_id for doc in bundle.evidence})
    report = summarize([scored])
    assert report["recall_at_5"]["rate"] == 1 / 3
    assert report["prompt_retention"]["rate"] == 2 / 3


def test_reference_date_uses_named_event_and_real_today(monkeypatch):
    monkeypatch.setattr("VietLawAssist_Cloud_V2.rag.unified.vietnam_today", lambda: date(2026, 12, 15))
    class Legal:
        checked_through = date(2025, 12, 31)

        def resolve(self, doc, as_of):
            return doc

    rag = UnifiedRetriever(Legacy([]), legal=Legal())
    assert rag.resolve_as_of("H sinh ngày 01/01/2010, hành vi xảy ra ngày 16/04/2025.") == date(2025, 4, 16)
    assert rag.resolve_as_of("Cho biết căn cứ hiện hành") == date(2026, 12, 15)
    assert rag.resolve_as_of("Cho biết căn cứ hiện hành", date(2027, 2, 19)) == date(2027, 2, 19)


def test_portable_curriculum_catalog_contains_only_textbook_rows(tmp_path):
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from research.v3.unified.retrieval_course import build_course_catalog

    path = tmp_path / "curriculum.sqlite"
    result = build_course_catalog(path)
    with CorpusStore(path) as store:
        assert result["textbook_chunk_count"] == "71"
        assert all(doc.doc_type == "textbook" for doc in store.get_all_corpus_docs_ordered())
        assert store.get_doc_by_id("TH_CH04_SEC01_QPPL_STRUCTURE", doc_type="textbook")
        assert store.search_fts_textbook("Quy phạm pháp luật")
        assert not store.exact_article_lookup("BLDS2015", 644)


def test_explicit_article_can_be_found_only_in_the_new_catalog():
    class Legal:
        def get_article(self, key, as_of):
            return article(617) if key == "BLDS2015_D617" and as_of == AS_OF else None

        def resolve(self, doc, as_of):
            return None

    result = UnifiedRetriever(Legacy([]), legal=Legal()).retrieve("Điều 617 BLDS 2015", as_of=AS_OF)
    assert not result.abstain.should_abstain
    assert result.evidence[0].doc_id == "BLDS2015_D617"
    assert result.evidence[0].exact_match
