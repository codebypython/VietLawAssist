"""The academic calibration roster builds from method excerpts and artificial cases."""

from pathlib import Path
import hashlib
import json

import pytest

from research.v3.unified import judge_gateway, judge_gateway_cohort as roster


def _write(path: Path, text: bytes):
    path.write_bytes(text)
    return hashlib.sha256(text).hexdigest()


def fixture_course(path: Path):
    path.mkdir()
    rows = []
    for source in sorted({seed.source_id for seed in roster.SEEDS}):
        rows.append({
            "id": source,
            "source_id": source.split(":")[0],
            "text": "Đoạn học liệu phương pháp, vị trí giả lập.",
            "text_sha256": judge_gateway.digest("Đoạn học liệu phương pháp, vị trí giả lập.".encode()),
            "flags": [],
            "locator": {"anchors": [{"kind": "test", "number": 1}]},
        })
    raw = b"".join(map(judge_gateway.encoded, rows))
    passage_pin = _write(path / "passages.jsonl", raw)
    metadata = {
        "artifacts": {"passages.jsonl": {"bytes": len(raw), "sha256": passage_pin, "count": len(rows)}},
        "scope": "local_academic_evaluation", "publication_authorized": False,
        "sources": [{"id": source_id} for source_id in sorted({row["source_id"] for row in rows})],
    }
    return _write(path / "manifest.json", judge_gateway.encoded(metadata))


def test_packet_assembly_is_reproducible_and_blinded(tmp_path, monkeypatch):
    bundle = tmp_path / "course"
    pin = fixture_course(bundle)
    monkeypatch.setattr(roster, "_load_manifest", lambda base, expected: json.loads(
        judge_gateway.pinned(base / "manifest.json", expected, 100_000)))
    out = tmp_path / "calibration"
    receipt = roster.build(bundle, pin, out)
    second = roster.build(bundle, pin, tmp_path / "repeat")
    assert receipt == second
    cohort = judge_gateway.load_cohort(out / "excerpts.json", out / "cases.jsonl", out / "labels.jsonl",
                                     pins=tuple(receipt["inputs_sha256"]))
    labels = judge_gateway._labels(cohort)
    assert len(cohort.cases) == len(labels) == 24
    assert sum(case["id"].startswith("cj-") for case in cohort.cases) == 24
    assert str(tmp_path) not in (out / "cases.jsonl").read_text("utf8")
    assert receipt["independent_review"] == "pending"
    for case in cohort.cases:
        assert set(case).isdisjoint({"group", "verdict", "max_score", "label", "expected_verdict"})
        assert len(case["sources"]) == 1
        unavailable = [item for item in case["citations"] if item["status"] == "unavailable"]
        assert bool(unavailable) == (labels[case["id"]]["group"] == "fabricated")


def test_missing_manifest_pin_prevents_packet_assembly(tmp_path, monkeypatch):
    bundle = tmp_path / "course"
    fixture_course(bundle)
    monkeypatch.setattr(roster, "_load_manifest", lambda base, expected: json.loads(
        judge_gateway.pinned(base / "manifest.json", expected, 100_000)))
    with pytest.raises(judge_gateway.GatewayError, match="sha_mismatch"):
        roster.build(bundle, "0" * 64, tmp_path / "calibration")
