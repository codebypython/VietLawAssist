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
