"""Use explicit VPPL facts and the applicable statute to check liability claims."""

from datetime import date
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from engine.tests.test_v3_chat import body, server  # noqa: F401


AS_OF = date(2026, 12, 14)
LABOUR = (
    "Một công nhân trưởng thành tự rời vị trí trực máy trong giờ làm. "
    "Nội quy lao động hợp lệ yêu cầu người này làm đúng ca. Phân tích cấu thành vi phạm pháp luật."
)
PROPERTY = (
    "Lan lấy nhầm một chiếc áo khoác của Mai. Khi phát hiện lấy nhầm, Lan trả nguyên trạng. "
    "Hãy phân tích vi phạm pháp luật."
)
ADMIN_CLAIM = "Đây là vi phạm hành chính theo Điều 125 BLLD2019."
DAMAGE_CLAIM = (
    "Hậu quả thiệt hại: Chiếc áo khoác của Mai bị mất. "
    "Theo Điều 584 BLDS 2015, Lan phải bồi thường thiệt hại cho Mai."
)
DISCIPLINE = RetrievedDoc(
    doc_id="BLLD2019_D125", doc_type="article", title="Điều 125. Áp dụng hình thức xử lý kỷ luật sa thải",
    law_code="BLLD2019", article_number=125, effective_date="2021-01-01",
    verification_source="https://vbpl.vn/van-ban/45-2019-QH14",
    verification_status="verified_official", is_active=True, content=(
        "Hình thức xử lý kỷ luật sa thải được người sử dụng lao động áp dụng trong trường hợp sau đây:"
    ),
)
TORT = RetrievedDoc(
    doc_id="BLDS2015_D584", doc_type="article", title="Điều 584. Căn cứ phát sinh trách nhiệm bồi thường thiệt hại",
    law_code="BLDS2015", article_number=584, effective_date="2017-01-01",
    verification_source="https://vbpl.vn/van-ban/91-2015-QH13",
    verification_status="verified_official", is_active=True, content=(
        "1. Người nào có hành vi xâm phạm tính mạng, sức khỏe, danh dự, nhân phẩm, uy tín, tài sản, "
        "quyền, lợi ích hợp pháp khác của người khác mà gây thiệt hại thì phải bồi thường, "
        "trừ trường hợp Bộ luật này, luật khác có liên quan quy định khác."
    ),
)


@pytest.mark.parametrize("incorrect", [
    ADMIN_CLAIM,
    "**Loại vi phạm:** Hành chính (theo Điều 125 Bộ luật Lao động năm 2019).",
    "Theo khoản 4 Điều 125 BLLĐ 2019, đây là một vi phạm hành chính.",
])
def test_discipline_article_does_not_supply_administrative_offence(incorrect):
    issue = liability_issue(LABOUR, incorrect, (DISCIPLINE,), AS_OF)
    assert issue and "kỷ luật lao động" in issue and "quy phạm xử phạt" in issue


@pytest.mark.parametrize("answer", [
    "Đây là vi phạm kỷ luật lao động. Điều 125 BLLĐ 2019 chỉ áp dụng nếu đủ điều kiện sa thải.",
    "Đây không phải vi phạm hành chính theo Điều 125 BLLĐ 2019.",
    "Hành vi này chưa cấu thành vi phạm hành chính theo Điều 125 BLLĐ 2019.",
    "Bác nhận định đây là vi phạm hành chính theo Điều 125 BLLĐ 2019.",
    "Hành vi không được xếp vào vi phạm hành chính theo Điều 125 BLLĐ 2019.",
    "Chưa đủ căn cứ để kết luận đây là vi phạm hành chính theo Điều 125 BLLĐ 2019.",
    "Nói rằng đây là vi phạm hành chính theo Điều 125 BLLĐ 2019 là sai.",
    "Ví dụ, giả sử đây là vi phạm hành chính theo Điều 125 BLLĐ 2019 thì phải kiểm lại căn cứ.",
    "Đây là vi phạm hành chính theo Điều 125 BLLĐ 2019 và Nghị định 12/2022/NĐ-CP.",
    "Điều 125 BLLĐ 2019 điều chỉnh kỷ luật lao động. "
    "Hành vi dùng lao động chưa thành niên riêng biệt có thể bị xử phạt hành chính.",
])
def test_discipline_review_accepts_distinctions_and_qualified_discussion(answer):
    assert liability_issue(LABOUR, answer, (DISCIPLINE,), AS_OF) is None


def test_discipline_review_requires_verified_applicable_exact_source():
    for source, when in [
        (None, AS_OF),
        (DISCIPLINE, date(2019, 12, 14)),
        (DISCIPLINE.model_copy(update={"is_active": False}), AS_OF),
        (DISCIPLINE.model_copy(update={"verification_status": "curated_unverified"}), AS_OF),
        (DISCIPLINE.model_copy(update={"content": "Người có hành vi phải chịu trách nhiệm pháp lý."}), AS_OF),
    ]:
        assert liability_issue(LABOUR, ADMIN_CLAIM, (source,) if source else (), when) is None


