"""Verify the Colab development plan with direct C0/C1 controls."""
import pytest

from engine.tests.test_v3_dev_colab import _json, _pin, hosted
from engine.tests.test_v3_dev_matrix import H, collection, put
from research.v3.unified import dev_colab
from research.v3.unified import dev_matrix as matrix


def direct_plan(plan):
    plan["schema"] = "vietlaw-d80-colab-assembly/2"
    plan["direct_inputs_sha256"] = H
    for arm in ("C0", "C1"):
        plan["runs"][arm] = {key: matrix.digest(f"{key}:{arm}".encode()) for key in dev_colab.PINS}
        plan["grading"][arm] = {name: {"grades": H, "summary": H} for name in ("draft", "final")}
    for key in ("packet_sha256", "packet_zip_sha256"):
        plan["runs"]["C1"][key] = plan["runs"]["C0"][key]


def test_direct_plan_does_not_change_legacy_format(hosted):
    root, manifest, plan = hosted
    assert dev_colab.load_plan(root, manifest["colab_plan_sha256"]) == plan
    plan["schema"] = "vietlaw-d80-colab-assembly/2"
    plan["direct_inputs_sha256"] = H
    with pytest.raises(ValueError, match="both direct controls"):
        dev_colab.load_plan(root, put(root / "colab-plan.json", plan))


def test_direct_packet_can_be_shared_but_run_artifacts_must_be_distinct(hosted):
    root, manifest, plan = hosted
    direct_plan(plan)
    assert dev_colab.load_plan(root, put(root / "colab-plan.json", plan)) == plan
    plan["runs"]["C1"]["result_zip_sha256"] = plan["runs"]["C0"]["result_zip_sha256"]
    with pytest.raises(ValueError, match="distinct native Colab result pins"):
        dev_colab.load_plan(root, put(root / "colab-plan.json", plan))


def test_direct_plan_rejects_a_reused_treatment_packet(hosted):
    root, _, plan = hosted
    direct_plan(plan)
    plan["runs"]["C1"]["packet_zip_sha256"] = plan["runs"]["C2"]["packet_zip_sha256"]
    with pytest.raises(ValueError, match="distinct treatment and direct packets"):
        dev_colab.load_plan(root, put(root / "colab-plan.json", plan))


def test_direct_plan_rejects_an_oracle_or_missing_control(hosted):
    root, _, plan = hosted
    direct_plan(plan)
    plan["runs"]["Oracle"] = plan["runs"].pop("C1")
    with pytest.raises(ValueError, match="both direct controls"):
        dev_colab.load_plan(root, put(root / "colab-plan.json", plan))


def test_direct_plan_requires_d80_and_cannot_be_used_for_release(hosted):
    root, manifest, plan = hosted
    direct_plan(plan)
    manifest["arms"] = {"P18": manifest["arms"]["P18"]}
    with pytest.raises(ValueError, match="explicit opt-in"):
        matrix.assemble(root, _pin(root, manifest, plan))
    manifest["phase"] = "T80"
    with pytest.raises(ValueError, match="D80"):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)


def test_direct_plan_cannot_substitute_a_modal_control(hosted):
    root, manifest, plan = hosted
    direct_plan(plan)
    with pytest.raises(ValueError, match="Invalid Colab development matrix"):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)


def test_unsupported_calibration_hardware_profile_is_rejected(hosted):
    root, manifest, plan = hosted
    cal = _json(root / "judge-calibration.json")
    plan["judge_calibration_sha256"] = put(root / "judge-calibration.json", {
        **cal, "hardware_profile": "unknown-colab-hardware",
    })
    with pytest.raises(ValueError, match="hardware profile"):
        matrix.assemble(root, _pin(root, manifest, plan), allow_colab_development=True)


def test_g4_calibration_profile_requires_exact_model_and_backend_markers():
    proof = {"hardware_profile": dev_colab.G4_HARDWARE, "provider": "colab-interactive",
             "model_observed": dev_colab.G4_MODEL, "verification": "artifact-integrity-and-calibration",
             "preflight_sha256": H,
             "observed_backend_log_markers": {"marlin": "Using Marlin backend",
                                               "triton_attention": "Using TRITON_ATTN attention backend"}}
    dev_colab._check_judge_hardware(proof)
    for bad in ({"model_observed": "openai/gpt-oss-20b"}, {"observed_backend_log_markers": {"marlin": "Using Marlin"}}):
        with pytest.raises(ValueError, match="hardware profile"):
            dev_colab._check_judge_hardware({**proof, **bad})
