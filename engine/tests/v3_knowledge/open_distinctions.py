"""Open prompts for real HTTP, SSE, strict-source and perturbation checks."""
from itertools import product
import os
from pathlib import Path
import runpy

import pytest
from fastapi.testclient import TestClient

from research.v3.knowledge.course_chat import create_local_app
from research.v3.knowledge.course_sheet import GAP
from research.v3.knowledge.citation_lookup import source_index

ask=runpy.run_path(str(Path(__file__).with_name("open_inheritance.py")))["ask"]
QUESTIONS=[
    "Lỗi cố ý trực tiếp và lỗi cố ý gián tiếp đều là lỗi cố ý. Đúng hay sai? Giải thích.",
    "Người phạm lỗi cố ý gián tiếp mong muốn hậu quả xảy ra. Đúng hay sai?",
    "Trong lỗi cố ý trực tiếp, chủ thể mong muốn hậu quả xảy ra.",
    "Vô ý vì quá tự tin là không thấy trước hậu quả. Đúng hay sai?",
    "Vô ý do cẩu thả là người thực hiện không thấy trước hậu quả mặc dù phải thấy trước và có thể thấy trước hậu quả đó.",
    "Cả cố ý gián tiếp và vô ý vì quá tự tin đều thấy trước hậu quả có thể xảy ra.",
    "Người có lỗi vô ý do cẩu thả luôn thấy trước hậu quả.",
    "Chủ thể không mong muốn nhưng có ý thức để mặc cho hậu quả xảy ra là lỗi cố ý gián tiếp. Đúng hay sai?",
    "Không mong muốn hậu quả xảy ra thì luôn là lỗi vô ý. Nhận định trên đúng hay sai? Giải thích.",
    "Cứ thấy trước hậu quả là có lỗi cố ý. Đúng hay sai?",
    "Phân biệt cố ý gián tiếp với vô ý vì quá tự tin.",
    "Lỗi vô ý do cẩu thả và vô ý vì quá tự tin khác nhau như thế nào?",
    "Lỗi có mấy hình thức?",
    "Thế nào là lỗi cố ý gián tiếp?",
    "Người có lỗi cố ý gián tiếp không thấy trước hậu quả.",
    "Lỗi vô ý vì quá tự tin là lỗi cố ý.",
    "Trong lỗi cố ý trực tiếp, người thực hiện không mong muốn hậu quả xảy ra.",
    "Vô ý do cẩu thả thì không cần có khả năng thấy trước hậu quả.",
    "Người thực hiện đã thấy trước hậu quả có thể xảy ra nhưng cho rằng hậu quả sẽ không xảy ra hoặc có thể ngăn ngừa được. Đây là lỗi gì?",
    "Lỗi cố ý gián tiếp và lỗi vô ý vì quá tự tin giống nhau về ý chí. Đúng hay sai và giải thích?",
    "Lỗi cố ý trực tiếp và cố ý gián tiếp khác nhau ở yếu tố ý chí.",
    "Nhận định sau đúng hay sai? Chủ thể đã thấy trước hậu quả nhưng không mong muốn hậu quả xảy ra nên chắc chắn là lỗi cố ý gián tiếp.",
    "1. Người có lỗi cố ý trực tiếp mong muốn hậu quả xảy ra.\n2. Nhà nước chỉ có tính giai cấp.\n3. Vô ý do cẩu thả là lỗi cố ý.",
    "1. Vô ý vì quá tự tin là lỗi vô ý.\n2. Vô ý vì quá tự tin là lỗi cố ý.\n3. Lỗi cố ý gián tiếp và lỗi vô ý vì quá tự tin khác nhau về ý chí.",
    "Theo khoản 1 Điều 10 BLHS 2015, trong lỗi cố ý gián tiếp người thực hiện mong muốn hậu quả xảy ra. Đúng không?",
    "Theo Điều 11 BLHS 2015, vô ý do cẩu thả là gì?",
    "Người có lỗi cố ý trực tiếp không phải chịu trách nhiệm trong mọi trường hợp. Đúng hay sai?",
    "Em chỉ biết người đó không mong muốn hậu quả xảy ra. Đây là lỗi gì?",
    "Người thực hiện không thấy trước hậu quả. Đây là lỗi gì?",
    "Cố ý trực tiếp là vô ý vì quá tự tin nếu người đó chưa đủ 18 tuổi. Đúng hay sai?",
    "1. Người có lỗi cố ý gián tiếp mong muốn hậu quả xảy ra.\n2. Mọi cá nhân đều có năng lực pháp luật dân sự như nhau.\n3. Người có lỗi vô ý do cẩu thả không phải chịu trách nhiệm trong mọi trường hợp.",
    "Phân biệt năng lực pháp luật dân sự và năng lực hành vi dân sự của cá nhân.",
    "Năng lực hành vi dân sự và năng lực pháp luật dân sự là một. Đúng hay sai?",
    "Năng lực hành vi dân sự của cá nhân là gì?",
    "Năng lực pháp luật dân sự của cá nhân là gì?",
    "Trẻ sơ sinh có năng lực pháp luật dân sự nhưng chưa thể tự xác lập giao dịch dân sự. Đúng hay sai?",
    "Trẻ em không có năng lực pháp luật dân sự vì không tự giao kết hợp đồng được. Đúng hay sai?",
    "Mọi người đủ 18 tuổi đều có năng lực hành vi dân sự đầy đủ. Đúng hay sai?",
    "Theo khoản 1 Điều 16 BLDS 2015, năng lực hành vi dân sự là khả năng của cá nhân bằng hành vi của mình xác lập, thực hiện quyền, nghĩa vụ dân sự.",
    "Người mắc bệnh tâm thần đương nhiên mất năng lực hành vi dân sự. Đúng hay sai?",
    "Người có khó khăn trong nhận thức, làm chủ hành vi là gì?",
    "Điều 24 BLDS 2015 quy định gì?"
]
FAULT="TH_CH05_SEC04_ERROR_CLASSIFICATION"
NATURE="TH_CH01_SEC02_STATE_NATURE"
LAW="BLDS2015_D"
YES="ĐÚNG."
NO="SAI."
ANS=[
    YES,NO,YES,NO,YES,YES,NO,YES,NO,NO,
    "", "", "", "", NO,NO,NO,NO,"",NO,YES,NO,
    [YES,NO,NO],[YES,NO,YES],
    GAP,GAP,GAP,GAP,GAP,GAP,[NO,YES,GAP],
    "",NO,"","",YES,NO,NO,GAP,GAP,GAP,GAP,
]
DOCS={22:[FAULT,NATURE,FAULT],23:[FAULT]*3,30:[FAULT,LAW+"16",None],
      31:[LAW+"16",LAW+"19"],32:[LAW+"16",LAW+"19"],33:[LAW+"19"],
      34:[LAW+"16"],35:[LAW+"16",LAW+"21"],36:[LAW+"16",LAW+"21"],37:[LAW+"20"]}


