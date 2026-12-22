"""Only synthetic tokens and identities. No model or cloud client is used."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import tempfile
import pytest

from VietLawAssist_Cloud_V2.training.v3 import qlora as q, registration as reg, scale_study as scale
from VietLawAssist_Cloud_V2.training.v3.dry_run import synthetic_identity, FakeChatTokenizer, SYSTEM
from VietLawAssist_Cloud_V2.training.v3.inputs import TASKS, paired_inputs
from VietLawAssist_Cloud_V2.training.v3.paired_cpu import rehearsal_rows


@pytest.fixture(scope="module")
def example():
    raw, spans = rehearsal_rows()
    tok = FakeChatTokenizer()
    pairs = paired_inputs(raw, spans.__getitem__, tok, system=SYSTEM, seed=3407)
    rows, small, extra = [], [], []
    for row in pairs.rows:
        train = row.split == "train"
        n = scale.LARGE[row.task] if train else 8
        for i in range(n):
            key = f"{row.row_id}-{i}"
            rows.append(replace(row, row_id=key, family=f"fam-{key}"))
            if train and i < scale.SMALL[row.task]:
                small.append(key)
                if i < 2 * scale.LARGE[row.task] - 4 * scale.SMALL[row.task]:
                    extra.append(key)
    return scale.Study(replace(pairs, rows=tuple(rows)), tuple(small), tuple(extra),
                       q.Recipe("V2", 3407, "L4"), tok.eos_token_id)


def identities(study, size):
    config = scale.pair_config(study, size)
    return {arm: {**synthetic_identity(arm), "run_id": f"scale-{size}-{arm}",
                  "arm": arm, "model_revision": q.REVISION, "seed": 3407,
                  "config_sha256": q.digest(config)} for arm in ("C3", "C4")}


def test_identical_budget_and_independent_legacy(example):
    for size in (448, 1000):
        config, batches, plan = scale.prepare(example, size)
        assert config["train"] == size and len(plan) == config["updates"] == 250
        assert config["boundaries"] == [63, 125, 188, 250]
        assert [s.step for s in plan if s.validate] == config["boundaries"]
        assert all(len(set(s.indices)) == 8 for s in plan)
        assert batches["C3"].validation == batches["C4"].validation
        counts = Counter(i for s in plan for i in s.indices)
        assert len(counts) == size
        assert Counter(counts.values()) == ({4: 240, 5: 208} if size == 448 else {2: 1000})
        assert config["study_sha256"] == scale.pair_config(example, 1448 - size)["study_sha256"]
        assert config["exposures"] == {k: 2*v for k, v in scale.LARGE.items()}
        assert config["schedule"] == q.digest([q.asdict(s) for s in plan])
    with pytest.raises(ValueError):
        reg.pair_config(example.pairs, example.recipe, example.eos_id)
    assert len(q.schedule(448, example.recipe)) == 112


def test_reject_split_or_repeat_drift(example):
    a, b, *rest = example.pairs.rows
    for bad in (
        replace(example, nested=example.nested[:-1]),
        replace(example, extra=example.extra[:-1]+example.extra[:1]),
        replace(example, extra=("invented", *example.extra[1:])),
        replace(example, extra=(example.nested[-1], *example.extra[1:])),
        replace(example, pairs=replace(example.pairs, rows=(a, replace(b, family=a.family), *rest))),
        replace(example, pairs=replace(example.pairs, rows=(a, replace(b, task="bad"), *rest))),
    ):
        with pytest.raises(ValueError):
            scale.pair_config(bad, 448)
    with pytest.raises(ValueError):
        scale.pair_config(example, 512)


def test_schedule_validates_before_any_update(example):
    with tempfile.TemporaryDirectory() as path:
        cfg, batches, plan = scale.prepare(example, 448)
        ids = identities(example, 448)
        data = batches["C3"]
        bad = (replace(plan[0], indices=plan[1].indices), *plan[1:])
        with patch.object(q, "_update") as step:
            for tr, schedule, identity, extra in [
                (data.train, bad, ids["C3"], {"study": example}),
                (data.train, plan, ids["C3"], {}),
                (data.train, plan, dict(ids["C3"], config_sha256="a"*64), {"study": example}),
                (batches["C4"].train, plan, ids["C3"], {"study": example}),
                (data.train, plan, dict(ids["C3"], seed=3408), {"study": example}),
            ]:
                with pytest.raises(ValueError):
                    q.fit(None, tr, data.validation, schedule, identity, Path(path), lambda: True, **extra)
            step.assert_not_called()


def test_normal_lease_and_pin_checks_before_load(example):
    ids = identities(example, 448)
    pin = reg.registration_pin(ids)
    with tempfile.TemporaryDirectory() as path, patch.object(q, "load_fresh") as load:
        kw = dict(study=example, size=448, arm="C3", identities=ids, expected_pin=pin,
                  authorize=lambda p, a: (p, a) == (pin, "C3"), root=Path(path), base=Path(path))
        for edit in [dict(expected_pin="0"*64), dict(size=1000), dict(authorize=lambda p, a: False)]:
            with pytest.raises((PermissionError, ValueError)):
                scale.run_arm(**{**kw, **edit})
        load.assert_not_called()
        with patch.object(q, "fit", return_value={
            "validation": [{"step": 125, "mean_nll": 2., "manifest_sha256": "0"*64}],
            "training": [{}]*125, "early_stop": True}) as fit:
            result = scale.run_arm(**kw)
            assert load.call_args.args[2] == 250
            assert fit.call_args.kwargs["study"] is example
            assert not result["full_budget"] and result["completed_steps"] == 125


def test_fixed_budget_resume_after_flat_losses(example, tmp_path):
    """The study completes after a plateau, even across an interrupted attempt."""
    from types import SimpleNamespace
    config, batches, plan = scale.prepare(example, 448)
    assert not config["early_stopping"]
    data = batches["C4"]
    identity = identities(example, 448)["C4"]
    engine = SimpleNamespace(dtype="cpu-test", device="cpu", active={})
    metrics = [{"step": n, "mean_nll": 2., "manifest_sha256": "b"*64} for n in (63, 125, 188)]
    updates = [{"step": n} for n in range(1, 189)]
    with (patch.object(q, "_resume", return_value=(188, metrics, updates)),
          patch.object(q, "_update", return_value={"loss": 1.}) as update,
          patch.object(q, "_validate", return_value=2.),
          patch.object(q, "_save", return_value=(None, "d"*64))):
        result = q.fit(engine, data.train, data.validation, plan, identity, tmp_path,
                       lambda: True, resume=("test", "b"*64), study=example)
    assert update.call_count == 62
    assert not result["early_stop"]
    assert result["best"]["step"] == 63
    assert result["last"]["step"] == len(result["training"]) == 250
    assert q.selection([2., 2., 2.])[1]  # historical policy is unchanged


def test_mismatched_supervision_refused(example):
    outer = next(row for row in example.pairs.rows
                 if row.split == "train" and row.row_id not in example.nested)
    def extend(encoded):
        # Insert a supervised content token before the final EOS in both arms.
        pos = encoded.prompt_tokens + encoded.supervised_tokens - 1
        token = encoded.target_ids[0]
        def longer(seq):
            return seq[:pos] + (token,) + seq[pos:]
        return replace(encoded, input_ids=longer(encoded.input_ids), labels=longer(encoded.labels),
                       supervised_tokens=encoded.supervised_tokens + 1)
    updated = replace(outer, c3=extend(outer.c3), c4=extend(outer.c4))
    pairs = replace(example.pairs, rows=tuple(updated if r is outer else r for r in example.pairs.rows))
    with pytest.raises(ValueError, match="unmatched token budgets"):
        scale.prepare(replace(example, pairs=pairs), 448)
