from copy import deepcopy
from hashlib import sha256

import pytest

from research.v3.unified import agent_training_export as export
from research.v3.unified.dev_release import json_bytes


def _signed_sheet(items, cohorts):
    sheet = {"schema": export.spot_review.SCHEMA, "items": items, "cohorts": cohorts}
    sheet["bundle_sha256"] = sha256(export.spot_review.canonical(sheet)).hexdigest()
    return sheet


def _site_payload(path, sheet, monkeypatch):
    data = ('<script type="application/json" id="review-data">'.encode()
            + export.spot_review.canonical(sheet) + b"</script>")
    path.write_bytes(data)
    monkeypatch.setattr(export, "REVIEW_HTML_SHA", sha256(data).hexdigest())
    monkeypatch.setattr(export, "REVIEW_BUNDLE_SHA", sheet["bundle_sha256"])


@pytest.fixture
def session(tmp_path, monkeypatch):
    item = {
        "key": "a" * 64, "grade": {"correct": True},
        "membership": {"V1": {
            "id": "v1-fixture", "row_sha256": "b" * 64, "packet_sha256": "c" * 64,
        }},
    }
    sheet = _signed_sheet([item], {"V1": {"total_count": 1}, "V2": {"total_count": 0}})
    payload = {
        "schema": sheet["schema"], "bundle_sha256": sheet["bundle_sha256"],
        "cohorts": deepcopy(sheet["cohorts"]), "exported_at": "2026-12-14T10:30:00Z",
        "reviewer": "Kiên", "resume_case_key": None, "totals": {"required": 1, "reviewed": 1},
        "entries": [{"key": item["key"], "memberships": deepcopy(item["membership"]),
                     "decision": {"status": "approve", "note": "Fixture only."}}],
    }
    pin = "1" * 64
    data = {
        "evidence": {"cases_sha256": pin, "split_sha256": pin, "corpus_sha256": [pin],
                     "grade_summary_sha256": pin, "response_batch_sha256": pin,
                     "grades_sha256": pin, "manifest_sha256": pin, "final_manifest_sha256": pin,
                     "preview_sha256": pin, "encoding_receipt_sha256": pin,
                     "tokenizer_receipt_sha256": pin},
        "training": {"v1-fixture": {"id": "v1-fixture", "split": "train"},
                     "v1-unreviewed": {"id": "v1-unreviewed", "split": "validation"}},
        "files": {"train.jsonl": b'{"id":"v1-fixture","split":"train"}\n',
                  "validation.jsonl": b'{"id":"v1-unreviewed","split":"validation"}\n',
                  "spans.jsonl": b""},
        "grades": {
            ident: {"verification_status": "offline_verified", "response_kind": "independent_agent",
                    "judge_model_observed": None, "judge_model_reported": export.owner_intake.JUDGE_LABEL,
                    "invocation_id_reported": "/root/judge_v01", "critical": False,
                    "disagreement": False, "correct": True, "judge_error": None,
                    "packet_sha256": pin, "response_sha256": pin}
            for ident in ("v1-fixture", "v1-unreviewed")
        },
    }
    monkeypatch.setattr(export, "_verify_workspace", lambda *_: (sheet, {"V1": data}))
    return sheet, payload, data


def test_preflight_never_emits_training_artifacts(tmp_path, session):
    result, packages = export.prepare(tmp_path, tmp_path)
    assert result["owner_review_complete"] is False
    assert result["export_authorized"] is False
    assert packages == {}
    assert list(tmp_path.iterdir()) == []


def test_owner_receipt_tied_to_each_exported_row(tmp_path, session):
    _, payload, data = session
    receipt = tmp_path / "synthetic-review.json"
    receipt.write_bytes(json_bytes(payload))
    receipt_pin = sha256(receipt.read_bytes()).hexdigest()
    result, packages = export.prepare(tmp_path, tmp_path, owner_export=receipt, owner_sha256=receipt_pin)
    assert not result["acceptance_evidence"]
    assert result["export_authorized"]
    files = packages["V1"]
    metadata = export.strict_json(files["release.json"].decode())
    assert metadata["judge_kind"] == "independent_agent"
    assert metadata["judge_model_observed"] is None
    assert metadata["owner_sha256"] == receipt_pin
    assert metadata["files_sha256"] == {
        name: sha256(raw).hexdigest() for name, raw in files.items() if name != "release.json"
    }
    rows = export.spot_review.object_rows(files["verification.jsonl"])
    assert rows["v1-fixture"]["status"] == "spot_checked"
    assert rows["v1-unreviewed"]["status"] == "auto_verified"
    assert rows["v1-unreviewed"]["row_sha256"] == export.qlora.digest(data["training"]["v1-unreviewed"])
    assert all(row["judge_model"] == export.owner_intake.JUDGE_LABEL for row in rows.values())


@pytest.mark.parametrize("field,value", [
    ("judge_model_observed", "gpt-6"),
    ("response_kind", "fixture"),
    ("judge_model_reported", "Qwen/Qwen2.5-7B-Instruct"),
    ("critical", True),
    ("verification_status", "auto_verified"),
    ("response_sha256", "unbound"),
])
def test_rejects_improperly_attributed_row(tmp_path, session, field, value):
    _, payload, data = session
    payload_bytes = json_bytes(payload)
    receipt = tmp_path / "synthetic-review.json"
    receipt.write_bytes(payload_bytes)
    data["grades"]["v1-unreviewed"][field] = value
    with pytest.raises(ValueError, match="independent grade"):
        export.prepare(tmp_path, tmp_path, owner_export=receipt, owner_sha256=sha256(payload_bytes).hexdigest())


