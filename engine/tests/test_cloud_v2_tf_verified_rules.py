"""Verified outcomes for contrasting propositions and incomplete evidence."""
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    civil_test_source_requirements,
    verified_civil_test,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


@pytest.fixture(scope="module")
def sources(tmp_path_factory) -> dict:
    db: Path = build_pinned_corpus(tmp_path_factory.mktemp("tf-rules") / "corpus.db")
    with CorpusStore(db) as store:
        return {
            number: rows[0]
            for number in (117, 127, 132, 149, 212, 351, 393, 405, 574, 576, 579)
            if (rows := store.exact_article_lookup("BLDS2015", number))
        }


def assess(question, evidence):
    query = parse_legal_query(question, mode=ArchetypeMode.TRUE_FALSE)
    return verified_civil_test(query, evidence)


@pytest.mark.parametrize(("question", "article", "expected"), [
    ("Khi tranh chấp dân sự đã hết thời hiệu, Tòa án phải tự mình áp dụng thời hiệu kể cả khi không có bên nào yêu cầu. Giải thích theo BLDS 2015.", 149, False),
    ("Để Tòa án áp dụng thời hiệu trong vụ án dân sự, ít nhất một bên phải yêu cầu trước khi Tòa án cấp sơ thẩm tuyên bản án.", 149, True),
    ("Tòa án chỉ áp dụng thời hiệu vụ án dân sự khi có yêu cầu của một bên trước khi Tòa án sơ thẩm ra quyết định giải quyết vụ việc.", 149, True),
    ("Dù đã hết thời hiệu khởi kiện vụ án dân sự, Tòa án không được tự mình áp dụng thời hiệu khi chẳng bên nào yêu cầu.", 149, True),
    ("Nếu không có thỏa thuận và cũng không có thói quen được xác lập giữa các bên, sự im lặng của bên được đề nghị không được coi là chấp nhận đề nghị giao kết hợp đồng.", 393, True),
    ("Khi hai bên không có thỏa thuận hay thói quen nào về im lặng, im lặng vẫn là chấp nhận đề nghị giao kết hợp đồng.", 393, False),
    ("Im lặng luôn là chấp nhận đề nghị giao kết hợp đồng dân sự, kể cả khi hai bên không có thỏa thuận hoặc thói quen nào về im lặng.", 393, False),
    ("Chỉ vì thực hiện công việc có lợi cho người khác, một người luôn được thanh toán toàn bộ số tiền đã chi theo chế định thực hiện công việc không có ủy quyền.", 576, False),
    ("Người thực hiện công việc không có ủy quyền được thanh toán chi phí hợp lý kể cả khi kết quả công việc không đúng ý người có công việc.", 576, True),
    ("Đối với thực hiện công việc không có ủy quyền, không phải mọi khoản chi đều phải thanh toán.", 576, True),
    ("Nếu không có thỏa thuận và không có thói quen, im lặng không bao giờ được xem là chấp nhận đề nghị giao kết hợp đồng.", 393, True),
    ("Một người được lợi về tài sản không có căn cứ pháp luật làm người khác bị thiệt hại. Nhận định sau đúng hay sai? Người được lợi phải hoàn trả khoản lợi cho người bị thiệt hại. Giả sử không thuộc Điều 236 BLDS 2015.", 579, True),
    ("An chuyển nhầm 3,5 triệu đồng cho Bình và biết số tiền đã vào tài khoản của Bình. Bình không có căn cứ pháp luật để nhận tiền. Nhận định sau đúng hay sai? Bình không phải hoàn trả vì giữa họ không giao kết hợp đồng. Hãy giải thích.", 579, False),
    ("Đây là tài sản chung do các thành viên góp tiền mua và là nguồn thu nhập chủ yếu của gia đình. Nhận định sau đúng hay sai? Chỉ cần đa số thành viên đã thành niên và có năng lực hành vi dân sự đầy đủ đồng ý là đủ để bán tài sản. Giả sử không có luật khác quy định.", 212, False),
    ("Khi không có luật quy định khác, để bán bất động sản là tài sản chung của các thành viên gia đình phải có sự đồng ý của tất cả thành viên gia đình đã thành niên và có năng lực hành vi dân sự đầy đủ.", 212, True),
    ("Giao dịch dân sự do bị lừa dối đương nhiên vô hiệu ngay khi xác lập, không cần yêu cầu Tòa án tuyên bố vô hiệu.", 127, False),
    ("Người bị lừa dối có quyền yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu trong hai năm kể từ ngày biết hoặc phải biết giao dịch được xác lập do bị lừa dối.", 132, True),
    ("Thời hiệu yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu do bị lừa dối là 2 năm kể từ ngày ký giao dịch.", 132, False),
])
def test_decisive_conditions_have_verified_verdict(sources, question, article, expected):
    verdict = assess("Đúng hay sai? " + question if "đúng hay sai" not in question.lower() else question, list(sources.values()))
    assert verdict is not None
    assert (verdict.article, verdict.conclusion) == (article, expected)
    assert verdict.render().startswith("**ĐÚNG.**" if expected else "**SAI.**")
    assert "Ví dụ" in verdict.render()