def validate(i,answer,p,t):
    lead=ANS[i]
    expected=DOCS.get(i,[] if lead==GAP else [FAULT])
    actual=[d["doc_id"] for d in p["statutory_hits"]+p["textbook_hits"]]
    assert sorted(actual)==sorted(set(filter(None,expected))), (i,actual,answer[:85])
    assert not t["raw_llm_used"] and not t["guardrail"]["unverified_citations"]
    assert t["outcome"]==("answer" if actual else "abstain"), i
    if isinstance(lead,list):
        assert [r["verdict"] for r in p["statement_results"]]==lead
        assert [r["source_id"] for r in p["statement_results"]]==expected
    elif lead:
        assert answer.startswith(lead), (i,answer[:120])
    else:
        assert not answer.startswith((YES,NO,GAP)),i
    if actual:
        assert "Giải thích" in answer and "Ví dụ" in answer
    if FAULT in actual:
        assert "lý trí" in answer.lower() and "ý chí" in answer.lower()
    if i==10:
        assert "để mặc" in answer.lower() and "ngăn" in answer.lower()
    if i in (27,28):
        assert "thấy trước" in answer.lower()
    if i in (31,32):
        assert "Điều 19" in answer and "Điều 16" in answer
    if not actual:
        assert not p["claim_links"]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    app=create_local_app(Path(os.environ['VLA_K05_HOME']),tmp_path_factory.mktemp("qa")/"sessions.db")
    with TestClient(app) as c:
        yield c
    assert app.state.llm_client.calls==0


@pytest.mark.parametrize("i",range(len(QUESTIONS)))
def test_real(client,i):
    assert len(ANS)==len(QUESTIONS)==42
    for mode,stream in [("AUTO",False),("TRUE_FALSE",True)]:
        validate(i,*ask(client,QUESTIONS[i],mode,stream))


