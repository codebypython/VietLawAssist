"""Bind the two offline input transforms and job identities before the first gradient.

The expected registration SHA and the live authorization callback must come from
the coordinator. No digest alone authorizes reading a release or starting a job.
This module consumes already checked pairs. It never reads a dataset or dev keys.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
import json
import math

from . import qlora as q
from .checkpoint import _assert_safe_directory, _is_digest, _validate_identity, canonical_json
from .inputs import TASKS

_ARMS = ("C3", "C4")
_PER_TASK = {"V1": (20, 4), "V2": (56, 8)}


def _config(pairs, recipe, eos_id):
    """Check plan.2 target sizes. Any amended split needs a new registration."""
    if not isinstance(recipe, q.Recipe):
        raise ValueError("unknown recipe")
    counts = Counter((row.split, row.task) for row in pairs.rows)
    expected = {(split, task): n for split, n in zip(("train", "validation"), _PER_TASK[recipe.version])
                for task in TASKS}
    if counts != expected:
        raise ValueError("unregistered split or task counts")
    ids, families = set(), {}
    distractors = Counter()
    contrast = 0
    for row in pairs.rows:
        if (not row.row_id or row.row_id in ids or not row.family
                or families.setdefault(row.family, row.split) != row.split):
            raise ValueError("duplicate sample or cross-split family")
        ids.add(row.row_id)
        if len(row.c4_selected) != len(set(row.c4_selected)) or len(row.support) != len(set(row.support)):
            raise ValueError("duplicate span")
        if row.split == "train":
            extra = len(row.c4_selected) - len(row.support)
            distractors[str(extra)] += 1
            if extra and row.c3.input_ids != row.c4.input_ids:
                contrast += 1
    batches = {arm: q.partition(pairs, arm, eos_id) for arm in _ARMS}
    clean, noisy = batches.values()
    if clean.validation != noisy.validation or clean.order_pin != noisy.order_pin:
        raise ValueError("inconsistent validation, order or response")
    if not contrast:
        raise ValueError("no retained train context contrast")
    plan = q.schedule(len(clean.train), recipe)
    config = {
        "format": 1, "recipe": asdict(recipe), "dtype": recipe.dtype, "alpha": recipe.alpha,
        "base": q.digest(q.BASE_FILES), "revision": q.REVISION, "eos_id": eos_id,
        "versions": dict(q.VERSIONS), "targets": list(q.TARGETS), "kernel": "sdpa",
        "quantization": "nf4_double", "optimizer": "paged_adamw_8bit", "lr": 1.e-4,
        "scheduler": "cosine", "warmup": .05, "clip": 1., "dropout": .05,
        "microbatch": 1, "accumulation": 8, "epochs": 2, "patience": 2, "min_delta": .001,
        "validation_policy": "clean", "shortlist": "lowest_two_nll_then_earliest",
        "train": len(clean.train), "validation": len(clean.validation), "order": clean.order_pin,
        "schedule": q.digest([asdict(s) for s in plan]), "updates": len(plan),
        "boundaries": [step.step for step in plan if step.validate],
        "inputs": {arm: data.inputs_pin for arm, data in batches.items()},
        "train_tokens": {arm: sum(len(x.input_ids) for x in data.train) for arm, data in batches.items()},
        "supervised_per_epoch": sum(x.supervised_tokens for x in clean.train),
        "validation_tokens": sum(len(x.input_ids) for x in clean.validation),
        "validation_supervised": sum(x.supervised_tokens for x in clean.validation),
        "distractor_counts": {str(k): distractors[str(k)] for k in range(3)},
        "contrast_rows": contrast,
    }
    return config, batches, plan


def pair_config(pairs, recipe, eos_id):
    """Generate a configuration for review and pinning, without saving sample content."""
    return _config(pairs, recipe, eos_id)[0]


def registration_pin(identities):
    """One pair, two distinct jobs. Budget receipts can be per job."""
    if not isinstance(identities, dict) or set(identities) != set(_ARMS):
        raise ValueError("expected two arm identities")
    common = []
    for arm in _ARMS:
        identity = identities[arm]
        _validate_identity(identity)
        if identity["arm"] != arm or identity["model_revision"] != q.REVISION:
            raise ValueError("unexpected arm or base")
        common.append({k: v for k, v in identity.items() if k not in ("arm", "run_id", "budget_receipt")})
    if (canonical_json(common[0]) != canonical_json(common[1])
            or identities["C3"]["run_id"] == identities["C4"]["run_id"]):
        raise ValueError("inconsistent paired registration")
    return q.digest(identities)


def shortlist(validation):
    """Restrict comparison on development data to at most two validation checkpoints."""
    if not validation:
        raise ValueError("missing evaluation")
    previous = 0
    for row in validation:
        step, loss = row.get("step"), row.get("mean_nll")
        if (type(step) is not int or step <= previous or type(loss) not in (int, float)
                or not math.isfinite(loss) or loss < 0 or not _is_digest(row.get("manifest_sha256"))):
            raise ValueError("invalid evaluation history")
        previous = step
    return sorted(validation, key=lambda row: (row["mean_nll"], row["step"]))[:2]


def run_arm(*, pairs, recipe, eos_id, arm, identities, expected_pin, authorize, root, base, resume=None):
    """Run in a fresh process. The coordinator checks the pair and arm on every heartbeat.

    Resume uses a verified checkpoint from the same registered run and writes
    into a new attempt directory. The result is for the coordinator to publish
    after off-scratch readback. Choosing a finalist requires separate dev scores.
    """
    identities = json.loads(canonical_json(identities))
    pin = registration_pin(identities)
    if arm not in _ARMS or pin != expected_pin:
        raise ValueError("unregistered arm or identity")
    identity = identities[arm]

    def live():
        return callable(authorize) and authorize(pin, arm) is True

    q.require_live(live)
    root = _assert_safe_directory(root)
    if any(root.iterdir()):
        raise ValueError("use an empty attempt directory")
    config, batches, plan = _config(pairs, recipe, eos_id)
    if q.digest(config) != identity["config_sha256"] or identity["seed"] != recipe.seed:
        raise ValueError("configuration, input or seed mismatch")
    data = batches[arm]
    engine = q.load_fresh(base, recipe, len(plan), live)
    q.require_live(live)
    result = q.fit(engine, data.train, data.validation, plan, identity, root, live, resume=resume)
    candidates = shortlist(result["validation"])
    return {**result, "run_id": identity["run_id"], "arm": arm, "registration_sha256": pin,
            "config_sha256": identity["config_sha256"], "dev_candidates": candidates}
