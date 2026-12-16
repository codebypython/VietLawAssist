"""Plan.3 offline checks for the paired Kaggle release."""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest

from VietLawAssist_Cloud_V2.training.v3 import kaggle_release as release
from VietLawAssist_Cloud_V2.training.v3 import kaggle_job as job
from VietLawAssist_Cloud_V2.training.v3 import qlora
from VietLawAssist_Cloud_V2.training.v3.checkpoint import canonical_json, write_checkpoint
from VietLawAssist_Cloud_V2.training.v3.dry_run import FakeChatTokenizer, SYSTEM, synthetic_identity
from VietLawAssist_Cloud_V2.training.v3.inputs import TASKS


def training_export(root, change=None):
    root.mkdir()
    evidence = "Tư liệu chính"
    distractor = "Đoạn gây nhiễu đã kiểm"
    spans = [
        {"source_id": "BLDS2015", "span": "a1", "text": evidence},
        {"source_id": "BLDS2015", "span": "a2", "text": distractor},
    ]
    context = [
        {"source_id": s["source_id"], "span": s["span"], "role": role,
         "text_sha256": sha256(s["text"].encode("utf-8")).hexdigest()}
        for s, role in zip(spans, ("support", "distractor"))
    ]
    rows = []
    for split, count in (("train", 20), ("validation", 4)):
        for task in TASKS:
            for i in range(count):
                key = f"{split}-{task}-{i}"
                rows.append({
                    "id": key, "family_id": key, "source_group": key, "task": task, "split": split,
                    "question": f"Đề bài {key}", "as_of": "2018-01-01",
                    "answer": "Áp dụng căn cứ chính cho đề bài.", "context": deepcopy(context),
                })
    verification = [
        {"id": row["id"], "row_sha256": qlora.digest(row), "deterministic_pass": True,
         "judge_pass": True, "judge_model": "gpt-5", "status": "auto_verified"}
        for row in rows
    ]
    if change:
        change(rows, verification, spans)
    for name, source in (
        ("train", [row for row in rows if row["split"] not in {"validation"}]),
        ("validation", [row for row in rows if row["split"] == "validation"]),
        ("spans", spans), ("verification", verification),
    ):
        (root / f"{name}.jsonl").write_bytes(b"".join(canonical_json(row) for row in source))
    return root


@pytest.fixture
def tokenizer():
    return FakeChatTokenizer()


def test_release_roundtrip_preserves_paired_arms_and_supervision(tmp_path, tokenizer):
    directory = training_export(tmp_path / "export")
    assert release.prepare(directory, tokenizer, system=SYSTEM, recipe=qlora.Recipe("V1", 23, "T4"))[1]["contrast_rows"] == 160
    pairs, recipe, proof = release.freeze(
        directory, tmp_path / "bundle.json.gz", tokenizer, system=SYSTEM,
        recipe=qlora.Recipe("V1", 23, "T4"), tokenizer_pin="1" * 64, split_pin="2" * 64,
    )
    loaded = release.read_frozen(tmp_path / "bundle.json.gz", proof, tokenizer.eos_token_id)
    assert loaded.pairs == pairs and loaded.recipe == recipe
    assert loaded.config["train"] == 160 and loaded.config["validation"] == 32
    assert loaded.config["inputs"]["C3"] != loaded.config["inputs"]["C4"]
    assert qlora.partition(loaded.pairs, "C3", tokenizer.eos_token_id).validation == qlora.partition(
        loaded.pairs, "C4", tokenizer.eos_token_id).validation
    assert all(x == -100 for x in loaded.pairs.rows[0].c4.labels[:loaded.pairs.rows[0].c4.prompt_tokens])
    with pytest.raises(ValueError, match="digest"):
        release.read_frozen(tmp_path / "bundle.json.gz", "0" * 64, tokenizer.eos_token_id)


