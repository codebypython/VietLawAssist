from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from research.v3.unified import owner_intake as intake


def _sheet():
    return {
        "schema": "vietlaw-owner-spot-review/1",
        "bundle_sha256": "a" * 64,
        "cohorts": {"V1": {"case_sha256": "b" * 64}},
        "items": [{
            "key": "c" * 64,
            "membership": {"V1": {"id": "v1-case", "packet_sha256": "d" * 64,
                                   "row_sha256": "e" * 64, "sampled": True}},
        }],
    }


def _owner_export(sheet):
    item, = sheet["items"]
    return {
        "schema": sheet["schema"],
        "bundle_sha256": sheet["bundle_sha256"],
        "cohorts": deepcopy(sheet["cohorts"]),
        "exported_at": "2026-12-14T10:32:59.003Z",
        "reviewer": "Kiên",
        "entries": [{
            "key": item["key"],
            "memberships": {"V1": {"id": "v1-case", "packet_sha256": "d" * 64,
                                   "row_sha256": "e" * 64}},
            "decision": {"status": "approve", "note": "Mẫu đã kiểm."},
        }],
        "totals": {"required": 1, "reviewed": 1},
        "resume_case_key": None,
    }


def test_owner_export_matches_every_bound_decision():
    sheet = _sheet()
    assert intake.verify_owner_export(_owner_export(sheet), sheet) == {"V1": ["v1-case"]}


@pytest.mark.parametrize("tamper", [
    lambda payload: payload.update(reviewer="Agent"),
    lambda payload: payload.update(entries=[]),
    lambda payload: payload["entries"].append(payload["entries"][0]),
    lambda payload: payload["entries"][0]["decision"].update(status="fix"),
    lambda payload: payload["entries"][0]["decision"].update(approved=True),
    lambda payload: payload["entries"][0]["memberships"]["V1"].update(row_sha256="f" * 64),
    lambda payload: payload["entries"][0]["memberships"].update(V2=payload["entries"][0]["memberships"]["V1"]),
    lambda payload: payload["totals"].update(reviewed=True),
    lambda payload: payload["cohorts"]["V1"].update(case_sha256="f" * 64),
    lambda payload: payload.update(bundle_sha256="0" * 64),
    lambda payload: payload.update(exported_at="daily"),
    lambda payload: payload.update(resume_case_key="unrelated"),
])
def test_owner_export_fails_closed_on_changes(tamper):
    sheet = _sheet()
    payload = _owner_export(sheet)
    tamper(payload)
    with pytest.raises(ValueError):
        intake.verify_owner_export(payload, sheet)


def test_signed_off_digest_cannot_be_silently_substituted(tmp_path):
    reviewed = tmp_path / "owner.json"
    blob = b'{"owner":"receipt"}'
    reviewed.write_bytes(blob)
    assert intake._locked(reviewed, sha256(blob).hexdigest()) == blob
    reviewed.write_bytes(blob + b" ")
    with pytest.raises(ValueError, match="digest mismatch"):
        intake._locked(reviewed, sha256(blob).hexdigest())


def test_judge_archive_allows_only_the_recorded_eol_normalization(tmp_path):
    source = tmp_path / "judge.py"
    source.write_bytes(b"pass\r\n\r\n")
    archived = tmp_path / "archive"
    archived.mkdir()
    original = archived / source.name
    original.write_bytes(b"pass\r\n\r\n")
    expected = sha256(original.read_bytes()).hexdigest()
    source.write_bytes(b"pass\n")
    intake._verify_archived_source(source, archived, expected)
    source.write_bytes(b"raise ValueError\n")
    with pytest.raises(ValueError, match="source differs"):
        intake._verify_archived_source(source, archived, expected)


@pytest.mark.parametrize("kind,model,invocation", [
    ("fixture", intake.JUDGE_LABEL, "/root/judge_v01"),
    ("independent_agent", "gpt-6.2-sol", "/root/judge_v01"),
    ("independent_agent", intake.JUDGE_LABEL, "/root/grader"),
    ("independent_agent", intake.JUDGE_LABEL, "/root/judge_v17"),
    ("independent_agent", intake.JUDGE_LABEL, "/root/judge_corrections"),
])
def test_refuses_false_or_missing_session_attribution(kind, model, invocation):
    with pytest.raises(ValueError, match="independent invocation"):
        intake._verify_attribution("V2", kind, model, invocation, corrected=False)


def test_independent_session_and_corresponding_correction_are_recognized():
    intake._verify_attribution("V1", "independent_agent", intake.JUDGE_LABEL,
                               "/root/judge_v15", corrected=False)
    intake._verify_attribution("D80", "independent_agent", intake.JUDGE_LABEL,
                               "/root/judge_corrections", corrected=True)


def test_no_receipt_path_does_not_need_tokenizer_or_mint_approvals(monkeypatch, tmp_path):
    sheet = _sheet()
    judge_report = {"owner_review": "pending"}
    monkeypatch.setattr(intake, "_verify_session", lambda home, repo: (sheet, judge_report))
    result = intake.preflight(tmp_path, tmp_path)
    assert result["owner_review_complete"] is False
    assert result["training_authorized"] is False
    assert result["acceptance_evidence"] is False
    assert result["reviewer_claim"] is None


def test_owner_file_and_explicit_separate_digest_are_paired(monkeypatch, tmp_path):
    def unexpected(*args):
        pytest.fail("Expensive checks should follow argument validation")

    monkeypatch.setattr(intake, "_verify_session", unexpected)
    with pytest.raises(ValueError, match="supplied together"):
        intake.preflight(tmp_path, tmp_path, owner_receipt=Path("owner.json"))