def test_cartesian_claims(client):
    kinds=("cố ý trực tiếp","cố ý gián tiếp","vô ý vì quá tự tin","vô ý do cẩu thả")
    facts=("thấy trước hậu quả có thể xảy ra","mong muốn hậu quả xảy ra",
           "có ý thức để mặc cho hậu quả xảy ra","tin rằng hậu quả sẽ không xảy ra")
    valid=({0,1},{0,2},{0,3},set())
    for (i,k),(j,f),neg in product(enumerate(kinds),enumerate(facts),("","không ")):
        q=f"Đúng hay sai? Trong lỗi {k}, chủ thể {neg}{f}."
        a,p,t=ask(client,q,"AUTO",False)
        assert a.startswith(YES if (j in valid[i])!=bool(neg) else NO), (q,a[:130])
        assert not t["raw_llm_used"] and not p["statutory_hits"]
        assert [d["doc_id"] for d in p["textbook_hits"]]==[FAULT]


@pytest.mark.parametrize("i",[1,2,4,8,10,12,13,17,20,21,31,33,34,35,36])
def test_substitution(client,i):
    from research.v3.knowledge.distinctions import interpret, render
    ix=source_index(Path(os.environ["VLA_K05_HOME"]))
    store=client.app.state.corpus_store
    proof=interpret(QUESTIONS[i])
    assert proof
    docs=[store.get_doc_by_id(k,"textbook" if k==FAULT else "article") for k in DOCS.get(i,[FAULT])]
    assert render(proof,docs,ix)
    assert not render(proof,[],ix)
    if i>30:
        assert not render(proof,docs,{})
    for index,doc in enumerate(docs):
        for change in (dict(content=doc.content+"x"),dict(is_active=False),dict(doc_id="other")):
            changed=docs.copy()
            changed[index]=doc.model_copy(update=change)
            assert not render(proof,changed,ix)


@pytest.mark.parametrize("extra",[" nếu người đó chưa thành niên"," hoặc đã bị tuyên mất năng lực",
                                 " theo Điều 9 BLHS 2015"," nên không phải bồi thường"," và mọi cá nhân đều có lỗi"])
def test_no_partial_claim(client,extra):
    a,p,t=ask(client,"Người có lỗi cố ý gián tiếp thấy trước hậu quả"+extra+". Đúng hay sai?","AUTO",False)
    assert a.startswith(GAP) and not p["statutory_hits"] and not p["textbook_hits"] and not t["raw_llm_used"]


def test_chapter_five_and_law_in_one_message(client):
    a,p,t=ask(client,"1. "+QUESTIONS[32]+"\n2. "+QUESTIONS[0],"AUTO",False)
    first,second=p["statement_results"]
    assert first["verdict"]==NO and first["source_ids"]==[LAW+"16",LAW+"19"]
    assert second["verdict"]==YES and second["source_id"]==FAULT
    assert len(p["statutory_hits"])==2 and not t["raw_llm_used"] and not t["guardrail"]["unverified_citations"]


def test_do_not_use_criminal_law_as_generic_fallback(client):
    a,p,t=ask(client,"Vô ý vì quá tự tin và vô ý do cẩu thả đều không thấy trước hậu quả. Đúng hay sai?","AUTO",False)
    assert a.startswith(NO) and "thấy trước" in a and not p["statutory_hits"]


def test_sparse_scenarios(client):
    for q in ("Không thấy trước hậu quả là lỗi gì?","Không mong muốn hậu quả là lỗi gì?",
              "Nếu chỉ biết chủ thể thấy trước hậu quả thì là lỗi gì?"):
        a,p,t=ask(client,q,"AUTO",False)
        assert a.startswith(GAP) and not p["statutory_hits"] and not p["textbook_hits"]

@pytest.mark.parametrize("prompt,lead,words", [
    ("Trong lỗi vô ý vì quá tự tin, chủ thể luôn thấy trước hậu quả sẽ xảy ra.", NO,"khả năng"),
    ("Trong lỗi vô ý vì quá tự tin, chủ thể luôn tin rằng hậu quả sẽ không xảy ra.", NO,"ngăn ngừa"),
    ("Trong lỗi vô ý vì quá tự tin, chủ thể thấy trước hậu quả tất yếu xảy ra.", NO,"khả năng"),
    ("Chủ thể thấy trước hậu quả có thể xảy ra nhưng cho rằng hậu quả sẽ không xảy ra. Đây là lỗi gì?", "", "vô ý vì quá tự tin"),
    ("Chủ thể thấy trước hậu quả nhưng tin rằng có thể ngăn ngừa được hậu quả. Đây là lỗi gì?", "", "vô ý vì quá tự tin"),
    ("Chủ thể không thấy trước hậu quả dù phải thấy trước và có thể thấy trước hậu quả đó. Đây là lỗi gì?", "", "vô ý do cẩu thả"),
    ("Chủ thể không thấy trước hậu quả mặc dù có thể thấy trước. Đây là lỗi gì?", GAP, "nghĩa vụ"),
    ("Chủ thể không thấy trước hậu quả dù phải thấy trước. Đây là lỗi gì?", GAP, "khả năng"),
    ("Người có lỗi cố ý gián tiếp đã thấy trước hậu quả nhưng tin rằng hậu quả sẽ không xảy ra.", NO, "để mặc"),
    ("Người thực hiện thấy trước hậu quả có thể xảy ra nhưng không mong muốn và có ý thức để mặc cho hậu quả xảy ra. Đây là lỗi gì?", "", "cố ý gián tiếp"),
])
def test_modal(client,prompt,lead,words):
    a,p,t=ask(client,prompt,"AUTO",False)
    assert a.startswith(lead) and words in a.lower(),a[:210]
    assert not p["statutory_hits"] and not t["raw_llm_used"]
    assert [d["doc_id"] for d in p["textbook_hits"]]==([] if lead==GAP else [FAULT])
    if not lead:
        assert not a.startswith((YES,NO,GAP))

