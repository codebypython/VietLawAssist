from copy import deepcopy
from decimal import Decimal
import math

import pytest

from research.v3.unified import training_report as report


def update(step, nll, target, total=5, epoch=1):
    return {
        "step": step, "epoch": epoch, "mean_nll": nll, "target_tokens": target,
        "tokens": total, "gradient_norm": 1.2, "learning_rate": 0.0001, "seconds": 3,
        "vram_peak_bytes": 3 * 1024**3, "vram_reserved_bytes": 4 * 1024**3,
    }


def test_aggregate_weights_supervised_tokens_before_exponentiation():
    rows = [update(1, 1, 1), update(2, 2, 3)]
    summary = report.summarize_updates(rows)
    assert summary["mean_nll"] == pytest.approx(1.75)
    assert summary["perplexity"] == pytest.approx(math.exp(1.75))
    assert summary["target_tokens"] == 4
    assert summary["all_tokens"] == 10
    assert summary["cuda_peak_allocated_bytes"] == 3 * 1024**3


def test_checkpoints_keep_comparable_measurement_separate_from_proxy():
    result = report.checkpoints(
        [update(1, 1, 1), update(2, 2, 3), update(3, 0.5, 1), update(4, 1, 3)],
        [{"step": 2, "mean_nll": 2.0}, {"step": 4, "mean_nll": 1.0}],
    )
    assert result[0]["validation_perplexity"] == pytest.approx(math.exp(2))
    assert result[0]["validation_minus_window_train_nll"] == pytest.approx(0.25)
    assert result[1]["validation_minus_window_train_nll"] == pytest.approx(0.125)
    assert result[1]["exact_generalization_gap"] is None
    assert "token_accuracy" not in result[0]


def test_billing_reports_observed_deltas_and_covers_overlap_once():
    observations = [
        {"metered_start_usd": "3.26054752", "metered_end_usd": "4.06054752"},
        {"metered_start_usd": "4.04054752", "metered_end_usd": "4.94054752"},
    ]
    cost = report.cost_summary(observations)
    assert cost["per_arm_workspace_delta_usd"] == ["0.80000000", "0.90000000"]
    assert cost["workspace_meter_span_usd"] == "1.68000000"
    assert cost["overlap_usd"] == "0.02000000"
    assert Decimal(cost["workspace_meter_span_usd"]) < sum(
        map(Decimal, cost["per_arm_workspace_delta_usd"])
    )


@pytest.mark.parametrize("key,value", [
    ("mean_nll", float("nan")), ("mean_nll", True), ("target_tokens", 6),
    ("learning_rate", -1), ("vram_reserved_bytes", 1),
])
def test_bad_update_fails_closed(key, value):
    bad = update(1, 1.1, 2)
    bad[key] = value
    with pytest.raises(ValueError):
        report.summarize_updates([bad])


def test_source_loader_rejects_mismatched_hash(tmp_path):
    (tmp_path / "receipt.json").write_text('{"verified":true}', encoding="utf-8")
    inventory = {}
    with pytest.raises(ValueError, match="SHA-256"):
        report.read_source(tmp_path, "receipt.json", inventory, pin="0" * 64)
    assert inventory == {}


def test_chart_escapes_svg_content_and_keeps_accessible_title():
    figure = report.chart(
        "<script>", "NLL", {"C3 & V2": [(1, 2.0), (2, 2.0)]}, 2,
    )
    assert "<script>" not in figure
    assert "&lt;script&gt;" in figure
    assert "C3 &amp; V2" in figure
    assert 'role="img"' in figure
    assert 'polyline' in figure


def test_release_flags_unexpected_fields_and_scheme():
    data = {
        "run": "test-123",
        "acceptance_evidence": False,
        "C3": {"acceptance_evidence": False},
        "C4": {"acceptance_evidence": False},
    }
    report.validate_pair(data)
    for key in (None, "C3"):
        changed = deepcopy(data)
        target = changed if key is None else changed[key]
        target["acceptance_evidence"] = True
        with pytest.raises(ValueError, match="acceptance"):
            report.validate_pair(changed)