@pytest.mark.parametrize("tamper", [
    lambda x: x.update(bundle_sha256="0" * 64),
    lambda x: x["entries"][0]["decision"].update(status="hold"),
    lambda x: x["entries"][0]["memberships"]["V1"].update(row_sha256="e" * 64),
    lambda x: x.update(entries=[]),
])
def test_rejects_owner_receipt_without_complete_bound_approval(tmp_path, session, tamper):
    _, payload, _ = session
    tamper(payload)
    blob = json_bytes(payload)
    receipt = tmp_path / "synthetic-review.json"
    receipt.write_bytes(blob)
    with pytest.raises(ValueError):
        export.prepare(tmp_path, tmp_path, owner_export=receipt, owner_sha256=sha256(blob).hexdigest())


def test_rejects_mismatched_owner_receipt_hash(tmp_path, session):
    _, payload, _ = session
    receipt = tmp_path / "synthetic-review.json"
    receipt.write_bytes(json_bytes(payload))
    with pytest.raises(ValueError, match="digest mismatch"):
        export.prepare(tmp_path, tmp_path, owner_export=receipt, owner_sha256="0" * 64)


def test_rejects_output_without_an_owner_receipt(tmp_path, session):
    location = tmp_path / "unexpected"
    with pytest.raises(SystemExit):
        export.main(["--workspace", str(tmp_path), "--output", str(location)])
    assert not location.exists()


def test_published_sheet_must_keep_the_sample_and_case_bytes(tmp_path, session, monkeypatch):
    sheet, _, _ = session
    review = tmp_path / "index.html"
    _site_payload(review, sheet, monkeypatch)
    assert export._bound_review(review, sheet) == sheet
    changed = deepcopy(sheet["items"])
    changed[0]["membership"]["V1"]["row_sha256"] = "0" * 64
    _site_payload(review, _signed_sheet(changed, sheet["cohorts"]), monkeypatch)
    with pytest.raises(ValueError, match="V1"):
        export._bound_review(review, sheet)



def test_final_corpus_alignment_requires_pinned_cases_and_prior_grade_manifest():
    pin = "a" * 64
    prior = {"corpus_sha256": [pin, pin, pin], "cases_sha256": pin,
             "manifest_sha256": pin, "grade_summary_sha256": pin, "response_batch_sha256": pin}
    counts = dict.fromkeys((
        "byte_identical_judge_messages", "identical_source_evidence",
        "deterministic_clean", "matching_offline_grades_on_identical_inputs",
    ), 192)
    aligned = {"counts": counts, "changed_case_ids": [], "cases_sha256": pin,
               "prior_manifest_sha256": pin, "prior_summary_sha256": pin,
               "prior_response_batch_sha256": pin, "corpus_sha256": [export.LEGAL_SHA, pin, pin]}
    assert export._check_alignment("V1", prior, aligned) == [export.LEGAL_SHA, pin, pin]
    for fields in ({"changed_case_ids": ["v1-fixture"]}, {"prior_manifest_sha256": "b" * 64},
                   {"corpus_sha256": [pin, pin, pin]}, {"counts": {**counts, "deterministic_clean": 191}}):
        with pytest.raises(ValueError, match="aligned"):
            export._check_alignment("V1", prior, {**aligned, **fields})


def test_agent_export_is_consumable_by_the_kaggle_freezer(tmp_path, session):
    from VietLawAssist_Cloud_V2.training.v3 import kaggle_release
    from VietLawAssist_Cloud_V2.training.v3.dry_run import FakeChatTokenizer, SYSTEM
    from engine.tests.test_v3_kaggle_inputs import training_export

    _, payload, verified = session
    original = training_export(tmp_path / "synthetic-training")
    data = {name: (original / name).read_bytes() for name in ("train.jsonl", "validation.jsonl", "spans.jsonl")}
    rows = {key: row for name in ("train.jsonl", "validation.jsonl")
            for key, row in export.spot_review.object_rows(data[name]).items()}
    receipt_template = verified["grades"]["v1-fixture"]
    fixture = {**verified, "training": rows, "files": data,
               "grades": {key: dict(receipt_template) for key in rows}}
    chosen = next(iter(rows))
    owner_pin = sha256(json_bytes(payload)).hexdigest()
    package = export._release("V1", fixture, [chosen], owner_pin)
    directory = tmp_path / "agent-export"
    export.write_files(directory, package)
    tokenizer = FakeChatTokenizer()
    destination = tmp_path / "bundle.json.gz"
    pairs, _, digest = kaggle_release.freeze(
        directory, destination, tokenizer, system=SYSTEM, recipe=export.qlora.Recipe("V1", 23, "T4"),
        tokenizer_pin="1" * 64, split_pin=verified["evidence"]["split_sha256"],
    )
    frozen = kaggle_release.read_frozen(destination, digest, tokenizer.eos_token_id)
    assert pairs == frozen.pairs
    assert frozen.config["train"] == 160
    assert frozen.config["validation"] == 32
    assert frozen.verification == {
        "auto_verified": 191, "spot_checked": 1, "judge_models": [export.owner_intake.JUDGE_LABEL],
    }
    assert frozen.pins["verification"] == sha256(package["verification.jsonl"]).hexdigest()
