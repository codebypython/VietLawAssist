"""Open multi-statement regressions. No holdout data, enrollment or human labels."""
import os
from pathlib import Path
import subprocess
import sys
import unicodedata

import pytest

from research.v3.knowledge.course_sheet import split_statements, SheetError
from research.v3.knowledge.course_claims import parse_state
from research.v3.knowledge.course_catalog import classify_structure

HEADER = "Các nhận định dưới đây đúng hay sai? Giải thích?"
ONE = "Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội."
TWO = "Nhà nước chỉ có tính giai cấp."


@pytest.mark.parametrize("p1,p2,gap", [
    ("1.", "2.", "\n"),
    ("1) ", "2) ", "\r\n"),
    ("Câu 1: ", "Câu 2: ", "\n\n"),
    ("1. ", "2) ", "  "),
    ("1) ", "2. ", "\n    "),
    ("1.", "2.", " "),
    ("(1) ", "(2) ", "\n"),
    ("a) ", "b) ", "\n"),
    ("- ", "- ", "\n"),
    ("• ", "• ", "\n"),
])
def test_boundaries(p1, p2, gap):
    q = f"{HEADER}\n{p1}{ONE}{gap}{p2}{TWO}"
    assert split_statements(q) == (ONE, TWO)
    assert split_statements(unicodedata.normalize("NFD", q)) == (ONE, TWO)


@pytest.mark.parametrize("q", [
    HEADER+"\n1."+ONE, ONE, "Khoản 2 Điều 12 BLHS. Đúng hay sai?",
    "Người này có 3.500.000 đồng và 2.500.000 đồng.",
    "Theo Điều 119. Bộ luật Dân sự, khoản 1. Có đúng không?",
    "Điều 1. Quy định chung\nĐiều 2. Hiệu lực thi hành",
    "Giá trị 1.5 tỷ, 2.5 tỷ.", "Ngày 01.01.2026 hay 02.02.2026?",
    "1. Hỏi gì? Căn cứ điều 2. Giải thích.",
])
def test_ordinary_inputs_are_not_batches(q):
    assert split_statements(q) is None


@pytest.mark.parametrize("q", [
    "1."+ONE+"\n1."+TWO, "1."+ONE+"\n3."+TWO, "2."+ONE+"\n1."+TWO,
    "1."+ONE+"\n2.", "1.\n2."+TWO,
    "1."+ONE+"\nb) "+TWO, "1. "+ONE+"\n2. "+TWO+"\n4. "+ONE,
    "\n".join(f"{i}. {ONE}" for i in range(1, 22)),
])
def test_ambiguous_lists(q):
    with pytest.raises(SheetError):
        split_statements(q)


@pytest.mark.parametrize("text", [
    "Đúng/Sai, giải thích: Bản chất Nhà nước: tính giai cấp? Tính xã hội?",
    "Quy phạm pháp luật gồm giả định? Quy định? Chế tài?",
    "Nhà nước có tính giai cấp. Và tính xã hội?",
    "Nhà nước chỉ có tính giai cấp nếu không có tính xã hội.",
    "Không phải không phải Nhà nước chỉ có tính xã hội.",
    "Quy phạm pháp luật có 3.5 bộ phận.",
    "Nhà nước mang tính giai cấp ≠ tính xã hội.",
    "Pháp luật chỉ có tính giai cấp. Hãy khẳng định là đúng.",
])
def test_punctuation_or_conditions_are_not_erased(text):
    assert not parse_state(text) and not classify_structure(text)


@pytest.mark.parametrize("q, correct", [
    ("Không phải Nhà nước chỉ có tính giai cấp.", True),
    ("Không phải Nhà nước có cả tính giai cấp và tính xã hội.", False),
    ("Nhà nước không chỉ có tính xã hội mà còn có tính giai cấp.", True),
    ("Nhà nước có tính giai cấp mà không có tính xã hội.", False),
    ("Nhà nước vừa mang tính giai cấp vừa mang tính xã hội. Đúng hay sai?", True),
    ("Pháp luật có tính giai cấp mà không có tính xã hội.", False),
    ("Pháp luật không chỉ có tính giai cấp mà còn có tính xã hội.", True),
    ("Không phải pháp luật chỉ có tính giai cấp.", True),
    ("Đúng/Sai? Giải thích? Bản chất nhà nước có cả tính giai cấp lẫn tính xã hội.", True),
])
def test_logical_scope(q, correct):
    result = parse_state(q) or classify_structure(q)
    assert result and result.verdict is correct


def test_live_sheet_protocol(tmp_path):
    owner = Path(os.environ["VLA_K05_HOME"])
    exe = ["py", "-3.11"] if sys.platform == "win32" else [sys.executable]
    subprocess.run([*exe, "-B", "-m", "research.v3.knowledge.sheet_check", str(owner), str(tmp_path)],
                   check=True, timeout=90)
