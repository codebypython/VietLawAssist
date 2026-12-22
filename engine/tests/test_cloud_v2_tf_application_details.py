"""Apply the verified civil-law rules to the facts stated in the question."""
import pytest

from VietLawAssist_Cloud_V2.backend.tf_verifier import verified_civil_test
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


@pytest.fixture(scope="module")
def evidence(tmp_path_factory):
    db = build_pinned_corpus(tmp_path_factory.mktemp("tf-detail") / "corpus.db")
    with CorpusStore(db) as store:
        return [
            row
            for article in (212, 579)
            for row in store.exact_article_lookup("BLDS2015", article)
        ]


def assess(question, evidence):
    return verified_civil_test(parse_legal_query(question, mode=ArchetypeMode.TRUE_FALSE), evidence)


@pytest.mark.parametrize(("payer", "recipient", "amount", "opening"), [
    ("Trần Hải", "Lê Quý", "4,75 triệu đồng", "Do nhập nhầm số tài khoản, "),
    ("Thư", "Vĩnh", "750.000 đồng", ""),
    ("Bảo", "Lâm", "425 USD", ""),
])
def test_mistaken_transfer_identifies_the_parties_and_amount(evidence, payer, recipient, amount, opening):
    transfer = "chuyển" if opening else "chuyển nhầm"
    question = (
        f"{opening}{payer} {transfer} {amount} cho {recipient}. "
        f"{recipient} biết mình không có căn cứ pháp luật để nhận khoản tiền này. "
        f"Nhận định đúng hay sai? Vì {recipient} không ký hợp đồng với {payer} "
        f"nên {recipient} không phải trả lại khoản tiền."
    )
    verdict = assess(question, evidence)
    assert verdict is not None and (verdict.article, verdict.conclusion) == (579, False)
    assert f"{recipient} phải hoàn trả {amount} cho {payer}" in verdict.explanation
    assert "Ví dụ" in verdict.render()
    assert assess(question, []) is None


@pytest.mark.parametrize("basis_fact,claim", [
    ("", "Dũng phải hoàn trả 575 nghìn đồng cho Hiền."),
    ("Hiền không có căn cứ pháp luật để giữ số tiền.", "Dũng phải hoàn trả."),
    ("Dũng không có căn cứ pháp luật để giữ số tiền.", "Dũng phải hoàn trả cho Vân."),
    ("Dũng không có căn cứ pháp luật để giữ số tiền.", "Dũng phải hoàn trả 675 nghìn đồng."),
    ("Dũng không có căn cứ pháp luật để giữ số tiền.", "Dũng phải hoàn trả một nửa khoản tiền."),
    (
        "Dũng không có căn cứ pháp luật để giữ số tiền. Hiền chuyển nhầm 15 USD cho Dũng.",
        "Dũng phải hoàn trả.",
    ),
])
def test_mistaken_transfer_defers_when_the_claim_is_not_grounded(evidence, basis_fact, claim):
    assert assess(
        f"Hiền chuyển nhầm 575 nghìn đồng cho Dũng. {basis_fact} Nhận định đúng hay sai? {claim}",
        evidence,
    ) is None


@pytest.mark.parametrize(("size", "consent", "asset", "income"), [
    ("bốn", "Ba", "chiếc máy ép dầu", "là nguồn thu nhập chủ yếu"),
    ("năm", "Bốn", "chiếc máy sấy nông sản", "tạo ra nguồn thu nhập chính"),
])
def test_family_income_asset_applies_the_rule_to_the_sale(evidence, size, consent, asset, income):
    question = (
        f"Một gia đình có {size} thành viên đã thành niên và có đầy đủ năng lực hành vi dân sự, "
        f"cùng đóng góp mua {asset} {income} của gia đình. Nhận định đúng hay sai? "
        f"{consent} người đồng ý đã đủ để bán {asset} dù thành viên còn lại phản đối. "
        "Giả sử không có luật khác quy định."
    )
    verdict = assess(question, evidence)
    assert verdict is not None and (verdict.article, verdict.conclusion) == (212, False)
    assert asset in verdict.explanation
    assert "nguồn thu nhập chủ yếu" in verdict.explanation
    assert "thành viên còn lại phản đối" in verdict.explanation
    assert "tất cả thành viên gia đình đã thành niên và có đầy đủ năng lực hành vi dân sự" in verdict.explanation
    assert "đều phải ký" not in verdict.explanation
    assert "Ví dụ" in verdict.render()
    assert assess(question, []) is None


@pytest.mark.parametrize("asset_fact,condition,claim", [
    (
        "cùng góp tiền mua chiếc máy xay, chỉ mang lại thu nhập phụ",
        "",
        "Hai người đồng ý đã đủ để bán chiếc máy xay dù thành viên còn lại phản đối.",
    ),
    (
        "cùng góp tiền mua chiếc máy xay là nguồn thu nhập chủ yếu",
        "Giả sử không có luật khác quy định.",
        "Hai người đồng ý đã đủ để bán chiếc xe tải dù thành viên còn lại phản đối.",
    ),
    (
        "cùng góp tiền mua chiếc máy xay là nguồn thu nhập chủ yếu",
        "Giả sử luật khác cho phép đa số quyết định.",
        "Hai người đồng ý đã đủ để bán chiếc máy xay dù thành viên còn lại phản đối.",
    ),
    (
        "cùng góp tiền mua chiếc máy xay là nguồn thu nhập chủ yếu",
        "",
        "Phải có sự đồng ý của tất cả thành viên gia đình, kể cả người chưa thành niên, để bán máy.",
    ),
    (
        "cùng góp tiền mua chiếc máy xay là nguồn thu nhập chủ yếu",
        "Giả sử không có luật khác quy định.",
        "Phải có sự đồng ý của tất cả thành viên gia đình đủ điều kiện và từng người đều phải ký hợp đồng bán máy.",
    ),
])
def test_family_property_defers_when_material_conditions_change(evidence, asset_fact, condition, claim):
    assert assess(
        "Gia đình có ba thành viên thành niên, có năng lực hành vi dân sự đầy đủ, "
        f"{asset_fact} của gia đình. Nhận định đúng hay sai? {claim} {condition}",
        evidence,
    ) is None