@pytest.mark.parametrize(("change", "message"), [
    (lambda rows, v, s: rows[0].update(answer="Bị thay đổi"), "verification"),
    (lambda rows, v, s: v[0].update(judge_model="Qwen/Qwen2.5-7B-Instruct"), "judge"),
    (lambda rows, v, s: v[0].update(deterministic_pass=False), "verification"),
    (lambda rows, v, s: rows[0].update(split="test"), "split"),
    (lambda rows, v, s: s[0].update(text="Khác"), "digest"),
    (lambda rows, v, s: v[0].update(status="human_verified"), "verification"),
])
def test_reject_unverified_or_mixed_data(tmp_path, tokenizer, change, message):
    directory = training_export(tmp_path / "export", change)
    with pytest.raises(ValueError, match=message):
        release.prepare(directory, tokenizer, system=SYSTEM, recipe=qlora.Recipe("V1", 23, "T4"))


def test_observed_budget_reserves_both_arms_and_has_a_deadline():
    budget = {
        "plan": "3.0-plan.3", "provider": "kaggle-free", "evidence_sha256": "d" * 64,
        "bundle_sha256": "b" * 64, "issued_at": 1_000, "launch_before": 1_600,
        "weekly_quota_seconds": 7_200, "used_seconds": 1_000, "other_reserved_seconds": 100,
        "arm_seconds": {"C3": 2_000, "C4": 2_000}, "preflight_seconds": 60,
    }
    approved = job.validate_budget(budget, bundle_sha256="b" * 64, now=1_100)
    assert approved["arm_seconds"]["C4"] == 2_000
    remaining = {**budget, "arm_seconds": {"C3": 0, "C4": 2000}, "preflight_seconds": 0}
    assert job.validate_budget(remaining, bundle_sha256="b" * 64, now=1_100)["arm_seconds"]["C3"] == 0
    with pytest.raises(ValueError, match="80%"):
        job.validate_budget({**budget, "used_seconds": 2_000}, bundle_sha256="b" * 64, now=1_100)
    with pytest.raises(ValueError, match="expired"):
        job.validate_budget(budget, bundle_sha256="b" * 64, now=1_600)


def test_resume_scans_both_roots_checks_arm_run_and_hash(tmp_path):
    readonly, scratch = tmp_path / "input", tmp_path / "working"
    readonly.mkdir()
    scratch.mkdir()
    correct = synthetic_identity("C3")
    wrong = synthetic_identity("C4")
    a, b = readonly / "notebook-v1", scratch / "unrelated"
    a.mkdir()
    b.mkdir()
    checkpoint, pin = write_checkpoint(a, correct, step=4, epoch=1, state_files={"adapter_config.json": b"{}"})
    write_checkpoint(b, wrong, step=4, epoch=1, state_files={"adapter_config.json": b"{}"})
    assert job.find_resume((scratch, readonly), correct, pin) == (checkpoint, pin)
    (checkpoint / "adapter_config.json").write_bytes(b'{"changed":true}')
    with pytest.raises(ValueError, match="digest mismatch"):
        job.find_resume((scratch, readonly), correct, pin)


def test_hashed_base_download_does_not_keep_bad_or_partial_files(tmp_path, monkeypatch):
    content = b"public synthetic safetensors"
    pin = sha256(content).hexdigest()
    monkeypatch.setattr(qlora, "BASE_FILES", {"weights": (len(content), pin)})
    base = tmp_path / "base"
    requested = []

    def fetch(url, **options):
        requested.append((url, options))
        return BytesIO(content)

    monkeypatch.setattr(job, "urlopen", fetch)
    job.download_base(base, lambda: True)
    job.download_base(base, lambda: True)
    assert len(requested) == 1 and qlora.REVISION in requested[0][0]
    assert qlora.verify_base(base) == qlora.digest(qlora.BASE_FILES)

    other = tmp_path / "invalid"
    monkeypatch.setattr(job, "urlopen", lambda *args, **kwargs: BytesIO(content[:-1]))
    with pytest.raises(ValueError, match="download did not match"):
        job.download_base(other, lambda: True)
    assert not list(other.iterdir())
    assert set(child.name for child in tmp_path.iterdir()) == {"base", "invalid"}


