"""Exercise the scale handoff with synthetic inputs, never a cloud allocation."""
from copy import deepcopy
from dataclasses import replace
import gzip
from hashlib import sha256
import json
from unittest.mock import Mock

import pytest

from VietLawAssist_Cloud_V2.training.v3 import qlora as q, scale_release as release, scale_study as sc
from VietLawAssist_Cloud_V2.training.v3.dry_run import FakeChatTokenizer, SYSTEM
from VietLawAssist_Cloud_V2.training.v3.paired_cpu import rehearsal_rows
from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs
from VietLawAssist_Cloud_V2.training.v3.checkpoint import canonical_json


@pytest.fixture(scope="module")
def study():
    raw, spans = rehearsal_rows()
    tok = FakeChatTokenizer()
    pairs = paired_inputs(raw, spans.__getitem__, tok, system=SYSTEM, seed=3407)
    rows, inner, repeats = [], [], []
    for row in pairs.rows:
        is_train = row.split == "train"
        for i in range(sc.LARGE[row.task] if is_train else 8):
            key = f"{row.row_id}-{i}"
            rows.append(replace(row, row_id=key, family=f"family-{key}"))
            if is_train and i < sc.SMALL[row.task]:
                inner.append(key)
                if i < 2 * sc.LARGE[row.task] - 4 * sc.SMALL[row.task]:
                    repeats.append(key)
    return sc.Study(replace(pairs, rows=tuple(rows)), tuple(inner), tuple(repeats),
                    q.Recipe("V2", 3407, "T4"), tok.eos_token_id)


@pytest.fixture(scope="module")
def forms(study):
    metadata = {
        row.row_id: {"source_group": f"group-{row.row_id}", "history_turns": 0,
                     "qa_sha256": q.digest([row.row_id, "synthetic"]),
                     "rubric_sha256": q.digest([row.row_id, "rubric"])}
        for row in study.pairs.rows
    }
    metadata[study.nested[0]]["history_turns"] = 2
    manifest = release.inventory(study, metadata, tokenizer_pin="2"*64, system=SYSTEM)
    records = [
        {"id": k, "row_sha256": q.digest(v), "deterministic_pass": True, "judge_pass": True,
         "status": "spot_checked" if i < 160 else "auto_verified", "judge_model": "fixture-independent",
         "conversation_verified": bool(v["history_turns"]), "review_sha256": q.digest(["review", k])}
        for i, (k, v) in enumerate(manifest["rows"].items())
    ]
    clearance = {
        "inventory_sha256": q.digest(manifest), "source_groups_verified": True,
        "covered_reference_counts": {"T80": 80, "S32": 32, "complex100": 100},
        "same_family_semantic_review_complete": True, "candidate_quarantine_ids": [],
        "custodian_receipt_sha256": "a"*64, "materials_review_sha256": "b"*64,
        "open_overlap_sha256": "c"*64, "train_allowed": True,
    }
    return metadata, manifest, records, clearance


def freeze(path, study, forms, *, authorize=lambda pin: True, expected=None):
    metadata, manifest, records, clearance = forms
    pin = q.digest([manifest, records, clearance])
    return release.freeze(path, study, metadata, tokenizer_pin="2"*64, system=SYSTEM,
                          reviews=records, clearance=clearance, expected_pin=expected or pin, authorize=authorize)


def test_only_verified_archive_reaches_scale_training(tmp_path, study, forms):
    path = tmp_path / "tokens.gz"
    authorization = Mock(return_value=True)
    seal = freeze(path, study, forms, authorize=authorization)
    pin = q.digest(list(forms[1:]))
    assert authorization.call_args.args == (pin,)
    assert seal == sha256(path.read_bytes()).hexdigest()
    assert b"fixture-independent" not in gzip.decompress(path.read_bytes())
    assert b"judge_model" not in gzip.decompress(path.read_bytes())
    loaded = release.load(path, seal, pin)
    assert loaded == study
    assert all(sc.pair_config(loaded, n) == sc.pair_config(study, n) for n in (448, 1000))
    with pytest.raises(FileExistsError):
        freeze(path, study, forms)
    with pytest.raises(ValueError):
        release.load(path, "8"*64, pin)
    with pytest.raises(ValueError):
        release.load(path, seal, "7"*64)


