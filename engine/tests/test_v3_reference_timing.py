from datetime import date
from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import governing_articles


def test_year_only_opening_labels_the_legal_reference_day(server):
    client, _ = server
    reply = client.post("/api/v1/chat", json=body(
        "Ông Hoa qua đời năm 2021, di sản ròng 180 triệu đồng, không có di chúc. "
        "Chỉ có một con là B. Hãy chia di sản."
    )).json()
    assert reply["provenance"]["as_of"] == "2021-12-31"
    assert any("chỉ nêu năm" in msg and "31/12/2021" in msg for msg in reply["provenance"]["warnings"])


def test_explicit_or_full_date_does_not_inherit_estate_year(server):
    client, _ = server
    getday = client.app.state.unified_rag.resolve_as_of
    q = "N mất cùng thời điểm năm 2023. Chia di sản thừa kế."
    assert getday(q) == date(2023, 12, 31)
    assert getday(q, date(2023, 9, 2)) == date(2023, 9, 2)
    assert getday("Bố qua đời năm 2020. A chết ngày 03/04/2022, chia di sản của A.") == date(2022, 4, 3)
    assert getday("Thẻ bị mất năm 2018.", inherited=date(2022, 4, 3)) == date(2022, 4, 3)
    assert getday("Người để lại di sản chết năm 2022. Mở thừa kế năm nào?") == date(2022, 12, 31)


def test_rank_contract_type_alongside_representation():
    parsed = parse_legal_query(
        "A ủy quyền cho B mua thiết bị theo danh mục, trong hạn mức đã gửi qua email. "
        "B giao kết hợp đồng đúng phạm vi đại diện với bên bán. Ai được nhận hàng?",
        mode=ArchetypeMode.QHPL_STRUCTURE,
    )
    articles = governing_articles(parsed)
    assert set(articles[:4]) == {"BLDS2015_D138", "BLDS2015_D139", "BLDS2015_D141", "BLDS2015_D430"}


def test_guarantee_keeps_recourse_and_loan_in_five_source_budget():
    from engine.tests.test_v3_retrieval import Legacy, article
    from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
    from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever
    guide = RetrievedDoc(doc_id="TH_CH04_SEC03_QHPL_ELEMENTS", doc_type="textbook",
                         title="Quan hệ pháp luật", content="Quyền và nghĩa vụ các bên.")
    docs = [article(n) for n in (463, 466, 335, 336, 339, 340)] + [guide]
    base = Legacy(docs, rubric=["BLDS2015_D463", guide.doc_id])
    base.store.get_doc_by_id = lambda key, **kw: next((d for d in docs if d.doc_id == key), None)
    result = UnifiedRetriever(base).retrieve(
        "Hà vay tiền. Công ty bảo lãnh đã trả thay, có quyền yêu cầu Hà hoàn trả không?",
        mode=ArchetypeMode.QHPL_STRUCTURE, as_of=date(2026, 12, 14),
    )
    laws = {f"BLDS2015_D{n}" for n in (335, 336, 339, 340, 463)}
    assert set(result.telemetry["top_k_ids"]) == laws
    assert laws == set(result.telemetry["required_evidence_ids"])
    assert len(result.evidence) == 5
    plain = UnifiedRetriever(base).retrieve(
        "Hai bên vay tiền không có lãi. Phân tích quan hệ pháp luật.",
        mode=ArchetypeMode.QHPL_STRUCTURE, as_of=date(2026, 12, 14),
    )
    assert guide.doc_id in plain.telemetry["required_evidence_ids"]
    assert not result.abstain.should_abstain


def test_guarantee_topic_does_not_override_explicit_other_statutes():
    for query in ("Bảo lãnh cho người nước ngoài nhập cảnh cần giấy tờ gì?",
                  "Điều 463 BLDS quy định gì về vay tiền có bảo lãnh?"):
        parsed = parse_legal_query(query, mode=ArchetypeMode.QHPL_STRUCTURE)
        assert "BLDS2015_D340" not in governing_articles(parsed)


def _study_retrieval(query, mode, docs):
    from engine.tests.test_v3_retrieval import Legacy
    from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever
    base = Legacy(docs)
    base.store.get_doc_by_id = lambda key, **kw: next((d for d in docs if d.doc_id == key), None)
    return UnifiedRetriever(base).retrieve(query, mode=mode, as_of=date(2026, 12, 14))


