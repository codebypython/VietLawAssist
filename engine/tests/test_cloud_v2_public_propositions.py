"""Authority, joint intent and sufficiency in public-law true/false exercises."""
import pytest
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("citizen") / "law.db")


@pytest.mark.parametrize("age,label", [(17,"SAI"), (18,"ĐÚNG"), (19,"ĐÚNG"), (20,"ĐÚNG"), (21,"SAI"), (42,"SAI")])
def test_vote_and_candidacy_are_different_thresholds(law, tmp_path, age, label):
    question = (
        f"Tuấn là công dân Việt Nam, đủ {age} tuổi và đáp ứng các điều kiện khác. "
        "Nhận định “Tuấn đủ tuổi bầu cử nhưng chưa đủ tuổi ứng cử đại biểu Quốc hội” đúng hay sai?"
    )
    reply, _, calls = exchange(law, tmp_path/"voting.db", query=question, mode="AUTO", stream=True)
    assert not calls and reply["answer"].startswith(label)
    assert all(term in reply["answer"] for term in ("18", "21", str(age), "Điều 27"))
    proof = reply["telemetry"]["final_provenance"]
    assert proof["verified_parts"]["source_ids"] == ["HP2013_D27"]
    assert "điều kiện" in reply["answer"].lower()


@pytest.mark.parametrize("claim,label", [
    ("Chỉ cần Tòa án tuyên bản án kết tội thì nguyên tắc suy đoán vô tội không còn áp dụng", "SAI"),
    ("Bị cáo vẫn được suy đoán vô tội khi bản án kết tội chưa có hiệu lực pháp luật", "ĐÚNG"),
    ("Chỉ cần có bản án sơ thẩm kết tội là có thể coi người bị buộc tội là có tội", "SAI"),
])
def test_judgment_must_be_effective(law, tmp_path, claim, label):
    reply, _, calls = exchange(law, tmp_path/"court.db", query=f"Nhận định “{claim}” đúng hay sai? Giải thích.",
                               mode="AUTO", stream=False)
    assert not calls and reply["answer"].startswith(label)
    assert "khoản 1 Điều 31" in reply["answer"]
    assert "trình tự luật định" in reply["answer"] and "hiệu lực pháp luật" in reply["answer"]


@pytest.mark.parametrize("claim,label", [
    ("Chỉ cần hai người gây ra cùng một hậu quả là đã đủ để xác định đồng phạm", "SAI"),
    ("Hai người cùng vô ý gây một hậu quả là đồng phạm", "SAI"),
    ("Hai người vô ý gây thiệt hại không phải là đồng phạm", "ĐÚNG"),
    ("Đồng phạm đòi hỏi có hai người trở lên cố ý cùng thực hiện một tội phạm", "ĐÚNG"),
])
def test_joint_intent_not_just_shared_damage(law, tmp_path, claim, label):
    reply, _, calls = exchange(law, tmp_path/"fault.db", query=f"Nhận định “{claim}” đúng hay sai? Giải thích.",
                               mode="AUTO", stream=True)
    assert not calls and reply["answer"].startswith(label)
    assert "khoản 1 Điều 17" in reply["answer"]
    assert "cố ý cùng thực hiện" in reply["answer"]
    assert "hai người" in reply["answer"].lower()


@pytest.mark.parametrize("q", [
    "Tuấn sắp đủ 18 tuổi. Nhận định “Tuấn đủ tuổi bầu cử nhưng chưa đủ tuổi ứng cử” đúng hay sai?",
    "Mai 18 tuổi, Lan 25 tuổi. Nhận định “Lan đủ tuổi bầu cử nhưng chưa đủ tuổi ứng cử” đúng hay sai?",
    "Mai bị tước quyền bầu cử, đủ 20 tuổi. Nhận định “Mai có quyền bầu cử” đúng hay sai?",
    "Công dân 20 tuổi, không thể nói là chưa đủ tuổi ứng cử, đúng hay sai?",
    "Nhận định “Hai người vô ý gây thiệt hại không phải là đồng phạm” đúng hay sai? Ai phải bồi thường?",
    "Nhận định “Tuyên bản án vô tội là đủ để bị cáo có tội” đúng hay sai?",
    "Theo Hiến pháp 1992, nhận định “Chỉ cần Tòa án tuyên bản án kết tội thì nguyên tắc suy đoán vô tội không còn áp dụng” đúng hay sai?",
    "Đúng hay sai? Không phải hai người vô ý gây một hậu quả là không phải đồng phạm.",
    "Đề cho cùng gây thiệt hại. Nhận định “Đồng phạm không đòi hỏi có hai người trở lên cố ý cùng thực hiện một tội phạm” đúng hay sai?",
])
def test_secondary_questions_and_uncertain_scope_defer(q):
    from VietLawAssist_Cloud_V2.backend.public_propositions import classify
    assert classify(q) is None


