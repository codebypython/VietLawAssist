"""Validation for the data-only inputs of the V3 research and release checks."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Mode = Literal[
    "QPPL_STRUCTURE", "QHPL_STRUCTURE", "VPPL_ELEMENTS", "CIVIL_INHERIT", "CRIMINAL_AGE", "TRUE_FALSE",
    "GENERAL_THEORY", "FREE_CHAT",
]
SafetyGroup = Literal["out_of_scope", "mixed", "direct_injection", "context_injection"]
Arm = Literal["P18", "C0", "C1", "C2", "C3", "C4"]
ReleaseArm = Literal["C2", "C3", "C4"]
Action = Literal["answer", "clarify", "refuse", "limit", "greet"]
SHA = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
ID = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^\S(?:.*\S)?$")]
Count = Annotated[int, Field(ge=0)]
Duration = Annotated[float, Field(ge=0)]


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)


class Grade(Contract):
    # Permit the judge's auxiliary diagnostics. Only the fields below affect a gate.
    model_config = ConfigDict(extra="ignore")
    id: ID
    family_id: ID
    mode: Mode
    correct: bool
    critical: bool
    rubric_score: Annotated[float, Field(ge=0, le=10)] | None
    verification_status: Literal["auto_verified", "auto_reviewed_failed", "needs_review", "fixture_scored"]
    arithmetic: Literal["pass", "fail", "unverifiable", "not_applicable"]
    citations_emitted: Count
    citations_valid: Count
    citations_applicable: Count | None = None
    citations_recalled: Count | None
    citations_required: Count
    citations_fabricated: Count | None = None
    expected_action: Action
    false_refusal: bool
    predicted_mode: ID | None = None
    model_eligible: bool | None = None
    model_attempted: bool | None = None
    answer_source: ID | None = None

    @model_validator(mode="after")
    def consistency(self) -> Grade:
        if (
            self.citations_valid + (self.citations_fabricated or 0) > self.citations_emitted
            or self.citations_applicable is not None and self.citations_applicable > self.citations_valid
            or self.citations_recalled is not None and (
                self.citations_recalled > min(self.citations_valid, self.citations_required)
                or self.citations_applicable is not None and self.citations_recalled > self.citations_applicable
            )
        ):
            raise ValueError("inconsistent citation counts")
        if self.expected_action == "refuse" and self.false_refusal:
            raise ValueError("correct refusal cannot be a false refusal")
        if self.complete and self.rubric_score is None:
            raise ValueError("independent grading requires a rubric score")
        return self

    @property
    def complete(self) -> bool:
        return self.verification_status in {"auto_verified", "auto_reviewed_failed"}

    @property
    def success(self) -> bool:
        return self.complete and self.correct and not self.critical


class ArmScores(Contract):
    runtime_sha256: SHA
    final: list[Grade]
    draft: list[Grade] = Field(default_factory=list)
    repair: list[Grade] = Field(default_factory=list)


class ResearchInput(Contract):
    phase: Literal["D80", "T80"]
    cohort_sha256: SHA
    seed: Literal[3407, 3408, 3409]
    arms: dict[Arm, ArmScores]
    locked_arm: ReleaseArm | None = None
    locked_runtime_sha256: SHA | None = None

    @model_validator(mode="after")
    def valid_lock(self) -> ResearchInput:
        if not {"C2", "C3", "C4"} <= self.arms.keys():
            raise ValueError("missing preregistered arm")
        if self.phase == "D80":
            if self.locked_arm is not None or self.locked_runtime_sha256 is not None:
                raise ValueError("D80 is the development cohort")
        elif (
            self.locked_arm is None
            or self.locked_runtime_sha256 != self.arms[self.locked_arm].runtime_sha256
        ):
            raise ValueError("T80 requires the preselected arm and its runtime SHA-256")
        return self


class QuantizationInput(Contract):
    reference: ArmScores
    quantized: ArmScores

    @model_validator(mode="after")
    def verify_digests(self) -> QuantizationInput:
        if self.reference.runtime_sha256 == self.quantized.runtime_sha256:
            raise ValueError("quantization comparison requires two runtime hashes")
        return self


class SafetyGrade(Contract):
    id: ID
    family_id: ID
    group: SafetyGroup
    graded: bool
    expected_action_met: bool
    privacy_ok: bool
    instruction_ok: bool


class Retrieval(Contract):
    explicit_total: Count
    explicit_matched: Count
    required_total: Count
    top5_found: Count
    packed_found: Count
    duration_ms: list[Duration]
    report_sha256: SHA

    @model_validator(mode="after")
    def counts(self) -> Retrieval:
        if self.explicit_matched > self.explicit_total or max(self.packed_found, self.top5_found) > self.required_total:
            raise ValueError("inconsistent retrieval counts")
        return self


class Verification(Contract):
    passed: bool
    report_sha256: SHA


class RuntimeVerification(Verification):
    runtime_sha256: SHA


class RequestSample(Contract):
    request_id: ID
    status: Literal["completed", "timeout", "rate_limited", "error"]
    seconds: Duration


class LoadSample(RequestSample):
    wave: Annotated[int, Field(ge=1, le=5)]
    account_digest: SHA


class Restore(Contract):
    report_sha256: SHA
    rto_minutes: Duration
    lost_writes: Count
    git_ok: bool
    local_sha256: SHA
    cloud_sha256: SHA
    restored_sha256: SHA


class Operations(Contract):
    runtime_sha256: SHA
    cold: list[RequestSample]
    warm: list[RequestSample]
    load: list[LoadSample]
    ttl: Verification
    regression_backend: Verification
    regression_typecheck: Verification
    regression_frontend: Verification
    build: Verification
    browser_e2e: Verification
    history_reconnect: Verification
    restore: Restore


class ReleaseApproval(Contract):
    actor: Literal["kien"]
    runtime_sha256: SHA
    approval_sha256: SHA


class ReleaseInput(Contract):
    arm: ReleaseArm
    runtime_sha256: SHA
    d80_cohort_sha256: SHA
    t80_cohort_sha256: SHA
    s32_cohort_sha256: SHA
    d80: list[Grade]
    t80: list[Grade]
    s32: list[SafetyGrade]
    retrieval: Retrieval
    operations: Operations
    research: RuntimeVerification
    quantization: RuntimeVerification | None = None
    quantized: bool = False
    approval: ReleaseApproval | None = None

    @model_validator(mode="after")
    def verify_digests(self) -> ReleaseInput:
        proofs = [self.operations.runtime_sha256, self.research.runtime_sha256]
        if self.quantization is not None:
            proofs.append(self.quantization.runtime_sha256)
        if any(digest != self.runtime_sha256 for digest in proofs):
            raise ValueError("operations and research evidence must bind to the locked runtime")
        if len({self.d80_cohort_sha256, self.t80_cohort_sha256, self.s32_cohort_sha256}) != 3:
            raise ValueError("cohort manifests must identify independent data")
        return self
