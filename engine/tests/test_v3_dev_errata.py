import pytest

from research.v3.unified.dev_errata import amendments, revise_gold, verified_predecessor


def test_changes_touch_only_gold_in_a_copy():
    row = {
        "id": "d80-the-vi-hai-chau",
        "gold": (
            "Di sản ròng 900 triệu đồng, chia theo luật.\n"
            "Suất theo nhánh là 450 triệu đồng.\n"
            "Nhi và Nam thế vị Vũ, cùng hưởng một suất của nhánh Vũ theo Điều 652.\n"
            "Hai cháu mỗi người 225 triệu, Ái 450 triệu. Không phát sinh phần bắt buộc và tổng chia là 900 triệu."
        ),
        "question": "Đề thừa kế",
        "required_sources": ["BLDS2015:650", "BLDS2015:651", "BLDS2015:652"],
        "oracle": {
            "numeric": [
                {"label": "Ái", "unit": "VND", "value": "450000000"},
                {"label": "Nhi", "unit": "VND", "value": "225000000"},
                {"label": "Nam", "unit": "VND", "value": "225000000"},
            ],
        },
    }
    previous = row.copy()
    updated = revise_gold(row, amendments[row["id"]])
    assert row == previous
    assert {key for key in row if updated[key] != row[key]} == {"gold"}
    from research.v3.unified.judge_checks import observed_values
    for fact in row["oracle"]["numeric"]:
        assert observed_values(updated["gold"], fact["label"], "VND") == {int(fact["value"])}


def test_repeated_application_is_rejected():
    with pytest.raises(ValueError, match="predecessor text"):
        revise_gold({"id": "d80-the-vi-hai-chau", "gold": "Phiên bản khác."}, amendments["d80-the-vi-hai-chau"])


def test_unlocked_inputs_are_rejected_before_parsing(tmp_path):
    original = tmp_path / "d80.jsonl"
    predecessor = tmp_path / "d80_scoring.jsonl"
    original.write_bytes(b"invalid development bytes")
    predecessor.write_bytes(b"[]\n")
    with pytest.raises(ValueError, match="D80 digest"):
        verified_predecessor(original, predecessor)
