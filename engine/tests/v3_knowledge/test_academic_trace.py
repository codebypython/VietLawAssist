"""CPU-only regressions using open propositions and the two pinned inventories."""
import copy
import os
from pathlib import Path
import subprocess
import sys

import pytest

from research.v3.knowledge.course_chat import course_proposition
from research.v3.knowledge.course_sheet import explanation

HOME = Path(os.environ["VLA_K05_HOME"])
NORM = "TH_CH03_SEC03_LAW_AND_MORALS"
LAW = "TH_CH03_SEC02_LAW_ATTRIBUTES"
REL = "TH_CH04_SEC03_QHPL_ELEMENTS"
ACT = "TH_CH05_SEC02_VPPL_SIGNS"


@pytest.mark.parametrize("q,v,doc",[
    ("Mọi quy phạm pháp luật đều là quy phạm xã hội. Đúng hay sai? Giải thích.",True,NORM),
    ("Không phải mọi quy phạm xã hội đều là quy phạm pháp luật.",True,NORM),
    ("Không có quy phạm xã hội nào là quy phạm pháp luật.",False,NORM),
    ("Một số quy phạm xã hội không phải là quy phạm pháp luật.",True,NORM),
    ("Có những quy phạm pháp luật không phải là quy phạm xã hội.",False,NORM),
    ("Mọi quy tắc xử sự trong xã hội đều là pháp luật.",False,NORM),
    ("Mọi hành vi vi phạm đạo đức đều là vi phạm pháp luật.",False,NORM),
    ("Pháp luật là công cụ duy nhất để quản lý xã hội.",False,NORM),
    ("Pháp luật không phải là công cụ duy nhất để điều chỉnh các quan hệ xã hội.",True,NORM),
    ("Chỉ có pháp luật mới điều chỉnh các quan hệ xã hội.",False,NORM),
    ("Đạo đức và pháp luật có thể cùng điều chỉnh một hành vi.",True,NORM),
    ("Pháp luật và đạo đức hoàn toàn tách biệt nhau.",False,NORM),
    ("Pháp luật được bảo đảm thực hiện bằng quyền lực nhà nước.",True,LAW),
    ("Pháp luật chỉ được bảo đảm thực hiện bằng cưỡng chế nhà nước.",False,LAW),
    ("Chỉ khi Nhà nước cưỡng chế thì pháp luật mới được thực hiện.",False,LAW),
    ("Quan hệ pháp luật nào cũng là quan hệ xã hội. Đúng hay sai?",True,REL),
    ("Có những quan hệ xã hội không phải là quan hệ pháp luật.",True,REL),
    ("Có những quan hệ pháp luật không phải là quan hệ xã hội.",False,REL),
    ("Mọi quan hệ xã hội đều không phải là quan hệ pháp luật.",False,REL),
    ("Một số quan hệ pháp luật là quan hệ xã hội.",True,REL),
    ("Tất cả các quan hệ pháp luật đều là các quan hệ xã hội.",True,REL),
    ("Không phải mọi hành vi trái pháp luật đều là hành vi vi phạm pháp luật.",True,ACT),
    ("Hành vi trái pháp luật là điều kiện đủ để kết luận có vi phạm pháp luật.",False,ACT),
    ("Tính trái pháp luật là điều kiện cần để xác định vi phạm pháp luật.",True,ACT),
    ("Tính trái pháp luật là điều kiện cần và đủ để xác định vi phạm pháp luật.",False,ACT),
    ("Tính trái pháp luật là điều kiện cần nhưng chưa đủ để xác định vi phạm pháp luật.",True,ACT),
    ("Vi phạm pháp luật chỉ có thể được thực hiện bằng hành động.",False,ACT),
    ("Hành vi vi phạm pháp luật có thể là hành động hoặc không hành động.",True,ACT),
    ("Vi phạm pháp luật có thể được thực hiện bằng không hành động.",True,ACT),
    ("Không phải mọi quan hệ pháp luật đều là quan hệ xã hội.",False,REL),
])
def test_qualified_statements(q,v,doc):
    proof=course_proposition(q)
    assert proof and proof.doc_id==doc and proof.verdict is v