def test_source_identity_and_operative_clause(law):
    from VietLawAssist_Cloud_V2.backend.public_propositions import classify
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    rule = classify("Đúng hay sai? Hai người cùng vô ý gây một hậu quả là đồng phạm.")
    with CorpusStore(law) as db:
        doc = db.get_doc_by_id("BLHS2015_D17")
    assert rule.render([doc])
    assert not rule.render([])
    for data in [{"doc_id":"BLHS2015_D12"}, {"is_active":False}, {"law_code":"BLDS2015"},
                 {"content":doc.content.replace("cố ý", "vô ý")}, {"article_number":3},
                 {"content":doc.content + " Sửa đổi."}]:
        assert not rule.render([doc.model_copy(update=data)])


@pytest.mark.parametrize("query,sources,expect", [
    ("So sánh phạt tiền trong xử phạt vi phạm hành chính và trong hình sự đối với cá nhân.",
     {"BLHS2015_D32", "XLVPHC2012_D21"}, ("điểm e khoản 2 Điều 32", "khoản 2 Điều 21", "bổ sung")),
    ("Giải thích vì sao nhiều người cùng thực hiện một hành vi vi phạm hành chính lại có thể đều bị xử phạt.",
     {"XLVPHC2012_D3"}, ("điểm d khoản 1 Điều 3", "mỗi người")),
    ("Tại sao Tòa án thực hiện quyền tư pháp mà quyền lực nhà nước vẫn thống nhất theo Hiến pháp 2013?",
     {"HP2013_D102", "HP2013_D2"}, ("khoản 3 Điều 2", "khoản 1 Điều 102", "kiểm soát")),
    ("Giải thích mọi người đều bình đẳng trước pháp luật trong giáo dục. Cho ví dụ.",
     {"HP2013_D16"}, ("khoản 1 Điều 16", "khoản 2 Điều 16", "tiêu chí", "điểm")),
])
def test_distinguish_branches_and_the_actual_law(law, tmp_path, query, sources, expect):
    reply, _, calls = exchange(law, tmp_path/"scoped.db", query=query, mode="AUTO", stream=True)
    assert not calls and all(part.casefold() in reply["answer"].casefold() for part in expect)
    proof = reply["telemetry"]["final_provenance"]
    assert proof["answer_source"] == "evidence_rule"
    assert set(proof["verified_parts"]["source_ids"]) == sources


@pytest.mark.parametrize("query", [
    "So sánh phạt tiền trong hình sự và hành chính với pháp nhân thương mại và cá nhân.",
    "So sánh phạt tiền trong hình sự và hành chính. Ai có thẩm quyền xử phạt?",
    "Tại sao Tòa án thực hiện quyền tư pháp mà quyền lực nhà nước vẫn thống nhất? Trình bày thủ tục kháng cáo.",
    "Giải thích nguyên tắc bình đẳng trước pháp luật trong giáo dục và giải quyết tranh chấp tuyển sinh này.",
    "Vì sao nhiều người cùng thực hiện một hành vi vi phạm hành chính, có một người 12 tuổi, ai bị phạt?",
])
def test_combined_or_person_specific_issue_is_not_covered(query):
    from VietLawAssist_Cloud_V2.backend.public_propositions import explain
    assert not explain(query)


def test_do_not_assume_future_law(monkeypatch):
    from datetime import date
    from VietLawAssist_Cloud_V2.backend import public_propositions as policy

    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2025, 6, 3)

    monkeypatch.setattr(policy, "date", FixedDate)
    text = ("Áp dụng pháp luật Việt Nam tại ngày 04/06/2025. Lan là công dân Việt Nam, đủ 18 tuổi. "
            "Nhận định Lan đủ tuổi bầu cử nhưng chưa đủ tuổi ứng cử đúng hay sai?")
    assert policy.classify(text) is None
    assert policy.classify(text.replace("04/06", "03/06")) is not None


def test_innocence_facts_and_claim_must_match():
    from VietLawAssist_Cloud_V2.backend.public_propositions import classify
    q = ("Tòa án sơ thẩm tuyên bản án kết tội Sơn. Bản án chưa có hiệu lực pháp luật. "
         "Nhận định chỉ cần Tòa án tuyên bản án kết tội thì nguyên tắc suy đoán vô tội "
         "không còn áp dụng với Hà đúng hay sai?")
    assert classify(q) is None
    assert classify(q.replace("Hà", "Sơn")) is not None
