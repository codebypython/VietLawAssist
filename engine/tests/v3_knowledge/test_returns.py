from copy import deepcopy
from datetime import datetime, timezone
import pytest
from research.v3.knowledge.returns import compare, collect, propose


def example():
    return [dict(id="training-1", task="K02", digest="3"*64, slot="A",
                 **{k: None for k in ("person_id", "role", "signed_utc", "minutes",
                 "independent_solution", "sources", "outcome", "proof")})]


def answer(slot="A", who="A"):
    template = example()
    template[0]["slot"] = slot
    values = deepcopy(template)
    values[0].update(person_id=who, role="subject_expert", signed_utc="2025-04-05T10:25:10Z",
                     minutes=15, independent_solution="fixture", sources="test-source",
                     outcome="REVISE", proof="test-"+slot)
    return template, values


def test_blank_proposal_and_unverified():
    a, b = answer()
    assert collect(a, a)["proposed"] == 0
    pair = compare(collect(a,b), collect(*answer("B", "B")))
    assert pair["matching_proposals"] == 1 and pair["verified"] == 0
    assert pair["minutes_verified"] is None and pair["release_eligible"] is False
    assert not pair["adjudicate"]
    assert "fixture" not in str(pair)


@pytest.mark.parametrize("key,value", [
    ("id","alien"),("task","K06"),("digest","9"*64),("slot","B"),("minutes",True),
    ("minutes",0),("signed_utc","2025-04-05"),("signed_utc","3025-04-05T10:25:10Z"),
    ("outcome","human_verified"),("proof",""),("independent_solution",None)])
def test_invalid(key, value):
    template, submitted = answer()
    submitted[0][key] = value
    with pytest.raises(ValueError):
        collect(template, submitted)


def test_no_double_role_or_cross_binding():
    left = collect(*answer())
    for invalid in [left,collect(*answer("B","a"))]:
        with pytest.raises(ValueError):
            compare(left,invalid)
    a, b = answer("B","B")
    b[0]["outcome"] = "DISAGREE"
    diff = compare(left,collect(a,b))
    assert diff["adjudicate"] == ["training-1"]


def test_duplicate_signature_reference_and_identity_drift():
    first = collect(*answer())
    t,v = answer("B","B")
    v[0]["proof"] = "test-A"
    with pytest.raises(ValueError):
        compare(first,collect(t,v))
    t[0]["digest"] = v[0]["digest"] = "5"*64
    v[0]["proof"] = "other"
    with pytest.raises(ValueError):
        compare(first,collect(t,v))


def test_proposal_is_incomplete_until_signed():
    r = {"id":"sample","comment":"idea","citation":"draft","outcome":"AGREE_IN_PRINCIPLE",
         "minutes":14,"proof":"proposed"}
    data = propose(example(),[dict(r,id="training-1")])
    assert data[0]["independent_solution"] == "idea" and data[0]["signed_utc"] is None
    with pytest.raises(ValueError):
        collect(example(),data)
