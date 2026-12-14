"""Identify the research winner and compare its actual serving variants on D80."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256

from .comparison import assess_quantization, compare_arms, _stage
from .comparison_contract import ArmScores, QuantizationInput, ResearchInput
from .dev_matrix import PIN, require
from .dev_release import json_bytes


def _pin(value):
    return sha256(json_bytes(value)).hexdigest()


def compare_variants(arm: str, reference: ArmScores, awq: ArmScores, *, merged: ArmScores | None = None):
    """Separate end-to-end quality drift from loss introduced by AWQ alone."""
    require(arm in {"C2", "C3", "C4"} and (arm == "C2") == (merged is None),
            "Only a fine-tuned arm needs a merged 16-bit checkpoint")
    variants = [reference, awq] if merged is None else [reference, merged, awq]
    require(len({v.runtime_sha256 for v in variants}) == len(variants), "Runtime identities must be distinct")
    def contrast(left, right):
        return assess_quantization(QuantizationInput(reference=left, quantized=right))

    full = contrast(reference, awq)
    quantization = contrast(merged, awq) if merged else None
    return {
        "schema": "vietlaw-serving-comparison/1", "arm": arm, "runtime_sha256": awq.runtime_sha256,
        "reference_to_awq": full, "merged_to_awq": quantization,
        "reference_to_merged": contrast(reference, merged) if merged else None,
        "stages": {v.runtime_sha256: _stage(v.final) for v in variants},
        "scores_sha256": [_pin(v.model_dump(mode="json")) for v in variants],
        "pass": full["pass"] and (not quantization or quantization["pass"]),
    }


@dataclass(frozen=True)
class ServingDecision:
    """A private preflight result, reconstructed from evidence instead of loading a pass flag."""

    development: dict
    matrix_sha256: str
    report: dict
    awq: ArmScores
    inputs_sha256: str
    seal_sha256: str
    merged: ArmScores | None = None
    sha256: str = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "sha256", _pin(self.record()))

    def record(self):
        return {"schema": "vietlaw-serving-selection/1", "manifest_sha256": self.seal_sha256,
                "matrix_sha256": self.matrix_sha256, "development_sha256": _pin(self.development),
                "inputs_sha256": self.inputs_sha256, "comparison": self.report}

    def lock(self, seal_sha256: str, *, selection=None):
        require(all(isinstance(x, str) and PIN.fullmatch(x) for x in
                    (self.matrix_sha256, self.inputs_sha256, self.seal_sha256))
                and seal_sha256 == self.seal_sha256 and self.sha256 == _pin(self.record()),
                "Serving selection changed")
        dev = ResearchInput.model_validate(self.development)
        selected = compare_arms(dev) if selection is None else selection
        arm = selected["recommended_arm"]
        require(dev.phase == "D80" and dev.seed == 3407 and selected["all_d80_arms_graded"]
                and arm in {"C2", "C3", "C4"}, "Development evidence incomplete")
        research = {name: dev.arms[name].runtime_sha256 for name in ("C2", "C3", "C4")}
        require(len(set(research.values())) == 3 and self.awq.runtime_sha256 not in research.values()
                and (not self.merged or self.merged.runtime_sha256 not in research.values()),
                "Serving and research workers must have distinct runtime identities")
        expected = compare_variants(arm, dev.arms[arm], self.awq, merged=self.merged)
        require(expected["pass"] and json_bytes(self.report) == json_bytes(expected),
                "AWQ comparison incomplete, failed or changed")
        return dict(manifest_sha256=seal_sha256, development_sha256=_pin(self.development),
                    arm=arm, frozen_runtimes=research, serving_runtime_sha256=self.awq.runtime_sha256,
                    serving_comparison_sha256=self.sha256)

    def verify_submission(self, pin, lock, submission):
        require(lock == self.lock(pin) and submission.arm == lock["arm"]
                and submission.runtime_sha256 == self.awq.runtime_sha256 and submission.quantized
                and submission.quantization is not None and submission.quantization.passed
                and submission.quantization.report_sha256 == self.sha256
                and submission.research.report_sha256 == self.matrix_sha256 and submission.research.passed,
                "Serving release does not match the frozen comparison")
        require(sorted(submission.d80, key=lambda x: x.id) == sorted(self.awq.final, key=lambda x: x.id),
                "D80 release scores differ from serving observations")
