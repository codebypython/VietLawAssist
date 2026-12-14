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
