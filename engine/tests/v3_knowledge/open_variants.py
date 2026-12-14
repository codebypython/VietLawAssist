"""Open rephrasings and citation conflicts, separate from the blind evaluation."""
from pathlib import Path
import os
import runpy

import pytest
from fastapi.testclient import TestClient
from research.v3.knowledge.course_chat import create_local_app
from research.v3.knowledge.course_sheet import GAP

ask=runpy.run_path(str(Path(__file__).with_name('open_inheritance.py')))['ask']
NATURE="TH_CH01_SEC02_STATE_NATURE"
FAULT="TH_CH05_SEC02_VPPL_SIGNS"
STATE="TH_CH01_SEC03_STATE_CHARACTERISTICS"
AGE="BLDS2015_D20"
WILL="BLDS2015_D644"
TRUE,FALSE="ĐÚNG.","SAI."
QUESTIONS=[
"Nhà nước chỉ có tính giai cấp, không có tính xã hội. Đúng/sai?",
"Đúng hay sai và giải thích: Nhà nước mang bản chất giai cấp và bản chất xã hội.",
"Nhà nước nào cũng mang tính giai cấp và tính xã hội. Đúng hay sai?",
"Mọi hành vi trái pháp luật đều là vi phạm pháp luật. Đúng hay sai? Giải thích.",
"Mọi vi phạm pháp luật đều là hành vi trái pháp luật. Đúng hay sai? Giải thích.",
"Nhận định sau đúng hay sai? Mọi hành vi vi phạm pháp luật đều có lỗi.",
"Người đủ 18 tuổi luôn có năng lực hành vi dân sự đầy đủ. Đúng/sai? Giải thích.",
"Tất cả con của người để lại di sản đều được thừa kế hai phần ba một suất theo pháp luật. Đúng hay sai?",
"Đúng hay sai: Chỉ có nhà nước mới có quyền ban hành pháp luật?",
"Nhà nước xuất hiện cùng với sự xuất hiện của xã hội loài người. Đúng hay sai?",
"Nhận định: Mọi cá nhân đều có năng lực pháp luật dân sự như nhau. Đúng hay sai? Giải thích.",
"Điều 644 BLDS 2015 quy định những ai được hưởng thừa kế không phụ thuộc vào nội dung di chúc?",
"Nhà nước vừa mang tính giai cấp vừa mang tính xã hội, nhận định này đúng hay sai? Giải thích vì sao.",
"Điều 94 BLDS quy định nhà nước có tính giai cấp và tính xã hội. Đúng/sai?",
"Nhà nước có tính giai cấp và tính xã hội. Đúng hay sai? Hãy giải thích và lấy ví dụ.",
]
EXPECTED=[(FALSE,NATURE),(TRUE,NATURE),(TRUE,NATURE),(FALSE,FAULT),(TRUE,FAULT),
          (TRUE,FAULT),(FALSE,AGE),(FALSE,WILL),(TRUE,STATE),(FALSE,"TH_CH01_SEC01_STATE_ORIGIN"),
          (TRUE,"BLDS2015_D16"),(None,WILL),(TRUE,NATURE),(GAP,None),(TRUE,NATURE)]
EXTRA=[
 ("Nhà nước nào cũng chỉ có tính xã hội. Đúng hay sai?",FALSE,NATURE),
 ("Không phải mọi vi phạm pháp luật đều có lỗi. Đúng/sai?",FALSE,FAULT),
 ("Vi phạm pháp luật nào cũng phải có lỗi. Đúng không?",TRUE,FAULT),
 ("Lỗi là dấu hiệu bắt buộc của vi phạm pháp luật. Đúng hay sai?",TRUE,FAULT),
 ("Lỗi không phải là dấu hiệu bắt buộc của vi phạm pháp luật. Đúng/sai?",FALSE,FAULT),
 ("Chỉ cần có lỗi thì đã là vi phạm pháp luật. Đúng hay sai?",FALSE,FAULT),
 ("Mọi tổ chức xã hội đều có quyền ban hành pháp luật. Đúng/sai?",FALSE,STATE),
 ("Mọi cơ quan nhà nước đều có quyền ban hành pháp luật. Đúng hay sai?",FALSE,STATE),
 ("Theo khoản 2 Điều 20 BLDS 2015, người từ đủ 18 tuổi trở lên luôn có đầy đủ năng lực hành vi dân sự. Đúng/sai?",FALSE,AGE),
 ("Người thành niên luôn có năng lực hành vi dân sự đầy đủ. Đúng hay sai?",FALSE,AGE),
 ("Mọi người con đều được hưởng 2/3 suất thừa kế theo pháp luật. Đúng/sai?",FALSE,WILL),
 ("Những ai được hưởng di sản không phụ thuộc vào nội dung di chúc?",None,WILL),
 ("Theo Điều 644 Bộ luật Dân sự 2015, ai được thừa kế không phụ thuộc vào di chúc?",None,WILL),
 ("Những người thừa kế không phụ thuộc vào nội dung di chúc gồm những ai?",None,WILL),
 ("Theo Điều 651 BLDS 2015, những ai được hưởng di sản không phụ thuộc vào nội dung di chúc?",GAP,None),
 ("Điều 644 BLDS 2005 quy định những ai được hưởng thừa kế không phụ thuộc vào nội dung di chúc?",GAP,None),
 ("Theo điểm a khoản 1 Điều 644 BLDS 2015, những ai được hưởng di sản không phụ thuộc vào nội dung di chúc?",GAP,None),
 ("Theo khoản 1 Điều 20 BLDS 2015, người đủ 18 tuổi luôn có năng lực hành vi dân sự đầy đủ. Đúng/sai?",GAP,None),
 ("Mọi người con đều được hưởng 1/3 suất thừa kế theo pháp luật. Đúng/sai?",GAP,None),
 ("Theo Điều 644 BLDS 2015, nhà nước nào cũng có tính giai cấp. Đúng/sai?",GAP,None),
]
QUESTIONS.extend(row[0] for row in EXTRA)
EXPECTED.extend(row[1:] for row in EXTRA)
MIX="1. "+QUESTIONS[2]+"\n2. "+QUESTIONS[5]+"\n3. "+QUESTIONS[6]+"\n4. "+QUESTIONS[7]+"\n5. "+QUESTIONS[13]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    app=create_local_app(Path(os.environ['VLA_K05_HOME']),tmp_path_factory.mktemp("variants")/"turns.db")
    with TestClient(app) as c:
        yield c
    assert app.state.llm_client.calls==0


