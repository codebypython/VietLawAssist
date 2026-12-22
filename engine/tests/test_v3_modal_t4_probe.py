"""Replay the Modal T4 C4 probe against the frozen V2 bundle using mock checkpoint bytes."""
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest
from VietLawAssist_Cloud_V2.training.v3 import kaggle_job as job
from VietLawAssist_Cloud_V2.training.v3.inputs import InputPairs, PairedRow, TASKS
from VietLawAssist_Cloud_V2.training.v3.masking import EncodedChat, IGNORE_INDEX
from VietLawAssist_Cloud_V2.training.v3.checkpoint import write_checkpoint

from research.v3.unified.modal_t4 import verify_modal_probe as check


RUN = "vla-modal-20261214203554"
LOCK = "7f3490763e65f4a829e0956a193a7a5fb45f97b15e8e16bf5b7d699d9a765fc6"
BUNDLE_PIN = "013900428bdf2b0205b7f4ca2b9f6ac48ca6981c63f0e19d643317341c6484a1"
SOURCE_PIN = "58d8acec16ab903c93297ceb31b7ff83256bd08498c4f1d3b685600ff5784e23"
JOB = dict(schema="vietlaw-modal-t4-job/1", run_id=RUN, phase="probe", arm="C4",
           bundle_sha256=BUNDLE_PIN, source_sha256=SOURCE_PIN, lock_sha256=LOCK,
           issued_unix=1770000000, deadline_unix=1770002700, limit_seconds=2700,
           owner_tag="abc123def4567890"*2, workspace="vietlawassist-research",
           environment="vla-v3-research", seed=3407)
STATE_MEMBERS = {"adapter_model.safetensors", "adapter_config.json", "state.safetensors", "state.json"}


def save(path, value):
    raw = job.canonical_json(value)
    path.write_bytes(raw)
    return job.qlora.sha256(raw).hexdigest()


@pytest.fixture(scope="module")
def frozen():
    rows = []
    for split, count in (("train", 56), ("validation", 8)):
        for task in TASKS:
            for index in range(count):
                name = f"{split}-{task}-{index}"
                prompt = 125 + index % 11
                response = (15,) * (10 + index % 7) + (job.QWEN_EOS_ID,)
                clean = EncodedChat((10,) * prompt + response, (IGNORE_INDEX,) * prompt + response,
                                    prompt, len(response))
                noisy = EncodedChat((11,) * 120 + clean.input_ids, (IGNORE_INDEX,) * 120 + clean.labels,
                                    prompt + 120, len(response))
                support = (("law", f"span-{index}"),)
                rows.append(PairedRow(name, name, task, split, clean, noisy, support, support,
                                      support + (("law", "distractor"),)))
    pairs = InputPairs(tuple(rows), ())
    recipe = job.qlora.Recipe("V2", 3407, "T4")
    config = job.registration.pair_config(pairs, recipe, job.QWEN_EOS_ID)
    pins = {key: "1" * 64 for key in ("verification", "split", "spans", "tokenizer",
                                     "system_prompt", "train", "validation")}
    return SimpleNamespace(recipe=recipe, config=config, pins=pins, pairs=pairs, sha256=BUNDLE_PIN,
                           verification={"spot_checked": 102})


@pytest.fixture
def profile(tmp_path, frozen, monkeypatch):
    value = dict(source_sha256=SOURCE_PIN, bundle_sha256=BUNDLE_PIN, tokens_per_second=150, setup_seconds=180, arms={})
    for arm in ("C3", "C4"):
        ordered = job.qlora.partition(frozen.pairs, arm, job.QWEN_EOS_ID).train
        plan = job.qlora.schedule(len(ordered), frozen.recipe)
        value["arms"][arm] = dict(step_tokens=[sum(len(ordered[i].input_ids) for i in step.indices) for step in plan],
                                  validation_seconds=50)
    path = tmp_path / "profile.json"
    monkeypatch.setattr(check, "PROFILE_PIN", save(path, value))
    return path


