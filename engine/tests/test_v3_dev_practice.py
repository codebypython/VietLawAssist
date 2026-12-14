import json
from hashlib import sha256

import pytest

from research.v3.unified import dev_practice
from research.v3.unified.dev_release import jsonl_bytes


def test_only_the_three_authored_answers_change(tmp_path, monkeypatch):
    rows = [{
        "id": case_id,
        "split": "development",
        "question": "Original question",
        "required_sources": ["Original source"],
        "oracle": {"action": "refuse" if "ngoai-mon" in case_id else "answer"},
        "rubric": ["Original rubric"],
        "gold": item.previous,
    } for case_id, item in dev_practice.AMENDMENTS.items()]
    rows.append({"id": "other", "split": "development", "gold": "Unchanged"})
    data = jsonl_bytes(rows)
    predecessor = tmp_path / "errata-1.jsonl"
    predecessor.write_bytes(data)
    monkeypatch.setattr(dev_practice, "PREDECESSOR_SHA256", sha256(data).hexdigest())
    monkeypatch.setattr(dev_practice, "D80_CASE_COUNT", len(rows))
    files = dev_practice.practice_files(predecessor)
    revised = [json.loads(line) for line in files["d80_scoring_errata_2.jsonl"].splitlines()]
    assert predecessor.read_bytes() == data
    assert revised[-1] == rows[-1]
    for old, new in zip(rows[:-1], revised[:-1], strict=True):
        assert new["gold"] == dev_practice.AMENDMENTS[old["id"]].revised
        assert {key for key in old if old[key] != new[key]} == {"gold"}
    report = json.loads(files["errata_report.json"])
    assert report["scoring_sha256"] == sha256(files["d80_scoring_errata_2.jsonl"]).hexdigest()


def test_rejects_any_other_input(tmp_path):
    path = tmp_path / "other.jsonl"
    path.write_text("[]", encoding="utf8")
    with pytest.raises(ValueError, match="predecessor digest"):
        dev_practice.practice_files(path)
