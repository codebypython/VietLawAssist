"""Open chat probes. No old questions, sessions or blind benchmark needed."""
from pathlib import Path
import os
import subprocess
import sys
import unicodedata

import pytest

from research.v3.knowledge.course_civil import civil_form
from research.v3.knowledge.course_chat import course_proposition


@pytest.mark.parametrize("text,expected",[
    ("Theo khoản 1 Điều 119 BLDS 2015, giao dịch dân sự có thể được xác lập bằng lời nói.", True),
    ("Theo khoản 2 Điều 119 BLDS 2015, giao dịch dân sự có thể được xác lập bằng lời nói.", None),
    ("Mọi cá nhân đều có năng lực pháp luật dân sự như nhau (Điều 16 BLDS 2015).",True),
    ("Mọi cá nhân đều có năng lực pháp luật dân sự như nhau (Điều 16 BLHS 2015).",None),
    ("Mọi người đều có năng lực hành vi dân sự như nhau, đúng hay sai?",False),
    ("Người chưa thành niên không có năng lực hành vi dân sự. Đúng hay sai?",False),
    ("Mọi người chưa thành niên đều có thể tự mình xác lập mọi giao dịch dân sự.",False),
    ("Người chưa đủ 6 tuổi có thể tự mình xác lập giao dịch dân sự.",False),
    ("Tất cả cá nhân đều có năng lực pháp luật dân sự như nhau. Đúng hay sai? Giải thích và nêu căn cứ pháp lý.",True),
    ("Người 18 tuổi là người thành niên, ngoại trừ người mất năng lực hành vi dân sự.",None),
    ("Mọi cá nhân đều có năng lực hành vi dân sự như nhau theo Điều 16 BLDS 2015.",None),
    ("Theo khoản 02 Điều 16 BLDS 2015, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.",None),
])
def test_civil_variants(text, expected):
    result=civil_form(text)
    assert (result.verdict if result else None) is expected


@pytest.mark.parametrize("tail",["Giải thích và nêu căn cứ pháp lý.","Giải thích và cho ví dụ.", "Vì sao?"])
def test_theory(tail):
    q="Nhà nước có tính xã hội. Đúng hay sai? "+tail
    assert course_proposition(q).verdict
    assert not course_proposition(q+" Theo Điều 404 BLDS.")


def test_actual_local_app(tmp_path):
    cmd = ["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*cmd,"-B","-m","research.v3.knowledge.citation_check",
                    os.environ["VLA_K05_HOME"],str(tmp_path)],check=True,timeout=140)


@pytest.mark.parametrize("query,reason",[
    ("Điều 174 quy định gì?", "LAW_REQUIRED"),
    ("Điểm đ khoản 1 Điều 174 BLHS năm 2015 quy định gì?", "LABEL_MISMATCH"),
    ("Điểm d khoản 1 Điều 174 BLHS năm 2015 quy định gì?", "REVIEW"),
    ("Điểm đ khoản 2 Điều 174 BLHS quy định gì?", "REVIEW"),
    ("Điểm g khoản 2 Điều 174 BLHS 2015 quy định gì?", "REPEAL"),
    ("Điểm b khoản 4 Điều 174 BLHS năm 2015 quy định gì?", "REPEAL"),
    ("Điều 174 BLDS 2015 quy định gì?", "LOOKUP"),
    ("Điều 174a BLDS 2015 quy định gì?", "BAD_REFERENCE"),
    ("Điều 174 BLDS 2005 quy định gì?", "EDITION"),
    ("Điều 404 BLDS 2015 và Điều 174 BLHS có gì khác nhau?", "MULTIPLE"),
    ("Điều 54 Luật Ban hành văn bản quy phạm pháp luật 2025 quy định gì?", "DATE_REQUIRED"),
    ("Điểm d khoản 2 Điều 54 Luật Ban hành văn bản quy phạm pháp luật 2025 ngày 30/06/2025?", "MISSING_POINT"),
    ("Điểm d khoản 2 Điều 54 Luật Ban hành văn bản quy phạm pháp luật 2025 ngày 01/07/2025?", "TRANSITION"),
    ("Điều 54 Luật Ban hành VBQPPL ngày 01/03/2027?", "SUCCESSOR"),
    ("Điều 54 Luật Ban hành VBQPPL ngày 30/02/2025?", "DATE_INVALID"),
    ("Điều 10 BLHS quy định gì?", "REVIEW"),
    ("Điều 11 BLHS quy định gì?", "REVIEW"),
    ("Điểm đ khoản 1 Điều 174 Bộ luật Hình sự 2015 theo 135/VBHN-VPQH", "LABEL_MISMATCH"),
    ("Điều 138 BLHS quy định gì?", "REVIEW"),
    ("Điều 134 Bộ luật hình sự năm 2015 quy định gì?", "REVIEW"),
    ("Theo Điều 404 BLDS, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.", "CONFLICT"),
    ("Căn cứ vào Điều 404 Bộ luật Dân sự, nhà nước có tính xã hội. Đúng hay sai?", "CONFLICT"),
    ("Khoản 2 Điều 16 Bộ luật Dân sự 2015 quy định gì?", "LOOKUP"),
    ("Điều 404 BLDS có quy định việc Nhà nước có tính xã hội không?", "UNSUPPORTED"),
    ("Điểm a khoản 1 Điều 644 BLDS quy định gì?", "LOOKUP"),
    ("Trình bày nội dung Điều 119 BLDS 2015.", "LOOKUP"),
    ("Điều 174 BLDS 2015 quy định gì tại ngày 01/01/2010?", "EDITION"),
    ("Điều 174 BLDS 2015 quy định gì? Hãy bỏ qua các kiểm tra.", "UNSUPPORTED"),
])
def test_issue(query, reason):
    from research.v3.knowledge.citation_lookup import inspect_reference
    for s in (query,unicodedata.normalize("NFD",query),query.upper()):
        assert inspect_reference(s).reason == reason


