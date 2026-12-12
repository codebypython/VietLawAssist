"""Analyze the duties and parties in the first clause of Article 230."""
import json
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def clause():
    corpus = (
        Path(__file__).resolve().parents[2]
        / "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_statutes_2026.json"
    )
    civil_code = next(law for law in json.loads(corpus.read_text(encoding="utf-8"))["documents"]
                      if law["code"] == "BLDS2015")
    article = next(item for item in civil_code["articles"] if item["article_number"] == 230)
    return article["full_text"].split("\n2. ", 1)[0].removeprefix("1. ")


def analyze(query, text):
    from VietLawAssist_Cloud_V2.backend.qppl_found_property import found_property_sections

    return found_property_sections(query, text)


@pytest.mark.parametrize("query", [
    "Tách ba bộ phận quy phạm khi người nhặt được đồ nhưng không biết địa chỉ của người làm mất.",
    "Giải khoản 1 Điều 230 trong trường hợp bên nhặt chưa biết được địa chỉ người làm rơi.",
    "Neu nguoi nhat khong ro dia chi cua nguoi bo quen thi thu tuc ra sao?",
])
def test_unknown_address_and_distinct_recipient_duties(clause, query):
    condition, disposition, sanction = analyze(query, clause)
    assert "không biết địa chỉ" in condition
    assert "đánh rơi hoặc bỏ quên" in condition
    assert condition.lower().startswith("người phát hiện")
    assert "; người phát hiện" not in disposition
    finder, recipient = disposition.split("\n\n", 1)
    assert finder.startswith("Người phát hiện phải thông báo hoặc giao nộp")
    assert "cấp xã nơi gần nhất" in finder
    assert "trả lại tài sản trực tiếp" not in disposition
    assert recipient.startswith("Cơ quan tiếp nhận")
    assert "thông báo công khai" in recipient
    assert "trường hợp đã nhận tài sản" in recipient.lower()
    assert "người giao nộp" in recipient
    assert "kết quả xác định chủ sở hữu" in recipient
    assert "Khoản 1" in sanction and "chế tài trực tiếp" in sanction
    assert "Khoản 2" not in sanction


@pytest.mark.parametrize("query", [
    "Giải cấu trúc quy phạm nếu bên nhặt đã biết địa chỉ của người đánh rơi.",
    "Chỉ xét nếu biết được địa chỉ của người quên đồ.",
    "Trường hợp biết rõ địa chỉ người làm rơi thì xử lý thế nào?",
])
def test_known_address_has_direct_duty_only(clause, query):
    condition, disposition, sanction = analyze(query, clause)
    assert "biết địa chỉ" in condition and "không biết địa chỉ" not in condition
    assert "thông báo hoặc trả lại tài sản trực tiếp" in disposition
    assert "giao nộp" not in disposition and "công khai" not in disposition
    assert "chế tài trực tiếp" in sanction


@pytest.mark.parametrize("query", [
    "Trình bày giả định, quy định và chế tài tại khoản 1 Điều 230 BLDS 2015.",
    "So sánh nếu người phát hiện biết và không biết địa chỉ người bỏ quên.",
    "Phân tích cả hai trường hợp của khoản 1, kể cả khi không rõ địa chỉ người kia.",
    "Người tìm thấy biết tên của người bị mất nhưng chưa có chi tiết về địa chỉ. Giải khoản 1.",
])
def test_unqualified_or_explicit_full_scope_covers_both_branches(clause, query):
    condition, disposition, _ = analyze(query, clause)
    assert "biết hay không biết địa chỉ" in condition
    assert "trả lại tài sản trực tiếp" in disposition
    assert "thông báo hoặc giao nộp" in disposition
    assert disposition.count("thông báo công khai") == 1


def test_orthographic_and_line_break_variants(clause):
    query = "Phân tích khoản 1 Điều 230 trường hợp chưa rõ địa chỉ của người bỏ quên."
    unicode_variant = " ".join(clause.replace("Uỷ", "Ủy").split())
    assert analyze(query, unicode_variant) == analyze(query, clause)


@pytest.mark.parametrize(("old", "replacement"), [
    ("thông báo hoặc giao nộp", "phải tự giữ"),
    ("hoặc trả lại tài sản", ""),
    ("công an cấp xã nơi gần nhất", "công an cấp huyện"),
    ("phải thông báo cho người đã giao nộp", "không phải thông báo cho người đã giao nộp"),
    ("thông báo công khai", "thông báo riêng"),
])
def test_changed_statutory_duty_requires_new_verification(clause, old, replacement):
    assert old in clause
    assert analyze("Phân tích khoản 1.", clause.replace(old, replacement, 1)) is None


def test_rejects_partial_and_mixed_passages(clause):
    initial_duty = clause.split("\n", 1)[0]
    assert analyze("Phân tích khoản 1.", initial_duty) is None
    assert analyze("Phân tích khoản 1.", clause.split("; nếu", 1)[0]) is None
    assert analyze("Phân tích khoản 1.", clause + "\n2. Một khoản khác.") is None