def test_arm_side_verifies_fresh_quota_on_resume(tmp_path, tokenizer, monkeypatch):
    bundle = tmp_path / "bundle.json.gz"
    _, _, digest = release.freeze(
        training_export(tmp_path / "export"), bundle, tokenizer, system=SYSTEM,
        recipe=qlora.Recipe("V1", 23, "T4"), tokenizer_pin="1" * 64, split_pin="2" * 64,
    )
    frozen = release.read_frozen(bundle, digest, tokenizer.eos_token_id)
    frozen.verification["spot_checked"] = 30
    evidence = {
        "plan": release.PLAN, "provider": "kaggle-free", "evidence_sha256": "b" * 64,
        "bundle_sha256": digest, "issued_at": 1_000, "launch_before": 1_725,
        "weekly_quota_seconds": 80_000, "used_seconds": 500, "other_reserved_seconds": 0,
        "arm_seconds": {"C3": 7_200, "C4": 8_200}, "preflight_seconds": 600,
    }
    quota = tmp_path / "quota.json"
    quota.write_bytes(canonical_json(evidence))
    current = sha256(quota.read_bytes()).hexdigest()
    original = "5" * 64
    resume = "6" * 64
    candidate = tmp_path / "step-000010"
    args = SimpleNamespace(
        bundle=bundle, bundle_sha=digest, quota_receipt=quota, arm="C4",
        quota_receipt_sha=current, source_sha=job.source_pin(), run_id="release",
        probe=False, resume_sha=resume, original_quota_sha=original,
    )
    monkeypatch.setattr(job.sys, "platform", "linux")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(job.time, "time", lambda: 1_050)
    monkeypatch.setattr(release, "read_frozen", lambda *args: frozen)
    identities = []

    def recover(roots, identity, expected):
        identities.append(identity)
        return candidate, expected

    monkeypatch.setattr(job, "find_resume", recover)
    assert job._run_scope(args)[-1] == (candidate, resume)
    assert identities[0]["budget_receipt"] == original and identities[0]["run_id"] == "release-C4"
    args.original_quota_sha = None
    with pytest.raises(ValueError, match="original quota"):
        job._run_scope(args)
    args.probe = True
    with pytest.raises(ValueError, match="probe cannot resume"):
        job._run_scope(args)


def test_release_requires_conversation_receipt_and_pins_its_history(tmp_path, tokenizer):
    recipe = qlora.Recipe("V1", 23, "T4")

    def attach(rows, proofs, spans, *, verified=None, mutate=False):
        index = next(i for i, row in enumerate(rows) if row["task"] == "FREE_CHAT")
        row = rows[index]
        row["messages"] = [
            {"role": "user", "content": "Dữ kiện ở lượt một."},
            {"role": "assistant", "content": "Phản hồi ở lượt một."},
            {"role": "user", "content": row["question"]},
            {"role": "assistant", "content": row["answer"]},
        ]
        if verified is not None:
            proofs[index]["conversation_verified"] = verified
        proofs[index]["row_sha256"] = qlora.digest(row)
        if mutate:
            row["messages"][0]["content"] += " Đổi dữ kiện."

    for suffix, verified in (("absent", None), ("false", False), ("integer", 1)):
        directory = training_export(
            tmp_path / suffix, lambda *args: attach(*args, verified=verified),
        )
        with pytest.raises(ValueError, match="conversation"):
            release.prepare(directory, tokenizer, system=SYSTEM, recipe=recipe)

    drift = training_export(tmp_path / "drift", lambda *args: attach(*args, verified=True, mutate=True))
    with pytest.raises(ValueError, match="verification"):
        release.prepare(drift, tokenizer, system=SYSTEM, recipe=recipe)

    reviewed = training_export(tmp_path / "reviewed", lambda *args: attach(*args, verified=True))
    output = tmp_path / "dialogue.json.gz"
    pairs, _, proof = release.freeze(
        reviewed, output, tokenizer, system=SYSTEM, recipe=recipe,
        tokenizer_pin="1" * 64, split_pin="2" * 64,
    )
    frozen = release.read_frozen(output, proof, tokenizer.eos_token_id)
    assert frozen.pairs == pairs
    row = next(row for row in frozen.pairs.rows if row.row_id == "train-FREE_CHAT-0")
    for arm in (row.c3, row.c4):
        prefix = arm.input_ids[:arm.prompt_tokens]
        assert prefix.count(tokenizer.eos_token_id) == 4
        assert arm.labels[:arm.prompt_tokens] == (-100,) * arm.prompt_tokens
        assert arm.target_ids.count(tokenizer.eos_token_id) == 1
    assert row.c3.target_ids == row.c4.target_ids
