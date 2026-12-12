"""Fail closed on incomplete, mislabeled, or crossed evidence."""
from hashlib import sha256

import pytest

from VietLawAssist_Cloud_V2.eval.campaign.evidence import (
    lock_questions, verify_answer, metrics,
)


def digest(text):
    return sha256(text.encode()).hexdigest()


def test_question_lock_is_exact_and_contains_no_answers():
    q = {"id":"Q09", "question":"Đúng hay sai?"}
    assert lock_questions([q]) == [{"id":"Q09", "input_sha256":digest(q["question"])}]
    for batch in ([], [q, q], [q, dict(q, id="a")], [dict(q, label=True)],
                  [dict(q, id="../test")], [dict(q, question=" ")], [q, dict(q, question="X")]):
        with pytest.raises(ValueError):
            lock_questions(batch)


def test_no_credit_for_unbound_llm_or_changed_readback():
    text = "Đúng."
    slot = {"id":"H01", "input_sha256":digest("Đề")}
    row = dict(slot, attempted=True, missing=False, timeout=False, run_id="arm1", answer=text,
               done=True, transport_ok=True, final_sha256=digest(text), answer_source="llm",
               readback={"status":"match", "session_id":"sid", "stored_sha256":digest(text)},
               provenance={"session_id":"sid"}, successful_model_posts=1)
    assert verify_answer(row, slot, "arm1", text)
    for key, bad in dict(input_sha256="wrong", final_sha256="wrong", answer="wrong", run_id="arm2",
                         answer_source="unavailable", timeout=True, successful_model_posts=0,
                         done=False, attempted=False, missing=True, transport_ok=False, readback={}).items():
        assert not verify_answer({**row, key:bad}, slot, "arm1", text)
    assert not verify_answer(row, slot, "arm1", "another session")
    assert verify_answer(dict(row, answer_source="symbolic", symbolic_anchor={"proof":1},
                             successful_model_posts=0), slot, "arm1", text)


def test_both_judges_and_full_denominators():
    groups = {"i":"TF", "j":"TF", "k":"SS", "m":"SS"}
    good = dict(score=10, legal=True, critical=False)
    a = {i:good for i in groups}
    b = dict(a, j=dict(good, score=9), k=dict(score=2, legal=False, critical=True))
    result = metrics(groups, a, b, {"i","j","k"})
    assert result["all"] == dict(n=4, verified=3, legal=2, ge8=2, perfect=1, critical=1,
                                 mean_a=7.5, mean_b=5.25, mean=6.375, passed=False)
    assert result["TF"]["perfect"] == 1 and result["TF"]["critical"] == 0
    assert result["SS"]["verified"] == 1 and not result["SS"]["passed"]
    with pytest.raises(ValueError):
        metrics(groups, a, {"i":good}, {"i","j","k"})
