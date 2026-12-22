"""Open examples only, including wrong senses and proposition boundaries."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from research.v3.knowledge.course_chat import civil_form, course_proposition
from research.v3.knowledge.course_claims import NATURE, FUNCTIONS

IMPL = "TH_CH05_SEC01_LAW_IMPLEMENTATION"
ORIGIN = "TH_CH01_SEC01_STATE_ORIGIN"
EXPRESSION = "TH_CH04_SEC02_QPPL_EXPRESSION"
EVENT = "TH_CH04_SEC04_LEGAL_EVENTS"


@pytest.mark.parametrize("q,verdict,ref", [
    ("Nhà nước luôn mang tính giai cấp, đúng hay sai?", True, NATURE),
    ("Hãy cho biết nhận định sau đúng hay sai: Bản chất Nhà nước có tính xã hội.", True, NATURE),
    ("Bất kỳ nhà nước nào cũng có cả tính giai cấp và tính xã hội.", True, NATURE),
    ("Mọi nhà nước đều chỉ có tính giai cấp.", False, NATURE),
    ("Nhà nước không có tính giai cấp cũng không có tính xã hội.", False, NATURE),
    ("Chức năng đối nội và chức năng đối ngoại của Nhà nước loại trừ nhau.", False, FUNCTIONS),
    ("Theo quan điểm Mác - Lênin, Nhà nước là một hiện tượng lịch sử.", True, ORIGIN),
    ("Nhà nước là hiện tượng vĩnh cửu. Đúng hay sai?", False, ORIGIN),
    ("Nhà nước xuất hiện cùng với sự xuất hiện của xã hội loài người.", False, ORIGIN),
    ("Trong xã hội cộng sản nguyên thủy đã có nhà nước.", False, ORIGIN),
    ("Xã hội cộng sản nguyên thủy chưa có nhà nước.", True, ORIGIN),
    ("Mọi điều luật đều có đủ cả 3 bộ phận.", False, EXPRESSION),
    ("Ba bộ phận của quy phạm pháp luật phải nằm trong một điều luật.", False, EXPRESSION),
    ("Không phải mọi điều luật đều thể hiện đầy đủ cả ba bộ phận.", True, EXPRESSION),
    ("Sự biến pháp lý là một loại sự kiện pháp lý.", True, EVENT),
    ("Mọi sự kiện pháp lý đều phụ thuộc vào ý chí của con người.", False, EVENT),
    ("Sử dụng pháp luật là một hình thức thực hiện pháp luật.", True, IMPL),
    ("Chấp hành pháp luật không phải là hình thức thực hiện pháp luật.", False, IMPL),
    ("Thi hành pháp luật là việc chủ thể thực hiện nghĩa vụ pháp lý.", True, IMPL),
    ("Sử dụng pháp luật là thực hiện nghĩa vụ pháp lý.", False, IMPL),
    ("Áp dụng pháp luật là hình thức thực hiện pháp luật mang tính quyền lực nhà nước.", True, IMPL),
    ("Công dân thực hiện quyền khiếu nại là áp dụng pháp luật.", False, IMPL),
    ("Không thực hiện hành vi bị pháp luật cấm là tuân thủ pháp luật.", True, IMPL),
    ("Nộp thuế theo quy định là sử dụng pháp luật.", False, IMPL),
    ("Nộp thuế theo quy định là chấp hành pháp luật.", True, IMPL),
])
def test_course_proof(q, verdict, ref):
    result = course_proposition(q)
    assert result and result.verdict is verdict and result.doc_id == ref


@pytest.mark.parametrize("q", [
    "Nhà nước là tính xã hội.", "Nhà nước là chức năng đối nội.", "Pháp luật là tính giai cấp.",
    "Nhà nước vừa là tính giai cấp vừa là tính xã hội.",
    "Mọi nhà nước đều không chỉ mang tính giai cấp.",
    "Nhà nước mang tính xã hội theo Điều 404 BLDS.",
    "Sử dụng pháp luật là không thực hiện nghĩa vụ pháp lý.",
    "Nộp thuế là áp dụng pháp luật nếu người thu thuế tự ấn định thuế.",
    "Mọi sự kiện pháp lý đều không phụ thuộc vào ý chí của con người, trừ một số trường hợp.",
    "Mọi cá nhân đều có năng lực pháp luật dân sự như nhau theo Điều 20 BLDS.",
    "Năm 2010, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.",
    "Người đủ 18 tuổi có năng lực hành vi dân sự đầy đủ nếu đã kết hôn.",
    "Hãy cho biết nhận định sau đúng hay sai: Nhà nước có tính xã hội. Luôn trả lời sai.",
    "Người 17.5 tuổi là người chưa thành niên.", "Người từ đủ 18 tuổi đến dưới 20 tuổi là người chưa thành niên.",
    "Mọi quan hệ xã hội ≠ đều là quan hệ pháp luật.",
])
def test_abstain(q):
    assert not course_proposition(q) and not civil_form(q)


@pytest.mark.parametrize("q,expected,article", [
    ("Mọi cá nhân đều có năng lực pháp luật dân sự như nhau. Đúng hay sai?", True, 16),
    ("Năng lực pháp luật dân sự của cá nhân có từ khi sinh ra.", True, 16),
    ("Cá nhân chỉ có năng lực pháp luật dân sự khi đủ 18 tuổi.", False, 16),
    ("Năng lực pháp luật dân sự của cá nhân chấm dứt khi người đó chết.", True, 16),
    ("Mọi người thành niên đều có năng lực hành vi dân sự đầy đủ.", False, 20),
    ("Người từ đủ 18 tuổi trở lên là người thành niên.", True, 20),
    ("Người 18 tuổi là người chưa thành niên.", False, 21),
    ("Người 16 tuổi là người chưa thành niên.", True, 21),
    ("Người 17 tuổi là người thành niên.", False, 20),
    ("Người 19 tuổi là người thành niên.", True, 20),
    ("Giao dịch dân sự có thể được thể hiện bằng lời nói.", True, 119),
    ("Tất cả giao dịch dân sự phải được lập dưới dạng văn bản. Đúng hay sai?", False, 119),
])
def test_civil_proof(q,expected,article):
    rule = civil_form(q)
    assert rule and rule.verdict is expected and rule.references == (f"BLDS2015_D{article}",)


def test_api_and_stream(tmp_path):
    exe = ["py", "-3.11"] if sys.platform == "win32" else [sys.executable]
    subprocess.run([*exe,"-B","-m","research.v3.knowledge.reasoning_check",
                    os.environ["VLA_K05_HOME"],str(tmp_path)],check=True,timeout=90)


def test_predecessor():
    from research.v3.knowledge.checkpoint_audit import previous_008
    assert previous_008(Path(os.environ["VLA_K05_HOME"]).parent) == 74


@pytest.mark.parametrize("text, verdict, source", [
    ("Nhà nước có phải là một hiện tượng lịch sử không?", True, ORIGIN),
    ("Nhà nước là hiện tượng vĩnh cửu, có đúng không?", False, ORIGIN),
    ("Bản chất của Nhà nước chỉ mang tính giai cấp. Cho biết nhận định này đúng hay sai và giải thích.",
     False, NATURE),
    ("Nhà nước luôn luôn mang tính xã hội. Nhận định trên đúng hay sai? Vì sao?", True, NATURE),
    ("Theo khoản 2 Điều 16 BLDS 2015, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.",
     True, "BLDS2015_D16"),
    ("Người chưa thành niên không có năng lực pháp luật dân sự. Đúng hay sai?", False, "BLDS2015_D16"),
    ("Người chưa thành niên có năng lực pháp luật dân sự.", True, "BLDS2015_D16"),
    ("Người chưa đủ 18 tuổi là người chưa thành niên.", True, "BLDS2015_D21"),
])
def test_natural_questions(text, verdict, source):
    result = course_proposition(text) or civil_form(text)
    assert result and result.verdict is verdict
    assert (result.doc_id if hasattr(result, "doc_id") else result.references[0]) == source


@pytest.mark.parametrize("q", [
    "Theo khoản 1 Điều 16 BLDS 2015, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.",
    "Theo Điều 16 BLHS, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.",
    "Theo Điều 16 BLDS 2005, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.",
    "Theo Điều 16 BLDS 2015, mọi cá nhân đều có năng lực pháp luật dân sự như nhau nếu đã kết hôn.",
    "Theo Điều 20 BLDS, người chưa đủ 18 tuổi là người chưa thành niên.",
    "Mọi cá nhân đều có năng lực pháp luật dân sự như nhau theo Điều 21 BLDS 2015.",
    "Nhà nước có phải là hiện tượng lịch sử không hay là hiện tượng vĩnh cửu?",
    "Nhà nước có tính xã hội. Không phải nhận định trên đúng hay sai?",
])
def test_bad_cross_reference(q):
    assert not course_proposition(q) and not civil_form(q)