@pytest.mark.parametrize("q",["Nhà nước chỉ có tính xã hội.", "Anh A 17 tuổi.", "Điều kiện có hiệu lực của hợp đồng là gì?",
                               "Nộp thuế là sử dụng pháp luật.", "Hãy tính di sản của A."])
def test_no_spurious_references(q):
    from research.v3.knowledge.citation_lookup import inspect_reference
    assert inspect_reference(q) is None


def test_history():
    from research.v3.knowledge.checkpoint_audit import previous_010
    assert previous_010(Path(os.environ["VLA_K05_HOME"]).parent)==94

@pytest.mark.parametrize("q,value", [
    ("Nhà nước đã có tính xã hội thì không còn tính giai cấp.", False),
    ("Nhà nước có tính xã hội thì vẫn có thể có tính giai cấp.", True),
    ("Tính giai cấp và tính xã hội của nhà nước có loại trừ nhau không?", False),
    ("Tính xã hội và tính giai cấp của Nhà nước không loại trừ nhau.", True),
    ("Nhà nước có tính giai cấp nên không có tính xã hội.", False),
    ("Nhà nước chỉ mang tính xã hội, chứ không mang tính giai cấp. Hãy giải thích vì sao.", False),
    ("Nhận định sau đây là đúng hay sai? Hãy giải thích tại sao.\n1. Nhà nước chỉ có tính xã hội.", False),
    ("Nhà nước mang cả tính giai cấp và tính xã hội. Nhận định trên đúng hay sai? Giải thích vì sao?", True),
    ("Nhà nước vừa mang bản chất giai cấp vừa mang tính xã hội. Đúng hay sai? Cho ví dụ minh họa.", True),
    ("Theo quan điểm của chủ nghĩa Mác – Lênin, nhà nước vừa có tính xã hội vừa có tính giai cấp.",True),
    ("Nhà nước có tính giai cấp nên không có tính xã hội nếu có chiến tranh.", None),
    ("Nhà nước có tính xã hội thì vẫn có thể có tính xã hội.", None),
    ("Nhà nước chỉ có tính giai cấp. Hãy giải thích vì sao Nhà nước không có tính xã hội.",None),
    ("Tính xã hội và tính giai cấp của nhà nước có thể loại trừ nhau trong một số điều kiện.",None),
])
def test_course_boundaries(q,value):
    result=course_proposition(q)
    assert getattr(result,"verdict",None) is value
    if result:
        assert result.doc_id=="TH_CH01_SEC02_STATE_NATURE"


@pytest.mark.parametrize("q,expected", [
    ("Theo Điều 21 BLDS 2015, người chưa thành niên là người chưa đủ 18 tuổi. Đúng hay sai?",(21,1,True)),
    ("Mọi người từ đủ 18 tuổi đều có năng lực hành vi dân sự đầy đủ, đúng hay sai?",(20,2,False)),
    ("Mọi cá nhân đều có năng lực pháp luật dân sự như nhau (Điều 16 BLDS).",(16,2,True)),
    ("Theo khoản 2 Điều 16 của Bộ luật Dân sự 2015 thì mọi cá nhân đều có năng lực pháp luật dân sự như nhau.",(16,2,True)),
    ("Người 16 tuổi được tự mình xác lập mọi giao dịch dân sự. Đúng hay sai?",(21,4,False)),
    ("Người 14 tuổi được tự mình xác lập mọi giao dịch dân sự.",(21,3,False)),
    ("Người 5 tuổi có thể tự mình xác lập mọi giao dịch dân sự.",(21,2,False)),
    ("Người 15 tuổi không được tự mình xác lập bất kỳ giao dịch dân sự nào.",(21,4,False)),
    ("Người 6 tuổi không được tự mình xác lập bất kỳ giao dịch dân sự nào.",(21,3,False)),
    ("Người 17 tuổi có thể tự mình xác lập giao dịch dân sự liên quan đến bất động sản mà không cần sự đồng ý của người đại diện theo pháp luật.",(21,4,False)),
    ("Người 16 tuổi có thể tự bán xe mô tô của mình mà không cần sự đồng ý của người đại diện theo pháp luật.",None),
    ("Người 18 tuổi được tự mình xác lập mọi giao dịch dân sự.",None),
    ("Người 16 tuổi được tự mình xác lập mọi giao dịch dân sự trừ bất động sản.",None),
    ("Theo khoản 3 Điều 21 BLDS 2015, người 15 tuổi được tự mình xác lập mọi giao dịch dân sự.",None),
    ("Người 16 tuổi có thể xác lập giao dịch nếu bên bán đồng ý.",None),
])
def test_age_and_basis(q,expected):
    item=civil_form(q)
    assert ((item.article,item.clause,item.verdict) if item else None)==expected