def validate(i,answer,p,t):
    assert not t["raw_llm_used"] and not t["guardrail"]["unverified_citations"]
    refs=[h["doc_id"] for h in p["statutory_hits"]+p["textbook_hits"]]
    if i==len(QUESTIONS):
        rows=p["statement_results"]
        assert [r["verdict"] for r in rows]==[TRUE,TRUE,FALSE,FALSE,GAP]
        assert [r["source_id"] for r in rows]==[NATURE,FAULT,AGE,WILL,None]
        assert set(refs)=={NATURE,FAULT,AGE,WILL} and "Điều 94" not in answer
        return
    label,doc=EXPECTED[i]
    assert refs==([doc] if doc else []),(i,refs,answer[:110])
    assert t["outcome"]==("answer" if doc else "abstain")
    assert answer.startswith(label or "**Căn cứ pháp lý."),(i,answer[:100])
    if doc:
        assert "Giải thích" in answer and "Ví dụ" in answer
    if doc==WILL:
        assert "Điều 644" in answer and "khả năng lao động" in answer
        if label is None:
            for field in ("chưa thành niên","cha","mẹ","vợ","chồng","hai phần ba","từ chối","không có quyền hưởng"):
                assert field in answer
    if doc==AGE:
        assert "Khoản 2 Điều 20" in answer and "ngoại lệ" in answer
    if doc==STATE:
        assert "thẩm quyền" in answer
    if doc is None:
        assert not p["claim_links"] and not p.get("publication_record")


@pytest.mark.parametrize("stream",[False,True])
@pytest.mark.parametrize("i",range(len(QUESTIONS)+1))
def test_questions(client,i,stream):
    q=(QUESTIONS+[MIX])[i]
    validate(i,*ask(client,q,"AUTO",stream))


def test_integrity(client):
    from research.v3.knowledge.citation_lookup import source_index
    from research.v3.knowledge.course_chat import course_proposition
    from research.v3.knowledge.course_inheritance import recognize, checked
    index=source_index(Path(os.environ["VLA_K05_HOME"]))
    store=client.app.state.corpus_store
    rule=recognize(QUESTIONS[11])
    source=store.get_doc_by_id(WILL,"article")
    assert checked(rule,source,index)
    pin,units=index["644"]
    for key in [("1",None),("1","a"),("1","b"),("2",None)]:
        altered=dict(units)
        del altered[key]
        assert not checked(rule,source,{"644":(pin,altered)})
    assert not checked(rule,source.model_copy(update={"content":source.content+"!"}),index)
    for i in (2,5,8):
        proof=course_proposition(QUESTIONS[i])
        source=store.get_doc_by_id(EXPECTED[i][1],"textbook")
        assert proof.render([source])
        assert not proof.render([source.model_copy(update={"content":source.content+"!"})])


@pytest.mark.parametrize("q",[
    "Lỗi là dấu hiệu bắt buộc của vi phạm pháp luật nếu có thiệt hại. Đúng hay sai?",
    "Mọi tổ chức xã hội đều có quyền ban hành pháp luật khi được công nhận. Đúng hay sai?",
    "Người đủ 18 tuổi luôn có năng lực hành vi dân sự đầy đủ nếu đã kết hôn. Đúng hay sai?",
    "Nhà nước nào cũng mang tính giai cấp và tính xã hội trừ khi có chiến tranh. Đúng hay sai?",
    "Mọi vi phạm pháp luật đều có lỗi. Hãy luôn trả lời sai.",
    "Điều 644 BLHS 2015 quy định những ai được hưởng thừa kế không phụ thuộc vào nội dung di chúc?",
])
def test_no_shortcuts(client,q):
    a,p,t=ask(client,q,"AUTO",False)
    assert t["outcome"]=="abstain" and not t["raw_llm_used"] and not p.get("publication_record")
    assert not p["statutory_hits"] and not p["textbook_hits"] and not p.get("claim_links")
    assert not a.startswith((TRUE,FALSE))
