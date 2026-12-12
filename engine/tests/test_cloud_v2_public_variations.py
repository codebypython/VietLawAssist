"""Test changes of person, word order, polarity and topic scope in public law."""
import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.public_propositions import explain

AUTHORITY = ("Giải thích vị trí của Tòa án nhân dân khi thực hiện quyền tư pháp "
             "trong cơ chế phân công, phối hợp và kiểm soát quyền lực nhà nước thống nhất.")
FINES = ("Đối chiếu phạt tiền hình sự với phạt tiền hành chính đối với cá nhân. "
         "Khi nào phạt tiền là hình thức chính hoặc bổ sung?")
PAIR = ("Ngày 8/9/2024, Mai và Hà cùng thực hiện một hành vi vi phạm hành chính. "
        "Người có thẩm quyền đã xử phạt Hà. Vì sao Mai vẫn có thể bị xử phạt?")
REVERSE = ("Người có thẩm quyền đã xử phạt Minh về một vi phạm hành chính. "
           "Sơn và Minh được xác định cùng thực hiện hành vi đó. "
           "Xử phạt Sơn có vi phạm nguyên tắc xử phạt một lần không? Giải thích.")


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("public")/"law.db")


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("query,refs,words", [
    (AUTHORITY, {"HP2013_D2","HP2013_D102"}, ("tư pháp","Nhân dân","xét xử")),
    (FINES, {"BLHS2015_D32","XLVPHC2012_D21"}, ("hình phạt chính","bổ sung","Điều 21")),
    (PAIR, {"XLVPHC2012_D3"}, ("Hà lần thứ hai","đối với Mai","Điều 3")),
    (REVERSE, {"XLVPHC2012_D3"}, ("Minh lần thứ hai","đối với Sơn","Không.")),
])
def test_general_explanations_reach_real_client(law,tmp_path,query,refs,words,stream):
    reply,_,calls=exchange(law,tmp_path/"store.db",query=query,mode="AUTO",stream=stream)
    assert calls == 0
    proof = reply["telemetry"]["final_provenance"]
    assert set(proof["verified_parts"]["source_ids"])==refs
    assert all(word in reply["answer"] for word in words)


@pytest.mark.parametrize("text", [
    PAIR.replace("phạt Hà", "phạt Lan"), PAIR.replace("sao Mai", "sao Hà"),
    PAIR.replace("Mai và Hà", "Hà và Hà"), PAIR.replace("cùng thực hiện", "không cùng thực hiện"),
    PAIR.replace("8/9/2024", "29/2/2023"), REVERSE.replace("Xử phạt Sơn", "Xử phạt Minh"),
    REVERSE.replace("đã xử phạt", "đã hủy quyết định xử phạt"),
    FINES.replace("cá nhân", "pháp nhân"), FINES + " Tính mức phạt tối đa.",
    FINES + " Căn cứ vào luật năm 1999.", FINES.replace("hành chính", "dân sự"),
    AUTHORITY + " Phân biệt với thẩm quyền xét xử phúc thẩm.",
    AUTHORITY + " Phân tích cả lập hiến.", AUTHORITY.replace("Tòa án", "Viện kiểm sát"),
    AUTHORITY + " Chính phủ có quyền sửa bản án không?",
])
def test_unanswered_subquestions_and_inconsistent_actors_are_not_matched(text):
    assert not explain(text)


@pytest.mark.parametrize("age", [16, 17, 18, 20, 21, 30])
@pytest.mark.parametrize("can_vote,can_run", [(False, False),(True,False),(False,True),(True,True)])
def test_eligibility_combines_two_separate_truth_values(age,can_vote,can_run):
    from VietLawAssist_Cloud_V2.backend.public_propositions import classify
    vote = "đã đạt điều kiện tuổi" if can_vote else "chưa đạt điều kiện tuổi"
    stand = "đủ tuổi" if can_run else "chưa đủ tuổi"
    q = (f"Bích là công dân Việt Nam, {age} tuổi tròn vào ngày 3/3/2025. "
         f"Mệnh đề Bích {vote} để bỏ phiếu bầu đại biểu Quốc hội "
         f"và cũng {stand} để ứng cử đại biểu Quốc hội đúng hay sai? Nêu căn cứ.")
    finding=classify(q)
    correct = (age >= 18) == can_vote and (age >= 21) == can_run
    assert finding and finding.explanation.startswith("ĐÚNG" if correct else "SAI")
    assert "Điều 27" in finding.explanation and "18 tuổi" in finding.explanation
    assert not classify(q.replace("Mệnh đề Bích", "Mệnh đề Minh"))
    assert not classify(q.replace("3/3/2025", "31/4/2025"))