@pytest.mark.parametrize("question,answer", [
    (PROPERTY, DAMAGE_CLAIM),
    ("Huy cầm nhầm túi của Tài rồi hoàn trả nguyên vẹn. Phân tích vi phạm pháp luật.",
     "Chiếc túi của Tài bị thất lạc. Căn cứ Điều 584 Bộ luật Dân sự 2015, Huy cần bồi thường thiệt hại."),
    ("An di chuyển một vật của hàng xóm. Việc di chuyển không gây thiệt hại. Phân tích vi phạm pháp luật.",
     "Theo Điều 584 BLDS 2015, An phải bồi thường thiệt hại."),
])
def test_no_tort_damages_from_invented_permanent_loss(question, answer):
    issue = liability_issue(question, answer, (TORT,), AS_OF)
    assert issue and "thiệt hại thực tế" in issue and "nhân quả" in issue


@pytest.mark.parametrize("question,answer", [
    (PROPERTY, "Lan đã trả áo còn nguyên. Chỉ bồi thường theo Điều 584 BLDS 2015 nếu phát sinh thiệt hại thực tế."),
    (PROPERTY, "Nếu tài sản bị mất thì Lan phải bồi thường thiệt hại theo Điều 584 BLDS 2015."),
    (PROPERTY, "Chiếc áo không bị mất. Lan không phải bồi thường thiệt hại theo Điều 584 BLDS 2015."),
    (PROPERTY, "Mai đề cập việc áo bị mất. Lan không cần bồi thường thiệt hại theo Điều 584 BLDS 2015."),
    (PROPERTY, "Ví dụ, nếu chứng minh chiếc áo bị mất thì cần bồi thường thiệt hại theo Điều 584 BLDS 2015."),
    (PROPERTY + " Trong vụ việc khác, Mai bị trộm tài sản.", DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "trả nguyên trạng, bên cạnh đó Mai bị mất cơ hội kinh doanh"), DAMAGE_CLAIM),
    (PROPERTY, "Xin kiểm tra xem tài sản có bị mất và người lấy có phải bồi thường thiệt hại theo Điều 584 BLDS 2015."),
    (PROPERTY, "Mai khai rằng áo bị mất. Lan phải bồi thường thiệt hại theo Điều 584 BLDS 2015."),
    (PROPERTY, "Lan phải bồi thường thiệt hại cho Mai theo Điều 584 BLDS 2015 vì áo được giữ trong nhiều ngày."),
    (PROPERTY.replace("trả nguyên trạng", "báo rằng áo đã bị mất"), DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "chưa trả nguyên trạng"), DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "trả nguyên trạng chiếc móc, còn áo đã mất"), DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "trả nguyên trạng nhưng Mai mất tiền thuê áo khác"), DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "nói rằng đã trả nguyên trạng"), DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "phải trả nguyên trạng"), DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "đến tìm Mai để trả nguyên trạng"), DAMAGE_CLAIM),
    (PROPERTY.replace("trả nguyên trạng", "trả nguyên trạng, nhưng áo đã bị mất trong thời gian cần dùng"),
     DAMAGE_CLAIM),
])
def test_property_review_does_not_infer_no_damage_from_return_alone(question, answer):
    assert liability_issue(question, answer, (TORT,), AS_OF) is None


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("vppl-liability-corpus") / "civil.db"
    build_vietlaw_db(path)
    with sqlite3.connect(path) as conn:
        for doc in (DISCIPLINE, TORT):
            # Mark the authored teaching fixture as verified for the wire test.
            # Independent replay uses the actual official corpus.
            result = conn.execute(
                "UPDATE articles SET content=?, verification_status=?, verification_source=?, "
                "effective_date=? WHERE id=?",
                (doc.content, doc.verification_status, doc.verification_source, doc.effective_date, doc.doc_id),
            )
            assert result.rowcount == 1
    return path


def test_real_v3_chat_repairs_misattributed_labour_sanction(server):
    client, worker = server
    query = LABOUR + " Giải thích thêm phạm vi Điều 125 BLLD 2019."
    common = (
        "**Phần 1. Xác định vi phạm pháp luật**\n"
        "Hành vi không hành động trong quan hệ lao động. Chủ thể thành niên, đủ năng lực trách nhiệm.\n"
        "**Phần 2. Phân tích cấu thành**\n"
        "Khách quan. Không có mặt khi đến giờ. Chủ quan. Lý trí — biết lịch trực. "
        "Ý chí — chủ động rời vị trí. Chủ thể là công nhân. Khách thể là trật tự lao động.\n"
        "**Phần 3. Xác định loại vi phạm**\n"
    )
    correct = common + "Xem xét kỷ luật lao động. Điều 125 BLLD 2019 quy định các trường hợp áp dụng sa thải."
    worker.drafts = [common + ADMIN_CLAIM, correct]
    result = client.post("/api/v1/chat", json=body(query, archetype_mode="VPPL_ELEMENTS", as_of=AS_OF.isoformat()))
    assert result.status_code == 200, result.text[:160]
    assert result.json()["answer"] == correct, result.json().get("telemetry")
    assert result.json()["telemetry"]["answer_source"] == "llm_repaired"
    assert len(worker.calls) == 2
    assert "kỷ luật lao động" in str(worker.calls[-1])
