"""Offline judge packet provenance, resumability and data boundaries."""

from datetime import date
import json

import pytest

from research.v3.unified.dev_release import jsonl_bytes
from research.v3.unified.judge_packets import PacketInputs, collect, prepare
from research.v3.unified.judge_remote import Rubric
from research.v3.unified.judge_schema import Case, MODES, digest_file, read_rows, strict_json


@pytest.fixture
def inputs(tmp_path):
    cases = tmp_path / "cases.jsonl"
    cases.write_bytes(jsonl_bytes(
        dict(id=f"case-{mode}-{i}", family_id=f"family-{mode}-{i}", mode=mode,
             split="development", synthetic=True, as_of="2026-12-14",
             question="Gửi lời chào trong lớp học.", gold="Chào bạn!",
             required_sources=[], rubric=["Chào lại"], oracle={"action": "greet"})
        for mode in MODES for i in range(10)
    ))
    source = tmp_path / "sources.jsonl"
    source.write_bytes(jsonl_bytes([
        {"source_id": "TH_3", "kind": "academic", "text": "Trích đoạn gốc.",
         "interval_verified": True}
    ]))
    return PacketInputs("D80", cases, (source,), None, date(2026, 12, 14), "gpt-independent", "qwen-test")


def records(folder):
    manifest = strict_json((folder / "manifest.json").read_text(encoding="utf-8"))
    return manifest["packets"]


def response(folder, inputs, entry, **extra):
    case = read_rows(inputs.cases, Case)[entry["id"]]
    rubric = Rubric.load().for_case(case)
    return {
        "packet_sha256": entry["sha256"],
        "manifest_sha256": digest_file(folder / "manifest.json"),
        "model": inputs.judge_model,
        "kind": "fixture",
        "invocation_id": "test-run",
        "grade": {
            "id": case.id, "verdict": "correct", "action": "greet",
            "criteria": {c["id"]: {"score": c["max_points"], "reason": "Đạt ý."} for c in rubric},
            "issues": [], "applicable_sources": [], "reason": "Có lời chào."
        },
        **extra,
    }


def test_prepare_exports_exact_messages_without_target_metadata(tmp_path, inputs):
    outbox = tmp_path / "outbox"
    manifest = prepare(inputs, outbox)
    assert manifest["cases"] == 80
    assert manifest["input_sha256"]["cases"] == digest_file(inputs.cases)
    assert manifest["input_sha256"]["corpus"] == [digest_file(inputs.corpora[0])]
    entry = records(outbox)[0]
    path = outbox / entry["file"]
    assert digest_file(path) == entry["sha256"]
    packet = strict_json(path.read_text(encoding="utf-8"))
    content = strict_json(packet["messages"][1]["content"])
    assert packet["id"] == content["id"] == entry["id"]
    assert "Đây là kiểm định đáp án" in packet["messages"][0]["content"]
    assert content["answer"] == "Chào bạn!"
    assert not {"gold", "case_rubric", "expected", "model_revision"} & content.keys()
    assert packet["evidence_sha256"] and packet["row_sha256"]
    assert prepare(inputs, outbox) == manifest


def test_collect_is_resumable_and_cannot_unlock_live_acceptance(tmp_path, inputs):
    outbox = tmp_path / "outbox"
    prepare(inputs, outbox)
    first, second, *_ = records(outbox)
    batch1, batch2 = tmp_path / "batch1.jsonl", tmp_path / "batch2.jsonl"
    batch1.write_bytes(jsonl_bytes([response(outbox, inputs, first)]))
    batch2.write_bytes(jsonl_bytes([response(outbox, inputs, second, kind="independent_agent")]))
    first_report, resumed_report = tmp_path / "partial", tmp_path / "resumed"
    one = collect(inputs, outbox, [batch1], first_report)
    two = collect(inputs, outbox, [batch1, batch2], resumed_report)
    assert one["received"] == 1
    assert two["received"] == 2 and two["pending"] == 78
    assert two["acceptance_evidence"] is False and two["live"] is False
    assert two["response_kinds"] == {"fixture": 1, "independent_agent": 1}
    assert two["report_sha256"]["responses.jsonl"] == digest_file(resumed_report / "responses.jsonl")
    grades = {r["id"]: r for r in map(json.loads, (resumed_report / "grades.jsonl").read_text(
        encoding="utf-8").splitlines())}
    assert grades[first["id"]]["verification_status"] == "fixture_scored"
    independent = grades[second["id"]]
    assert independent["verification_status"] == "offline_verified"
    assert independent["judge_model_reported"] == inputs.judge_model
    assert independent["judge_model_observed"] is None
    assert (resumed_report / "spotcheck.json").is_file()


@pytest.mark.parametrize("mutation, expected", [
    ("manifest", "Manifest"),
    ("packet", "Packet"),
    ("changed_sources", "Manifest"),
    ("cross_run", "response manifest"),
    ("bad_grade", "judge_wrong_action_marked_correct"),
    ("model", "judge model"),
    ("duplicate", "Duplicate offline response"),
])
def test_collect_rejects_modified_inputs_or_unbound_response(tmp_path, inputs, mutation, expected):
    outbox = tmp_path / "outbox"
    prepare(inputs, outbox)
    entry = records(outbox)[0]
    row = response(outbox, inputs, entry)
    if mutation == "manifest":
        with (outbox / "manifest.json").open("ab") as stream:
            stream.write(b"\n")
    elif mutation == "packet":
        with (outbox / entry["file"]).open("ab") as stream:
            stream.write(b"\n")
    elif mutation == "changed_sources":
        with inputs.corpora[0].open("ab") as stream:
            stream.write(jsonl_bytes([{"source_id": "TH_4", "kind": "academic", "text": "Mới.",
                                      "interval_verified": True}]))
    elif mutation == "cross_run":
        row["manifest_sha256"] = "a" * 64
    elif mutation == "bad_grade":
        row["grade"]["action"] = "answer"
    elif mutation == "model":
        row["model"] = "qwen-test"
    result = tmp_path / "batch.jsonl"
    result.write_bytes(jsonl_bytes([row, row] if mutation == "duplicate" else [row]))
    destination = tmp_path / "invalid"
    with pytest.raises(ValueError, match=expected):
        collect(inputs, outbox, [result], destination)
    assert not destination.exists()


def test_prepare_rejects_holdout_and_unknown_dataset(tmp_path, inputs):
    from dataclasses import replace

    outbox = tmp_path / "outbox"
    inputs.cases.write_bytes(inputs.cases.read_bytes().replace(b'"development"', b'"test"', 1))
    with pytest.raises(ValueError, match="split"):
        prepare(inputs, outbox)
    with pytest.raises(ValueError, match="Unsupported dataset"):
        prepare(replace(inputs, dataset="T80"), outbox)
    assert not outbox.exists()
