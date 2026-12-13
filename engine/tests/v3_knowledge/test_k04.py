import json

import pytest

from research.v3.knowledge.exclusions import (
    allow_new, compare_private, exclusions, normalize, check_split,
)


def test_legacy_inputs_never_allowed_by_renaming():
    catalogue = exclusions()
    assert catalogue["default"] == "DENY"
    assert len(catalogue["frozen_legacy_digests"]) >= 9
    for name in ("legacy.json", "15K", "student", "MODEL", "old_answer", "holdout"):
        assert not allow_new(name, "a" * 64, catalogue, {"a" * 64})
    assert not allow_new("original", "a" * 64, catalogue, set())
    h = catalogue["frozen_legacy_digests"][0]
    assert not allow_new("original", h, catalogue, {h})
    assert allow_new("original", "a" * 64, catalogue, {"a" * 64})


def test_intersection_fixture_returns_only_codes():
    original = {"text": "Vì sao đã đủ 18 tuổi?", "entities": [], "graph": "g1", "answer": ""}
    def compare(**patch):
        candidate = dict(original, **patch)
        return compare_private(candidate, [original])
    assert normalize("  VÌ sao Đa\u0303 đủ 18 tuổi. ") == normalize(original["text"])
    assert "EXACT" in compare(text="vì sao đã đủ 18 tuổi.")
    assert "MASKED" in compare(text="Vì sao đã đủ 17 tuổi?")
    assert "GRAPH" in compare(text="Dữ kiện khác.")
    assert "17" not in json.dumps(compare(text="Vì sao đã đủ 17 tuổi?"))
    assert compare_private(original, []) == ["REFERENCE_MISSING"]
    assert compare_private({}, [original]) == ["INCOMPLETE"]
    a = dict(original, text="Bạn Lam đã đủ 18 tuổi", entities=["Lam"])
    b = dict(original, text="Bạn Dung đã đủ 17 tuổi", entities=["Dung"])
    assert "MASKED" in compare_private(a, [b])
    x = "một hai ba bốn năm sáu bảy tám chín mười mười một mười hai mười ba"
    assert "NEAR" in compare_private(dict(a, text=x), [dict(b, text=x+" hơn")])
    assert "ANSWER" in compare_private(dict(a, answer=x), [dict(b, answer=x)])


@pytest.mark.parametrize("field", ["family_id", "source_group", "graph", "variant_root"])
def test_split_collision(field):
    a = dict(family_id="f1", source_group="s1", graph="g1", variant_root="r1", split="train")
    b = dict(family_id="f2", source_group="s2", graph="g2", variant_root="r2", split="dev")
    assert not check_split([a, b])
    b[field] = a[field]
    assert check_split([a, b]) == ["CROSS_SPLIT"]
