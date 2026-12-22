from hashlib import sha256

from research.v3.knowledge.civil_crossrefs import article_units, check_links


def test_clause_and_point_include_following_blocks():
    blocks = ("1. Opening.", "a) First.", "Continuation.", "b) Second.", "2. Next.")
    units = article_units(blocks)
    assert units[(1, None)] == (0, 4)
    assert units[(1, "a")] == (1, 3)
    assert units[(1, "b")] == (3, 4)
    assert units[(2, None)] == (4, 5)
    assert units[(None, None)] == (0, 5)


def test_groups_preserve_exact_clause_and_validate_same_mentions():
    articles = {
        20: ("1. First.", "2. Các điều 22, 23 và 24 của Bộ luật này."),
        22: ("Original.",),
        23: ("Original.",),
        24: ("Original.",),
        620: ("1. Original.",),
        621: ("1. Original.", "2. Original."),
        644: ("1. First.", "2. Điều 620 hoặc khoản 1 Điều 621 của Bộ luật này."),
    }
    expected = [(20, 2, None, 22, None, None), (20, 2, None, 23, None, None),
                (20, 2, None, 24, None, None), (644, 2, None, 620, None, None),
                (644, 2, None, 621, 1, None)]
    result = check_links(articles, expected)
    assert [row["status"] for row in result] == ["MATCH"] * len(expected)
    assert [(row["source"]["article"], row["source"]["clause"], row["source"]["point"],
             row["target"]["article"], row["target"]["clause"], row["target"]["point"])
            for row in result] == expected
    last = result[-1]
    assert last["mention"]["sha256"] == sha256("khoản 1 Điều 621".encode()).hexdigest()
    assert "Original." not in repr(result)


def test_wrong_clause_missing_target_and_unexpected_reference_are_quarantined():
    articles = {
        644: ("1. First.", "2. Điều 620 hoặc khoản 2 Điều 621 của Bộ luật này."),
        621: ("1. Original.", "2. Original."),
    }
    expected = [(644, 2, None, 620, None, None), (644, 2, None, 621, 1, None)]
    assert [row["status"] for row in check_links(articles, expected)] == [
        "TARGET_MISSING", "MENTION_MISSING", "UNEXPECTED_MENTION"
    ]


def test_lowercase_point_clause_retains_point_and_ignores_external_law():
    articles = {
        22: ("1. Explicit.", "a) điểm b khoản 1 Điều 621 của Bộ luật này.",
             "b) Điều 12 của Luật giả định."),
        621: ("1. Original.", "a) First.", "b) Second."),
    }
    links = check_links(articles, [(22, 1, "a", 621, 1, "b")])
    assert [row["status"] for row in links] == ["MATCH"]
    assert links[0]["target"]["unit"]["blocks"] == [3, 3]