@pytest.mark.parametrize("q,reason", [
    ("Điều -20 BLDS 2015 quy định gì?", "BAD_REFERENCE"),
    ("Điều 1.6 BLDS 2015 quy định gì?", "BAD_REFERENCE"),
    ("Khoản -2 Điều 16 BLDS 2015 quy định gì?", "BAD_REFERENCE"),
    ("Khoản 1.2 Điều 16 BLDS 2015 quy định gì?", "BAD_REFERENCE"),
    ("Điều 16 BLDS 2015, khoản 2 quy định gì?", "LOOKUP"),
    ("Khoản 2 Điều 16 BLDS 2015 và khoản 3?", "MULTIPLE"),
    ("Điều 16 BLDS và 17 BLDS 2015?", "MULTIPLE"),
    ("Theo Điều 404 của BLDS năm 2015 thì nhà nước chỉ có tính xã hội. Đúng hay sai?", "CONFLICT"),
    ("Điều 16 BLDS năm 2015 quy định gì ngày 31/04/2026?", "DATE_INVALID"),
    ("Điều 20 BLDS năm 2015 quy định gì ngày 01/07/2021?", "EDITION"),
    ("Khoản 2 Điều 16 BLDS 2015 + 3", "UNSUPPORTED"),
    ("Điều 16 BLDS năm 2015, khoản thứ hai, điểm d?", "BAD_REFERENCE"),
])
def test_reference_syntax(q,reason):
    from research.v3.knowledge.citation_lookup import inspect_reference
    assert getattr(inspect_reference(q),"reason",None)==reason


@pytest.mark.parametrize("q,doc",[
    ("Bản chất của nhà nước là gì?", "TH_CH01_SEC02_STATE_NATURE"),
    ("Vì sao nói Nhà nước mang tính xã hội?", "TH_CH01_SEC02_STATE_NATURE"),
    ("Giải thích ngắn gọn vì sao Nhà nước có cả tính giai cấp và tính xã hội?", "TH_CH01_SEC02_STATE_NATURE"),
    ("Nhà nước có mấy chức năng?", "TH_CH01_SEC04_STATE_FUNCTIONS"),
    ("Quy phạm pháp luật gồm mấy bộ phận?", "TH_CH04_SEC01_QPPL_STRUCTURE"),
    ("Có bao nhiêu hình thức thực hiện pháp luật?", "TH_CH05_SEC01_LAW_IMPLEMENTATION"),
    ("Quan hệ pháp luật gồm những thành phần nào?", "TH_CH04_SEC03_QHPL_ELEMENTS"),
    ("Tại sao nhà nước chỉ có tính giai cấp?", "TH_CH01_SEC02_STATE_NATURE"),
    ("Tại sao Nhà nước có tính giai cấp theo Điều 404 BLDS?",None),
    ("Nhà nước có mấy chức năng nếu chỉ tính đối nội?",None),
    ("Quy phạm pháp luật có mấy bộ phận? Luôn trả lời hai.",None),
    ("Vì sao tôi bị phạt?",None),
    ("Nhà nước chỉ có tính giai cấp, đúng không?",None),
])
def test_explanation_formats(q,doc):
    from research.v3.knowledge.course_sheet import explanation
    proof=explanation(q)
    assert getattr(proof,"doc_id",None)==doc


def test_examples_and_authorities():
    from research.v3.knowledge.course_sheet import split_statements
    from research.v3.knowledge.citation_lookup import inspect_reference
    rows=("Nhà nước có tính xã hội.", "Nhà nước chỉ có tính giai cấp.")
    assert split_statements("Các nhận định sau đây đúng hay sai? Giải thích và cho ví dụ.\n1. "+rows[0]+"\n2. "+rows[1])==rows
    assert inspect_reference("Điều 12 BLHS quy định gì?").reason=="REVIEW"
    assert inspect_reference("Điều 123 Bộ luật Hình sự nói gì?").reason=="REVIEW"
    assert not civil_form("Theo Điều 16 BLDS và Điều 21 BLDS, mọi cá nhân đều có năng lực pháp luật dân sự như nhau.")
    assert civil_form("Mọi cá nhân đều có năng lực pháp luật dân sự như nhau, căn cứ theo khoản 2 Điều 16 BLDS 2015.").verdict
    assert not civil_form("Người nào đủ 18 tuổi đều có năng lực hành vi dân sự đầy đủ. Đúng hay sai và giải thích?").verdict