def test_multiple_explicit_study_topics_are_retained_before_optional_material():
    from engine.tests.test_v3_packing import textbook
    ids = ["TH_CH04_SEC01_QPPL_STRUCTURE", "TH_CH04_SEC03_QHPL_ELEMENTS", "PR_GT_PLDC_VPPL_ELEMENTS"]
    result = _study_retrieval(
        "Phân biệt quy phạm pháp luật, quan hệ pháp luật và vi phạm pháp luật.",
        ArchetypeMode.FREE_CHAT, [textbook(key, "Các thành phần.") for key in ids],
    )
    assert set(ids) <= set(result.telemetry["required_evidence_ids"])


def test_bequest_keeps_protected_share_rule_even_if_no_claimant_qualifies():
    from engine.tests.test_v3_retrieval import article
    result = _study_retrieval(
        "Di chúc của ông Bình có di tặng cho bạn. Cả hai con đã thành niên. Chia di sản.",
        ArchetypeMode.CIVIL_INHERIT, [article(i) for i in (612, 644, 646, 650, 651)],
    )
    assert "BLDS2015_D644" in result.telemetry["required_evidence_ids"]


def test_statutory_illustration_depends_on_retrieved_lesson_text():
    from engine.tests.test_v3_packing import textbook
    from engine.tests.test_v3_retrieval import article
    def retrieve(lesson):
        return _study_retrieval(
            "Giải thích sự biến pháp lý.", ArchetypeMode.GENERAL_THEORY,
            [textbook("TH_CH04_SEC04_LEGAL_EVENTS", lesson),
             *[article(n) for n in (155, 156, 157, 158, 159, 611)]],
        )
    example = retrieve("Cái chết tự nhiên làm phát sinh quan hệ mở thừa kế.")
    assert example.telemetry["top_k_ids"][0] == "TH_CH04_SEC04_LEGAL_EVENTS"
    assert "BLDS2015_D611" in example.telemetry["top_k_ids"]
    other = retrieve("Thiên tai có thể gây thiệt hại cho tài sản được bảo hiểm.")
    assert "BLDS2015_D611" not in other.telemetry["top_k_ids"]


def test_legal_event_definition_skips_unasked_act_glossaries():
    from engine.tests.test_v3_packing import textbook
    from engine.tests.test_v3_retrieval import article

    event = textbook("TH_CH04_SEC04_LEGAL_EVENTS", "Cái chết tự nhiên là sự biến pháp lý làm phát sinh quan hệ mở thừa kế.")
    inheritance = article(611)
    glossary = article(3, law="PCTN2018", effective="2019-07-01").model_copy(update={
        "title": "Giải thích từ ngữ",
        "content": "Điều 3. Giải thích từ ngữ\nTrong Luật này, các từ ngữ dưới đây được hiểu như sau:\n"
                   "1. Tham nhũng là hành vi của người có chức vụ, quyền hạn.",
    })
    another = article(4, law="SHTT2022", effective="2023-01-01").model_copy(update={
        "title": "Giải thích từ ngữ",
        "content": "Trong Luật này, các từ ngữ dưới đây được hiểu như sau:\n1. Quyền sở hữu trí tuệ.",
    })
    sources = [event, inheritance, glossary, another]
    questions = (
        "Trong môn Pháp luật đại cương, sự biến pháp lý là gì?",
        "Giải thích khái niệm sự kiện pháp lý. Cho một ví dụ.",
    )
    for question in questions:
        for mode in (ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT):
            result = _study_retrieval(question, mode, sources)
            assert not result.abstain.should_abstain
            assert {d.doc_id for d in result.evidence} == {event.doc_id, inheritance.doc_id}

    for statute_question in (
        "Trong Luật Phòng, chống tham nhũng, từ ngữ được giải thích ở Điều 3 như thế nào?",
        "Sự biến pháp lý là gì? Phân tích thêm Điều 3 Luật Phòng, chống tham nhũng.",
        "Tham nhũng được hiểu như thế nào?",
    ):
        result = _study_retrieval(statute_question, ArchetypeMode.FREE_CHAT, sources)
        assert glossary.doc_id in {d.doc_id for d in result.evidence}
