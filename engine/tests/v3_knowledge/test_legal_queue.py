import pytest

from research.v3.knowledge.legal_queue import reconcile


def test_missing_is_never_a_match_and_same_article_in_another_law_is_distinct():
    metadata = [{"law_code": law, "article_number": "7", "comparison": "F_ONLY",
                 "inherited_dates": "NOT_COMPARABLE"} for law in ("A", "B")]
    evidence = [("A", "7", "MATCH_NFC_WHITESPACE", "a"*64)]
    result = reconcile(metadata, evidence)
    assert len(result) == 2
    assert all(row["publishable"] is False for row in result)
    assert {x["code"]: x["alignment"] for x in result} == {
        "A": "MATCH_NFC_WHITESPACE", "B": "NO_PIN"
    }
    with pytest.raises(ValueError):
        reconcile(metadata, evidence*2)
    with pytest.raises(ValueError):
        reconcile(metadata, [("C", "7", "MATCH_NFC_WHITESPACE", "a"*64)])
    with pytest.raises(ValueError):
        reconcile(metadata, [("A", "7", "MATCH_NFC_WHITESPACE", None)])


def test_prioritize_absent_edition_and_differing_dates():
    rows = [{"law_code": "A", "article_number": str(i), "comparison": "IDENTICAL_BYTES",
             "inherited_dates": "DIFFERENT_INHERITED_FIELDS" if i == 3 else "SAME_INHERITED_FIELDS"}
            for i in (1, 2, 3)]
    evidence = [("A", "1", "MATCH_NFC_WHITESPACE", "b"*64),
                ("A", "2", "OFFICIAL_BODY_ABSENT", None),
                ("A", "3", "MATCH_NFC_WHITESPACE", "c"*64)]
    result = reconcile(rows, evidence)
    assert result[-1]["article"] == "1"
    assert result[0]["priority"] == result[1]["priority"] == 1
