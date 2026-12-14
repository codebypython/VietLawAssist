"""K02 development exercises use synthetic facts with a separate manually written key."""
from copy import deepcopy
from fractions import Fraction

import pytest

from research.v3.knowledge.oracle import (
    candidate_key, case_digest, exercises, parse_official, review_packet, verify,
)


def case(index=0):
    return exercises()[index]


def key(index=0):
    return candidate_key()[case(index)["id"]]


def test_independent_exact_allocation_with_partial_testament():
    proof = key()
    assert verify(case(), proof) == []
    assert Fraction(proof["net"]) == Fraction(893, 2)
    assert Fraction(proof["statutory_share"]) == Fraction(893, 4)
    assert Fraction(proof["top_up"]["cha"]) == Fraction(1057, 12)
    assert Fraction(proof["final"]["nguoi_ban"]) == Fraction(2843, 12)

    wrong = deepcopy(proof)
    wrong["final"]["cha"], wrong["final"]["con"] = wrong["final"]["con"], wrong["final"]["cha"]
    assert "RECIPIENT_MISMATCH" in verify(case(), wrong)
    wrong = deepcopy(proof)
    wrong["final"]["cha"] = "149"
    assert "CONSERVATION" in verify(case(), wrong)
    wrong = deepcopy(proof)
    wrong["top_up"]["cha"] = "0"
    assert "TOP_UP" in verify(case(), wrong)
    wrong = deepcopy(proof)
    wrong["final"]["cha"] = 148.83
    assert "BAD_FRACTION" in verify(case(), wrong)


def test_representation_uses_branch_weight_and_does_not_protect_grandchildren():
    proof = key(1)
    assert verify(case(1), proof) == []
    assert Fraction(proof["statutory_share"]) == Fraction(461, 2)
    assert Fraction(proof["final"]["chau_1"]) == Fraction(461, 4)
    assert "con_qua_doi_truoc" not in proof["final"]
    assert not proof["mandatory_minimum"]


def test_rejection_before_partition_and_eligibility_no_valueless_branch():
    item = case(2)
    proof = key(2)
    assert verify(item, proof) == []
    assert set(proof["final"]) == {"me", "con_truong_thanh"}
    assert "tu_choi" not in proof["final"]
    wrong = deepcopy(proof)
    wrong["final"]["tu_choi"] = "0"
    assert "RECIPIENT_MISMATCH" in verify(item, wrong)


def test_missing_facts_only_clarification_and_conditional_arithmetic():
    proof = key(3)
    assert verify(case(3), proof) == []
    assert proof["final"] is None and proof["requires"].strip()
    assert verify(case(4), key(4)) == []
    wrong = deepcopy(key(4))
    wrong["final"] = {"con": "7"}
    assert "UNSUPPORTED_ALLOCATION" in verify(case(4), wrong)
    wrong = deepcopy(proof)
    wrong["branches"][0]["result"]["final"]["me"] = "7"
    assert any(code.startswith("BRANCH_") for code in verify(case(3), wrong))


def test_review_packets_are_independent_and_binding():
    original_a, original_b = [review_packet(tag) for tag in ("A", "B")]
    assert original_a["status"] == original_b["status"] == "PENDING"
    rows = lambda packet: {v["exercise"]["id"]: v for v in packet["cases"]}
    assert rows(original_a) == rows(original_b)
    assert [v["exercise"]["id"] for v in original_a["cases"]] != [
        v["exercise"]["id"] for v in original_b["cases"]]
    for row in rows(original_a).values():
        assert set(row["exercise"]) == {"id", "prompt", "as_of"}
        assert row["input_sha256"] == case_digest(row["exercise"])
        assert row["submission"] is None
    with pytest.raises(ValueError):
        review_packet("human_verified")


def test_official_locator_ignores_malformed_body_heading_class():
    html = '''
<p id="title" class="prov-article"><b>Điều 644. Tên</b></p>
<p id="one" class="prov-clause">1. Một số <a href="x">từ</a>, sau điều kiện.</p>
<p id="two" class="prov-article">2. Ngoại lệ.</p>
<p class="prov-chapter">Chương sau</p>
<p class="prov-article">Điều 645. Tên khác</p>
'''
    rows = parse_official(html, {644})
    assert rows[644][0] == ("title", "Điều 644. Tên")
    assert rows[644][1] == ("one", "1. Một số từ, sau điều kiện.")
    assert rows[644][2] == ("two", "2. Ngoại lệ.")
    assert len(rows[644]) == 3