@pytest.mark.parametrize("question", [
    "Tòa án bắt buộc áp dụng thời hiệu trong vụ án dân sự nếu bất kỳ người làm chứng nào yêu cầu trước khi Tòa án sơ thẩm ra bản án.",
    "Tòa án có thể áp dụng thời hiệu trong vụ án dân sự khi đã hết thời hiệu nhưng hai bên tranh cãi về người có quyền yêu cầu.",
    "Giải thích việc Tòa án tự mình áp dụng thời hiệu trong vụ án dân sự khi đã hết thời hiệu dù không bên nào yêu cầu, đồng thời tính thời hiệu bị gián đoạn.",
    "Nếu đã có thỏa thuận không chấp nhận bằng im lặng và không có thói quen nào, im lặng là chấp nhận đề nghị giao kết hợp đồng.",
    "Người có công việc luôn phải trả thù lao cho bất kỳ ai thực hiện công việc không có ủy quyền.",
    "Người thực hiện công việc không có ủy quyền phải hoàn trả toàn bộ tiền nhận ứng trước cho người có công việc.",
    "Sau khi trả nợ bằng chuyển khoản nhầm nội dung, người nhận không phải hoàn trả vì giữa hai bên có hợp đồng.",
    "An chuyển nhầm 3 triệu đồng cho Bình. Nhận định sau đúng hay sai? Bình phải hoàn trả và tự động phải bồi thường 3 triệu đồng.",
    "Mai chuyển nhầm 1 triệu đồng cho Phú. Phú không có căn cứ pháp luật để nhận. Nhận định đúng hay sai? Mai phải hoàn trả tiền cho Phú.",
    "Người được lợi về tài sản không có căn cứ pháp luật nhưng không làm người khác bị thiệt hại vẫn phải hoàn trả.",
    "Tòa án có quyền yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu do bị lừa dối trong hai năm từ lúc nạn nhân biết hoặc phải biết.",
    "Bán tài sản riêng là nguồn thu nhập chủ yếu của gia đình cần sự đồng ý của mọi thành viên gia đình.",
    "Dù khoản lợi có căn cứ pháp luật, người được lợi về tài sản làm người khác bị thiệt hại vẫn phải hoàn trả khoản lợi.",
    "Nếu bên kia lừa dối, giao dịch dân sự đương nhiên vô hiệu vì vi phạm điều cấm của luật.",
    "Thời hiệu yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu do bị lừa dối, nhầm lẫn hoặc do bị đe dọa luôn tính từ ngày ký hợp đồng.",
])
def test_decisive_rule_does_not_preempt_model_on_another_question(sources, question):
    assert assess(question, list(sources.values())) is None


def test_any_additional_article_used_must_be_verified(sources):
    question = (
        "Người thực hiện công việc không có ủy quyền luôn được thanh toán mọi khoản chi "
        "mà họ bỏ ra để thực hiện công việc đó."
    )
    costs = sources[576]
    definitions = sources[574]
    assert assess(question, [costs]) is None
    assert assess(question, [costs, definitions.model_copy(update={"verification_status": "curated_unverified"})]) is None
    assert assess(question, [costs, definitions.model_copy(update={"content": "Thực hiện công việc không có ủy quyền."})]) is None
    result = assess(question, [costs, definitions])
    assert result is not None and not result.conclusion
    assert "Điều 574 BLDS 2015" in result.render()
    assert "Khoản 1 Điều 576 BLDS 2015" in result.render()


def test_proposition_can_plan_corpus_lookup_without_asserting_unsupported_verdict():
    query = parse_legal_query(
        "Tòa án đương nhiên áp dụng thời hiệu dù không đương sự nào yêu cầu khi vụ án dân sự đã hết thời hiệu.",
        mode=ArchetypeMode.TRUE_FALSE,
    )
    assert civil_test_source_requirements(query) == ((149, 2),)
    assert verified_civil_test(query, []) is None
