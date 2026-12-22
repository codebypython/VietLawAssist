"""Study comparisons can illustrate both outcomes without a heading."""
import pytest

from VietLawAssist_Cloud_V2.backend.v3_chat import rubric_issue


QUESTION = "Phân biệt cầm cố và thế chấp bằng ví dụ về chiếc ô tô. Ai giao tài sản?"
RULE = (
    "Theo Điều 309 BLDS 2015, bên cầm cố giao tài sản cho bên nhận cầm cố. "
    "Theo khoản 1 Điều 317 BLDS 2015, bên thế chấp không giao tài sản cho bên nhận thế chấp. "
    "Khoản 2 Điều 317 cho phép các bên thỏa thuận giao cho người thứ ba giữ."
)
CAR = (
    "Hoa dùng chiếc ô tô thuộc sở hữu của mình để bảo đảm khoản tiền vay từ Bình. "
    "Nếu cầm cố, Hoa giao ô tô cho Bình. Nếu thế chấp, Hoa giữ ô tô "
    "hoặc hai bên thỏa thuận để một người thứ ba giữ ô tô."
)


def issue(example, question=QUESTION):
    return rubric_issue("GENERAL_THEORY", f"{RULE}\n\n{example}", question=question, evidence_text=RULE)


@pytest.mark.parametrize(("asset", "example"), [
    ("ô tô", CAR),
    ("xe đạp", "Dũng vay tiền của Mai. Khi cầm cố, Dũng giao xe đạp cho Mai. Khi thế chấp, Dũng giữ xe đạp."),
    ("máy ảnh", "Khi thế chấp, An giữ máy ảnh. Nếu cầm cố, An giao máy ảnh cho Phúc."),
    ("xe máy", "Nếu cầm cố, A giao xe máy cho B. Khi thế chấp, A giữ xe máy."),
])
def test_two_concrete_alternatives_can_supply_the_example_without_a_label(asset, example):
    assert issue(example, QUESTION.replace("ô tô", asset)) is None


@pytest.mark.parametrize("example", [
    "",
    "Khi cầm cố, bên cầm cố giao tài sản. Khi thế chấp, bên thế chấp giữ tài sản.",
    CAR.replace("Hoa giữ", "Bình giữ"),
    CAR.replace("Hoa giao", "Hoa không giao"),
    CAR.replace("cho Bình", "cho Hoa"),
    CAR.replace("giao ô tô", "giao đồng hồ"),
    CAR.replace("giữ ô tô", "giao ô tô cho Bình"),
    CAR.replace("ô tô", "xe máy"),
    CAR.split("Nếu thế chấp")[0],
    CAR.replace("thỏa thuận", "không thỏa thuận"),
    CAR.replace("Nếu cầm cố", "Sai khi nói nếu cầm cố"),
    CAR.replace("Hoa giao ô tô cho Bình.", "Hoa giao ô tô cho Bình?"),
    "Nếu cầm cố, Bên giao ô tô cho Người. Nếu thế chấp, Bên giữ ô tô.",
])
def test_weak_or_inconsistent_illustration_still_needs_repair(example):
    assert "ví dụ" in issue(example)


def test_comparison_example_cannot_replace_an_unrelated_request():
    assert "ví dụ" in issue(CAR, "Nêu ví dụ về nghĩa vụ trả nợ khi tài sản thế chấp là ô tô.")
    assert issue("Ví dụ, bên cầm cố giao ô tô cho bên nhận cầm cố.") is None