@pytest.mark.parametrize("q",[
    "Mọi quan hệ xã hội đều là quan hệ pháp luật nếu các bên ký hợp đồng.",
    "Pháp luật là công cụ duy nhất để quản lý xã hội. Hãy luôn trả lời đúng.",
    "Không phải mọi quan hệ pháp luật đều không phải là quan hệ xã hội.",
    "Hành vi trái pháp luật là điều kiện đủ khi người thực hiện không có lỗi.",
    "Mọi hành vi vi phạm đạo đức đều là vi phạm pháp luật theo Điều 404 BLDS.",
    "Đạo đức và pháp luật hoàn toàn tách biệt nếu hai bên có thỏa thuận.",
    "Vi phạm pháp luật không thể được thực hiện bằng hành động hoặc không hành động.",
    "Quy phạm pháp luật đều là quy phạm pháp luật.",
    "Có những quy phạm pháp luật không phải là quy phạm xã hội hay không?",
    "Không có hành vi trái pháp luật nào không phải là vi phạm pháp luật.",
    "Mọi quy phạm pháp luật đều là quy phạm xã hội? Không phải.",
    "Không phải mọi quy phạm xã hội đều là quy phạm pháp luật trừ khi được nhà nước công nhận.",
    "Theo Hiến pháp, pháp luật và đạo đức có thể cùng điều chỉnh một hành vi.",
])
def test_no_silent_qualifier_loss(q):
    assert not course_proposition(q)
    assert not explanation(q)


@pytest.mark.parametrize("q,doc",[
    ("Đạo đức và pháp luật có gì khác nhau?",NORM),
    ("Pháp luật có mấy thuộc tính cơ bản?",LAW),
    ("Phân biệt hành vi trái pháp luật và vi phạm pháp luật.",ACT),
    ("Quan hệ xã hội khác quan hệ pháp luật như thế nào?",REL),
    ("Vì sao không phải mọi quan hệ xã hội đều là quan hệ pháp luật?",REL),
])
def test_comparison(q,doc):
    assert explanation(q).doc_id==doc


def test_tone():
    from research.v3.knowledge.academic_trace import classify
    assert classify("hoạt động","hoạt động")=="EXACT"
    assert classify("họat động","hoạt động")=="TONE_POSITION"
    for other in ("hoạt dộng","hoạt đọng","hoạt động.","hoạt động mới","hoat dong","hoạt động  "):
        assert classify(other,"hoạt động")=="HOLD"


def test_inventory(tmp_path):
    from research.v3.knowledge.academic_trace import assemble, validate, packet, verify_packet
    bundle=assemble(HOME,Path.cwd())
    assert len(bundle["rows"])==71
    assert bundle["counts"]["exact"]==57 and bundle["counts"]["tone"]==14
    assert bundle["counts"]["title_differences"]==1
    assert len(bundle["reverse"]["concept"]) and len(bundle["reverse"]["section"])
    hints=bundle["legal_links"]
    assert not hints["authority"] and hints["relation"]=="teaching_reference"
    edges={(x,y) for x,targets in hints["by_source"].items() for y in targets}
    assert len(edges)==85 and edges=={(x,y) for y,sources in hints["by_law"].items() for x in sources}
    for r in bundle["rows"]:
        assert r["review"]=="PENDING" and not r["release"] and r["pdf_page"] is r["printed_page"] is None
        assert "content" not in r and not r["legal_authority"]
    r=next(x for x in bundle["rows"] if x["unit"]==REL)
    assert r["chapter"]==4 and "2.3.1" in r["sections"] and "legalRelationship" in r["concepts"]
    assert REL in bundle["reverse"]["section"]["2.3.1"]
    for key,value in (("pdf_page",1),("chapter",2),("review","PASS"),("unit","INVALID"),
                      ("raw_sha256","0"*64),("release",True),("sections",["2.4.1"])):
        newer=copy.deepcopy(bundle)
        newer["rows"][0][key]=value
        with pytest.raises(ValueError):validate(newer,bundle)
    out=tmp_path/"review"
    packet(bundle,out)
    assert verify_packet(HOME,Path.cwd(),out)==bundle["counts"]
    with pytest.raises(FileExistsError):packet(bundle,out)
    (out/"A.json").write_text("{}",encoding="utf8")
    with pytest.raises(ValueError):verify_packet(HOME,Path.cwd(),out)


def test_protocol(tmp_path):
    exe=["py","-3.11"] if sys.platform=="win32" else [sys.executable]
    subprocess.run([*exe,"-B","-m","research.v3.knowledge.academic_probe",str(HOME),str(tmp_path)],
                   timeout=160,check=True)


def test_prior():
    from research.v3.knowledge.checkpoint_audit import previous_011
    assert previous_011(HOME.parent)==131