@pytest.mark.parametrize("bad", [
    "unapproved", "sealed_pending", "one_alert", "incomplete", "no_history_review", "self_judge",
    "not_reviewed", "stale_target", "wrong_groups", "missing_rubric", "stale_source", "duplicate_review",
    "missing_review", "stale_recipe", "not_deterministic", "admission_drift", "expired", "duplicate_receipt",
])
def test_reject_before_creating_output(tmp_path, study, forms, bad, monkeypatch):
    # Verify policy separately from the end-to-end token round trip.
    if bad not in ("stale_recipe", "wrong_groups", "missing_rubric"):
        monkeypatch.setattr(release, "inventory", lambda *a, **kw: forms[1])
    meta, doc, proofs, gate = deepcopy(forms)
    auth = Mock(return_value=True)
    args = {}
    if bad == "unapproved":
        gate["train_allowed"] = False
    elif bad == "sealed_pending":
        gate["same_family_semantic_review_complete"] = False
    elif bad == "one_alert":
        gate["candidate_quarantine_ids"] = [study.nested[0]]
    elif bad == "incomplete":
        gate["covered_reference_counts"]["complex100"] = 99
    elif bad == "no_history_review":
        next(x for x in proofs if x["conversation_verified"])["conversation_verified"] = False
    elif bad == "self_judge":
        proofs[0]["judge_model"] = "qwen2.5-7B-instruct-awq"
    elif bad == "not_reviewed":
        proofs[0]["status"] = "auto_verified"
    elif bad == "stale_target":
        proofs[0]["row_sha256"] = "a"*64
    elif bad == "wrong_groups":
        validation = next(k for k, v in doc["rows"].items() if v["split"] == "validation")
        meta[validation]["source_group"] = meta[study.nested[0]]["source_group"]
    elif bad == "missing_rubric":
        meta[study.nested[1]]["rubric_sha256"] = None
    elif bad == "stale_source":
        gate["inventory_sha256"] = "9"*64
    elif bad == "duplicate_review":
        proofs[1] = proofs[0]
    elif bad == "duplicate_receipt":
        proofs[1]["review_sha256"] = proofs[0]["review_sha256"]
    elif bad == "missing_review":
        proofs.pop()
    elif bad == "stale_recipe":
        study = replace(study, recipe=q.Recipe("V2", 3408, "T4"))
    elif bad == "not_deterministic":
        proofs[0]["deterministic_pass"] = 1
    elif bad == "admission_drift":
        args["expected"] = "8"*64
    elif bad == "expired":
        auth.return_value = False
    path = tmp_path / "rejected.gz"
    with pytest.raises(ValueError):
        freeze(path, study, (meta, doc, proofs, gate), authorize=auth, **args)
    assert not path.exists()
    if bad != "expired":
        auth.assert_not_called()


def test_structure_rechecked_even_with_rehashed_bytes(tmp_path, study, forms):
    path = tmp_path / "locked.gz"
    freeze(path, study, forms)
    raw = json.loads(gzip.decompress(path.read_bytes()))
    chat = raw["rows"][0]["c3"]
    assert chat["labels"][chat["prompt_tokens"]] != -100
    chat["labels"][chat["prompt_tokens"]] = -100
    path.write_bytes(gzip.compress(canonical_json(raw)))
    with pytest.raises(ValueError):
        release.load(path, sha256(path.read_bytes()).hexdigest(), q.digest(list(forms[1:])))


@pytest.mark.parametrize(("size", "arm"), [(448, "C3"), (1000, "C4")])
def test_worker_connects_the_released_cohort_to_the_real_schedule(tmp_path, study, forms, size, arm, monkeypatch):
    from VietLawAssist_Cloud_V2.training.v3 import registration, scale_job
    from VietLawAssist_Cloud_V2.training.v3.dry_run import synthetic_identity

    path = tmp_path / "tokens.gz"
    digest = freeze(path, study, forms)
    approval = q.digest(list(forms[1:]))
    config = sc.pair_config(study, size)
    identities = {
        key: {
            **synthetic_identity(key), "run_id": f"scale-{size}-{key}", "seed": study.recipe.seed,
            "model_revision": q.REVISION, "data_digest": digest, "manifest_sha256": approval,
            "config_sha256": q.digest(config), "budget_receipt": "4" * 64,
        }
        for key in ("C3", "C4")
    }
    scope = scale_job.Scope(digest, approval, registration.registration_pin(identities), size, arm, "mock")
    lease = scale_job.Lease(scope, "4" * 64, "T4", "modal", "mock-allocation", 1020, 1030, 0, 0)
    monkeypatch.setattr(scale_job.time, "time", lambda: 1000)
    monkeypatch.setattr(scale_job, "ensure_disk", Mock())

    fresh = Mock(return_value=object())
    monkeypatch.setattr(q, "load_fresh", fresh)

    def fit(engine, train, validation, plan, identity, output, authorize, *, study, resume):
        assert engine is fresh.return_value and authorize()
        assert identity == identities[arm] and len(train) == size and len(validation) == 64
        assert len(plan) == config["updates"] == 250
        sc.validate_fit(study, train, validation, plan, identity)
        return {
            "training": [{"step": step.step} for step in plan],
            "validation": [{"step": 63, "mean_nll": 0.5, "manifest_sha256": "5" * 64}],
        }

    monkeypatch.setattr(q, "fit", fit)
    result = scale_job.run_frozen_arm(
        scope=scope, release=path, identities=identities, current_lease=lambda _: lease,
        root=tmp_path / "attempt", base=tmp_path / "model",
    )
    fresh.assert_called_once()
    assert result["arm"] == arm and result["completed_steps"] == 250 and result["full_budget"]
