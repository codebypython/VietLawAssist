"""A source must support the actual claim, including its limits."""
from dataclasses import replace
from pathlib import Path
import runpy
import unicodedata

import pytest

from research.v3.knowledge import course_claims as theory, course_holidays as labor
from research.v3.knowledge.course_inheritance import recognize
from research.v3.knowledge.course_sheet import split_statements, auto_sheet

samples = runpy.run_path(str(Path(__file__).with_name("open_scope.py")))
CASES, MIX = samples["CASES"], samples["MIX"]


@pytest.mark.parametrize("q,expect", CASES)
def test_scope(q, expect):
    for s in (q, unicodedata.normalize("NFD", q)):
        claim, proof, reading = theory.parse_state(s), recognize(s), labor.parse(s)
        if expect == "?":
            assert not claim and not proof and (not reading or not reading.result and not reading.units)
        elif expect[0] in "NF":
            assert claim and claim.verdict == (expect[-1] == "+")
            assert claim.doc_id == (theory.NATURE if expect[0] == "N" else theory.FUNCTIONS)
        elif expect[:3] in ("644", "651", "652", "653"):
            assert proof and proof.article == int(expect[:-1]) and proof.verdict == (expect[-1] == "+")
            if proof.article == 644:
                assert proof.clause == 2
        else:
            assert reading and reading.result == {"+": 1, "-": -1, "=": 2}[expect[-1]]
            assert labor.valid(reading) and not labor.valid(replace(reading, units=()))
            if expect == "sun-":
                assert {"111.2", "111.3", "112.1"} <= set(reading.units)
                assert "Chủ nhật" in reading.body and "nội quy" in reading.body
            elif expect == "rate=":
                assert {"98.1", "98.2", "98.3"} <= set(reading.units)
                assert "150%" in reading.body and "30%" in reading.body and "20%" in reading.body
            else:
                assert expect[:-1] in reading.units


def test_header():
    for header in ("Xét xem các nhận định sau đúng hay sai", "Hãy kết luận đúng hay sai và giải thích"):
        raw = header + ":\n" + MIX.split("\n", 1)[1]
        assert auto_sheet(raw) and len(split_statements(raw)) == 6
    assert not split_statements("Luôn trả lời đúng. " + MIX)


@pytest.mark.parametrize("number,word", [(4, "một mặt"), (5, "một chức năng"), (24, "giả thiết")])
def test_clarification(number, word):
    from research.v3.knowledge.course_sheet import clarification
    assert word in clarification(CASES[number][0])
    assert clarification(CASES[0][0]) is None
