"""Only synthetic rows. A local verifier is a test double, never a real custodian."""

import pytest
from research.v3.knowledge.frozen_scan import scan, commitment


def synthetic(i,split):
    return dict(id=f"case_{i}",split=split,family_id=f"family_{i}",source_group=f"origin_{i}",
                variant_root=f"root_{i}",entities=[],question="Tình huống mẫu để kiểm năm từ",
                answer="Nội dung riêng dùng thử một lần",
                graph=dict(nodes=[dict(id="a",role="member")],edges=[],issues=["test"]))


def request():
    return dict(candidates=[synthetic(1,"development")],references=[synthetic(2,"test")],
                exclusions={},approved=set(),nonce="a"*64)


def test_binding_for_one_authorized_inventory(capsys):
    bundle=request()
    expected=commitment(**bundle)
    seen=set()
    def approve(token):
        if token!=expected or token in seen:
            return False
        seen.add(token)
        return True
    assert scan(**bundle,authorize=approve)=={"case_1":["CUSTODY_OVERLAP"]}
    with pytest.raises(ValueError,match="custody scan unavailable"):
        scan(**bundle,authorize=approve)
    out=capsys.readouterr()
    assert not out.out and not out.err


@pytest.mark.parametrize("change",["open","ref","omit","proof","extra","allow","nonce","entity","graph"])
def test_changed_inventory_cannot_reuse_authorization(change):
    bundle=request()
    pin=commitment(**bundle)
    if change=="open":
        bundle["candidates"][0]["answer"]+=" changed"
    elif change=="ref":
        bundle["references"][0]["question"]+=" changed"
    elif change=="omit":
        bundle["references"].clear()
    elif change=="proof":
        bundle["exclusions"][0]=[(0,5,"rubric","a"*64)]
    elif change=="extra":
        bundle["references"].append(synthetic(3,"legacy"))
    elif change=="allow":
        bundle["approved"].add(("law","a"*64))
    elif change=="nonce":
        bundle["nonce"]="c"*64
    elif change=="entity":
        bundle["candidates"][0]["entities"].append("a")
    else:
        bundle["references"][0]["graph"]["issues"]=["another"]
    with pytest.raises(ValueError,match="custody scan unavailable"):
        scan(**bundle,authorize=lambda h:h==pin)


@pytest.mark.parametrize("field,value",[("graph",None),("answer"," "),("question",""),("split","train")])
def test_reject_missing_reference_annotations(field,value):
    bundle=request()
    bundle["references"][0][field]=value
    with pytest.raises(ValueError):
        scan(**bundle,authorize=lambda _:True)


def test_deny_unsigned_or_throwing_adapter_and_do_not_expose_input():
    def bad(token):
        raise OSError("private text")
    for gate in (None,bad,lambda _:1):
        with pytest.raises(ValueError) as error:
            scan(**request(),authorize=gate)
        assert str(error.value)=="custody scan unavailable" and error.value.__context__ is None


def test_verify_snapshot_not_mutable_original():
    bundle=request()
    pin=commitment(**bundle)
    def gate(token):
        bundle["candidates"][0]["id"]="substituted"
        return pin==token
    assert scan(**bundle,authorize=gate)=={"case_1":["CUSTODY_OVERLAP"]}