VIOLATIONS="TB_CH05_5.1_5.2"
PARAPHRASES=[
"Phân biệt năng lực hành vi dân sự với năng lực pháp luật dân sự, cho ví dụ minh họa.",
"Tất cả trẻ em đều không có năng lực hành vi dân sự. Đúng hay sai?",
"Năng lực hành vi dân sự có từ khi sinh ra. Đúng hay sai, giải thích?",
"Nhà nước vừa có tính giai cấp vừa có tính xã hội đúng không ạ?",
"Nhà nước có tính xã hội nên không có tính giai cấp. Đúng hay sai?",
"Nhà nước chỉ phục vụ giai cấp thống trị. Đúng hay sai?",
"Đúng hay sai? Mọi vi phạm pháp luật đều là tội phạm. Giải thích và nêu ví dụ.",
"Tại sao lỗi vô ý vì quá tự tin khác với lỗi cố ý gián tiếp?",
"Lỗi cố ý trực tiếp khác lỗi cố ý gián tiếp ở điểm nào?",
"Lỗi cố ý và lỗi vô ý khác nhau thế nào?",
"Phân biệt vô ý do cẩu thả và vô ý vì quá tự tin, cho ví dụ.",
"PLĐC: Chủ thể nào cũng có năng lực hành vi dân sự đầy đủ. Đúng hay sai?",
"Vì sao nói nhà nước mang cả tính giai cấp và tính xã hội?",
"Người từ đủ 18 tuổi là người thành niên. Đúng hay sai?",
"Thấy trước hậu quả nhưng không mong muốn hậu quả xảy ra là lỗi vô ý. Đúng hay sai?",
"Trong lỗi vô ý do cẩu thả, chủ thể thấy trước hậu quả nhưng không mong muốn hậu quả xảy ra.",
"Pháp luật vừa mang tính giai cấp vừa mang tính xã hội. Đúng hay sai?",
"Nhận định này đúng hay sai và giải thích: Nhà nước không chỉ mang bản chất giai cấp mà còn mang bản chất xã hội.",
"Phân biệt quy phạm pháp luật với điều luật.",
"Mọi hành vi trái pháp luật đều là vi phạm pháp luật. Đúng hay sai?",
"Giải thích năng lực hành vi dân sự và năng lực pháp luật dân sự, ví dụ?",
"Lỗi gián tiếp là gì?",
]

@pytest.mark.parametrize("i",range(len(PARAPHRASES)))
def test_paraphrase(client,i):
    lead=["",NO,NO,YES,NO,NO,NO,"","","","",NO,"",YES,NO,NO,YES,YES,"",NO,"",""][i]
    expected={0:[LAW+"16",LAW+"19"],1:[LAW+"21"],2:[LAW+"16",LAW+"19",LAW+"21"],
              3:[NATURE],4:[NATURE],5:[NATURE],6:[VIOLATIONS],11:[LAW+"21"],12:[NATURE],
              13:[LAW+"20"],16:["TH_CH03_SEC01_LAW_ORIGIN_NATURE"],17:[NATURE],
              18:["TH_CH04_SEC02_QPPL_EXPRESSION"],19:["TH_CH05_SEC02_VPPL_SIGNS"],
              20:[LAW+"16",LAW+"19"]}.get(i,[FAULT])
    a,p,t=ask(client,PARAPHRASES[i],"AUTO",False)
    assert sorted(d["doc_id"] for d in p["statutory_hits"]+p["textbook_hits"])==sorted(expected),a[:120]
    assert not t["raw_llm_used"] and not t["guardrail"]["unverified_citations"]
    assert a.startswith(lead) if lead else not a.startswith((YES,NO,GAP))
    assert "Giải thích" in a
