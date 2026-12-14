"""No student material, private keys or live API calls in the demonstration."""
from html.parser import HTMLParser
from pathlib import Path
from fractions import Fraction
import pytest
from research.v3.knowledge.showcase import page, make_example, result, verify_page

OWNER=Path.home()/".codex/vietlaw-v3/03-knowledge"


class Scan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=set()
        self.targets=[]
        self.terms=0

    def handle_starttag(self,tag,attrs):
        assert tag not in {"script","img","iframe","embed","form","object","video","audio","link"}
        for k,v in attrs:
            assert not k.startswith("on")
            if k in ("href","src"):
                assert v.startswith("#")
                self.targets.append(v[1:])
            if k=="id":
                assert v not in self.ids
                self.ids.add(v)
        if tag=="details":
            self.terms+=1


def test_local_demonstration_and_no_disclosure():
    body=page()
    parser=Scan()
    parser.feed(body)
    assert set(parser.targets)<=parser.ids
    assert parser.terms>=8
    for phrase in ["VietLawAssist","Ngày sinh","Minh họa","Điều 644","Điều 174","Kết quả","Chưa phát hành"]:
        assert phrase in body
    for phrase in ["://","fam_","reserve_","ORACLE-K02","RV01","P018","<script","C:/","candidate-key","student_id"]:
        assert phrase not in body
    assert body.count("data-lesson=")==8
    assert "checked" in body and "label" in body


def test_math_changes_only_with_relevant_fact():
    example=make_example()
    assert result(example,"unknown") is None
    assert result(example,"minor")==[120,120,120]
    assert result(example,"adult")==[120,0,240]
    for k in ("minor","adult"):
        assert sum(result(example,k))==360
    assert Fraction(example["net"],2)*Fraction(2,3)==120
    with pytest.raises(ValueError):
        result(example,"unsure")


def test_verified_display():
    assert verify_page(OWNER)==len(page().encode())