@pytest.mark.parametrize("name,claim", [("Đào","Đào"),("Nam","Nam")])
def test_explicit_age_not_assumed_to_be_a_general_right(name,claim):
    from VietLawAssist_Cloud_V2.backend.public_propositions import classify
    q = (f"{name} là công dân Việt Nam, đủ 21 tuổi. Nhận định {claim} đủ tuổi bầu cử và đủ tuổi ứng cử đúng hay sai?")
    assert classify(q).explanation.startswith("ĐÚNG")
    assert not classify(q.replace("đủ tuổi ứng cử","đương nhiên trúng cử"))
    assert not classify(q.replace("và đủ tuổi", "hoặc đủ tuổi"))


CARELESS = ("Mai và Hậu làm việc độc lập, đều vô ý vi phạm quy tắc an toàn. "
            "Mỗi sai sót đều góp phần gây ra cùng một hậu quả. "
            "Vì có hậu quả chung nên hai người là đồng phạm. Kết luận đó đúng hay sai? Giải thích.")


@pytest.mark.parametrize("q", [CARELESS, CARELESS.replace("Mai và Hậu", "Hà và Hữu")])
def test_causation_does_not_supply_joint_intent(q):
    from VietLawAssist_Cloud_V2.backend.public_propositions import classify
    result=classify(q)
    assert result and result.explanation.startswith("SAI") and "Điều 17" in result.explanation
    assert not classify(q.replace("đều vô ý", "đều cố ý"))
    assert not classify(q.replace("là đồng phạm", "không phải là đồng phạm"))
    assert not classify(q+" Cả hai phải chịu mức phạt nào?")


ELECTOR = ("Hà là công dân Việt Nam, 17 tuổi tròn vào ngày 29/2/2024. "
           "Mệnh đề Hà chưa đạt điều kiện tuổi để bỏ phiếu bầu đại biểu Quốc hội "
           "và chưa đủ tuổi ứng cử đúng hay sai? Nêu căn cứ.")


@pytest.mark.parametrize("query", [
    ELECTOR.replace("Mệnh đề Hà", "Mệnh đề Hạ"),
    ELECTOR.replace("29/2/2024", "18/9/2099"),
    ELECTOR.replace("29/2/2024", "29/2/2023"),
    "Ngày 8/3/2023. " + ELECTOR,
    ELECTOR + " Khi nào được xóa tên khỏi danh sách cử tri?",
    CARELESS.replace("Mai và Hậu", "Mai và Mai"),
    CARELESS.replace("gây ra cùng một hậu quả", "có thể gây hai hậu quả riêng"),
])
def test_do_not_infer_a_joint_claim_outside_the_facts(query):
    from VietLawAssist_Cloud_V2.backend.public_propositions import classify
    assert classify(query) is None


@pytest.mark.parametrize("query,ref,verdict", [
    (ELECTOR, "HP2013_D27", "ĐÚNG"),
    (CARELESS, "BLHS2015_D17", "SAI"),
    (CARELESS.replace("làm việc độc lập", "tác nghiệp riêng")
             .replace("vi phạm quy tắc an toàn", "bỏ sót một bước an toàn")
             .replace("Vì có hậu quả chung nên hai người", "Vì hậu quả có nguyên nhân từ cả hai người nên phải coi họ"),
     "BLHS2015_D17", "SAI"),
])
def test_two_elements_in_auto(law, tmp_path, query, ref, verdict):
    reply, _, calls = exchange(law, tmp_path / "pair.db", query=query, mode="AUTO", stream=True)
    assert not calls and reply["answer"].startswith(verdict)
    assert reply["telemetry"]["final_provenance"]["verified_parts"]["source_ids"] == [ref]