@pytest.fixture()
def replay(tmp_path, frozen, monkeypatch):
    bundle = tmp_path / "bundle.zip"
    bundle.write_bytes(b"fixture".ljust(482896))
    monkeypatch.setattr(job.release, "read_frozen", lambda *args: frozen)

    probe_root = tmp_path / "result"
    probe_root.mkdir()
    metadata_path = tmp_path / "job.json"
    job_sha = save(metadata_path, JOB)
    data = job.qlora.partition(frozen.pairs, "C4", job.QWEN_EOS_ID)
    plan = job.qlora.schedule(len(data.train), frozen.recipe)
    longest_input = max(range(len(data.train)), key=lambda i: len(data.train[i].input_ids))
    longest_target = max(range(len(data.train)), key=lambda i: data.train[i].supervised_tokens)
    first = tuple(dict.fromkeys((longest_input, longest_target, *plan[0].indices)))[:len(plan[0].indices)]

    def stats(indices, seconds):
        tokens = sum(len(data.train[i].input_ids) for i in indices)
        return {
            "tokens": tokens,
            "target_tokens": sum(data.train[i].supervised_tokens for i in indices),
            "gradient_norm": 0.9, "mean_nll": 1.32, "learning_rate": 0.0004,
            "group_norms": {name: 0.31 for name in job.qlora.TARGETS},
            "seconds": seconds, "tokens_per_second": tokens / seconds,
            "vram_peak_bytes": 10 * 2**30, "vram_reserved_bytes": 11 * 2**30,
        }

    identities = job.identities(frozen, run_id=RUN, budget_sha256=job_sha)
    initial = stats(first, 32)
    persistent_stats = {key: item for key, item in initial.items() if key not in {
        "seconds", "tokens_per_second", "vram_peak_bytes", "vram_reserved_bytes",
    }}
    state = {
        "cursor": 1,
        "inputs": job.qlora.digest({"probe_only": True, "inputs": data.inputs_pin, "indices": first}),
        "evaluations": [{"step": 1, "mean_nll": 1.39}],
        "updates": [{"step": 1, "epoch": 1, **persistent_stats}],
    }
    files = {name: b"mock checkpoint" for name in STATE_MEMBERS}
    files["state.json"] = job.canonical_json(encode_state(state))
    _, checkpoint_sha = write_checkpoint(
        probe_root, identities["C4"], step=1, epoch=1,
        state_files=files,
    )
    report = {**{k: JOB[k] for k in ("run_id", "arm", "phase", "bundle_sha256", "source_sha256",
                                     "lock_sha256", "owner_tag", "workspace", "environment", "seed")},
              "schema": "vietlaw-modal-t4-probe/1", "job_sha256": job_sha, "provider": "modal",
              "gpu_probe": True, "update": initial, "resumed_update": stats(plan[1].indices, 37),
              "smoke_nll": 1.39, "checkpoint_sha256": checkpoint_sha, "resume_verified": True,
              "eligible_for_comparison": False, "max_train_tokens": len(data.train[longest_input].input_ids),
              "max_validation_tokens": max(len(row.input_ids) for row in data.validation),
              "device": "Tesla T4", "cuda": "12.4", "visible_devices": 1, "vram_mib": 15360,
              "runner_seconds": 135.7, "base_verify_seconds": 59.8, "elapsed_seconds": 196.9,
              "started_unix": 1770000010, "finished_unix": 1770000207}
    probe_sha = save(probe_root / "gpu-probe.json", report)
    args = dict(result=probe_root, metadata_path=metadata_path, job_sha=job_sha, probe_sha=probe_sha,
                bundle=bundle)
    return args, report


def encode_state(value):
    if type(value) is dict:
        return ["dict", [[key, encode_state(item)] for key, item in value.items()]]
    if type(value) is list:
        return ["list", [encode_state(item) for item in value]]
    return ["scalar", value]


def verify(replay, *, repin=False):
    args, probe = replay
    args = args.copy()
    if repin:
        args["probe_sha"] = save(args["result"] / "gpu-probe.json", probe)
    return check.verify_probe(**args)


def test_verify_normal_probe(replay):
    facts = verify(replay)
    assert facts["verified_v2_modal_probe"] is True
    assert facts["acceptance_evidence"] is facts["training_completed"] is False
    assert facts["resume_verified"] is True
    assert len(facts["update_group_norms"][0]) == 7


@pytest.mark.parametrize("field,value", [
    ("job_sha256", "3"*64), ("run_id", "other"), ("owner_tag", "another"),
    ("workspace", "main"), ("phase", "train"), ("provider", "kaggle"),
    ("device", "NVIDIA L4"), ("cuda", "12.8"), ("visible_devices", 2), ("vram_mib", 24576),
    ("resume_verified", False), ("gpu_probe", False), ("eligible_for_comparison", True),
    ("max_train_tokens", 1), ("smoke_nll", -1), ("runner_seconds", 60),
    ("finished_unix", 1770002711), ("finished_unix", 1770000225),
])
def test_verify_rejects_foreign_scope_device_resume_and_timing(replay, field, value):
    replay[1][field] = value
    with pytest.raises(ValueError):
        verify(replay, repin=True)


@pytest.mark.parametrize("field,value", [
    ("group_norms", {}), ("vram_reserved_bytes", 2**40), ("tokens_per_second", 1000),
    ("target_tokens", 1), ("seconds", 0),
])
def test_verify_rejects_malformed_update(replay, field, value):
    replay[1]["update"][field] = value
    with pytest.raises(ValueError):
        verify(replay, repin=True)


def test_verify_requires_registered_job_and_external_proof_hash(replay):
    args, report = replay
    report["smoke_nll"] = 1.01
    save(args["result"] / "gpu-probe.json", report)
    with pytest.raises(ValueError, match="SHA-256"):
        verify(replay)
    save(args["metadata_path"], {**JOB, "issued_unix": 1770000010})
    with pytest.raises(ValueError, match="SHA-256"):
        verify(replay)


def test_verify_accepts_runner_reservation_with_startup_headroom(replay):
    args, proof = replay
    metadata = {**JOB, "deadline_unix": JOB["deadline_unix"] + 30}
    args["job_sha"] = save(args["metadata_path"], metadata)
    check.verify_job(metadata)
    proof["finished_unix"] = metadata["deadline_unix"] + 1
    proof["job_sha256"] = args["job_sha"]
    with pytest.raises(ValueError, match="window"):
        verify(replay, repin=True)


def test_verify_detects_changed_checkpoint(replay):
    replay[0]["result"].joinpath("step-000001", "state.json").write_bytes(b"wrong")
    with pytest.raises(ValueError):
        verify(replay)


@pytest.mark.parametrize("changed", ["state_inputs", "loss", "gradient"])
def test_verify_links_checkpoint_state_to_probe_metrics(replay, frozen, changed):
    args, proof = replay
    if changed == "loss":
        proof["smoke_nll"] *= 2
    elif changed == "gradient":
        proof["update"]["gradient_norm"] *= 2
    else:
        root = args["result"]
        directory = root / "step-000001"
        encoded = json.loads((directory / "state.json").read_bytes())
        encoded[1][1][1][1] = "c" * 64
        contents = {name: (directory / name).read_bytes() for name in STATE_MEMBERS}
        contents["state.json"] = job.canonical_json(encoded)
        directory.rename(root.parent / "old-step")
        identities = job.identities(frozen, run_id=RUN, budget_sha256=args["job_sha"])
        _, proof["checkpoint_sha256"] = write_checkpoint(root, identities["C4"], step=1, epoch=1,
                                                         state_files=contents)
    with pytest.raises(ValueError, match="checkpoint state"):
        verify(replay, repin=True)


def test_verify_rejects_links_and_extras(replay):
    replay[0]["result"].joinpath("step-000002").mkdir()
    with pytest.raises(ValueError):
        verify(replay)


def test_estimator_preserves_pair_and_budget(replay, frozen, profile):
    report = verify(replay)
    estimate = check.estimate(report, frozen, profile, provider_limit=7200, available_usd=Decimal("10"))
    assert estimate["admissible"] is True
    assert estimate["reference_tokens_per_second"] <= min(report["update_rate"])
    assert estimate["arms"]["C3"]["validation_steps"] == [28, 56, 84, 112]
    assert estimate["arms"]["C4"]["updates"] == 112
    assert estimate["arms"]["C4"]["estimated_seconds"] > estimate["arms"]["C3"]["estimated_seconds"]
    assert estimate["combined_estimated_usd"] == str(sum(
        Decimal(arm["estimated_usd"]) for arm in estimate["arms"].values()))
    assert check.estimate(report, frozen, profile, provider_limit=1800, available_usd=Decimal("10"))["admissible"] is False
    assert check.estimate(report, frozen, profile, provider_limit=7200, available_usd=Decimal("0.10"))["admissible"] is False
    assert check.estimate(report, frozen, profile, provider_limit=7200)["admissible"] is None


def test_estimator_checks_profile_external_pin(replay, frozen, profile, tmp_path):
    corrupted = tmp_path / "corrupted.json"
    corrupted.write_bytes(profile.read_bytes() + b" ")
    with pytest.raises(ValueError, match="SHA-256"):
        check.estimate(verify(replay), frozen, corrupted, provider_limit=7200)


def test_cli_keeps_output_immutable(replay, profile, tmp_path, capsys):
    args, _ = replay
    output = tmp_path / "verified.json"
    argv = ["--bundle", str(args["bundle"]), "--result", str(args["result"]), "--job", str(args["metadata_path"]),
            "--job-sha", args["job_sha"], "--probe-sha", args["probe_sha"], "--timing-profile", str(profile),
            "--out", str(output), "--available-usd", "8"]
    check.main(argv)
    checksum = capsys.readouterr().out.strip()
    assert job.qlora.sha256(output.read_bytes()).hexdigest() == checksum
    with pytest.raises(SystemExit) as error:
        check.main(argv)
    assert error.value.code == 2
