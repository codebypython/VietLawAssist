"""Build an offline VietLawAssist V2 training exhibit from pinned Modal receipts."""

import argparse
from decimal import Decimal, InvalidOperation
import gzip
from hashlib import file_digest, sha256
from html import escape
from io import BytesIO
import json
import math
from pathlib import Path, PurePosixPath
import re
from statistics import median


ARMS = {"C3": "QLoRA-SFT", "C4": "QLoRA-RAFT-SFT"}
COLORS = ("#174b92", "#a83a27", "#387257", "#6f4d8d")
BUNDLE_PATH = "unified/ops-007/training/V2-seed-3407.bundle.zip"
PAIR_ROOT = "unified/ops-007/modal-recovery-014"
GIB = 1024**3


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def source_path(root, relative):
    relative_path = PurePosixPath(relative)
    require(not relative_path.is_absolute() and ".." not in relative_path.parts, "Đường dẫn nguồn không hợp lệ")
    target = root.joinpath(*relative_path.parts).resolve()
    require(target.is_relative_to(root.resolve()), "Nguồn nằm ngoài thư mục minh chứng")
    return target


def record_source(inventory, relative, checksum, size, pin):
    if pin is not None:
        require(checksum == pin, f"SHA-256 sai lệch tại {relative}")
    inventory[relative] = {"sha256": checksum, "bytes": size}


def read_source(root, relative, inventory, *, pin=None):
    raw = source_path(root, relative).read_bytes()
    record_source(inventory, relative, sha256(raw).hexdigest(), len(raw), pin)
    return raw


def read_json(root, relative, inventory, *, pin=None):
    return json.loads(read_source(root, relative, inventory, pin=pin))


def verify_weight(root, relative, inventory, entry):
    target = source_path(root, relative)
    size = target.stat().st_size
    require(size == entry["bytes"], f"Kích thước trọng số sai lệch tại {relative}")
    with target.open("rb") as stream:
        checksum = file_digest(stream, "sha256").hexdigest()
    record_source(inventory, relative, checksum, size, entry["sha256"])


def finite(value, label, *, positive=False):
    require(type(value) in (float, int) and math.isfinite(value) and
            (value > 0 if positive else value >= 0), f"Số liệu không hợp lệ tại {label}")
    return float(value)


def validate_update(row):
    integers = ("step", "epoch", "target_tokens", "tokens", "vram_peak_bytes", "vram_reserved_bytes")
    require(all(type(row.get(key)) is int and row[key] > 0 for key in integers),
            "Số bước, token hoặc VRAM không hợp lệ")
    require(row["target_tokens"] <= row["tokens"] and row["vram_peak_bytes"] <= row["vram_reserved_bytes"],
            "Mẫu số token hoặc VRAM không nhất quán")
    for key in ("mean_nll", "gradient_norm", "learning_rate", "seconds"):
        finite(row.get(key), key, positive=key == "seconds")


def perplexity(nll):
    require(0 <= nll <= 700, "NLL ngoài phạm vi tính perplexity")
    return math.exp(nll)


def summarize_updates(rows):
    require(bool(rows), "Cần ít nhất một bước huấn luyện")
    for row in rows:
        validate_update(row)
    targets = sum(row["target_tokens"] for row in rows)
    nll = math.fsum(row["target_tokens"] * row["mean_nll"] for row in rows) / targets
    norms = [row["gradient_norm"] for row in rows]
    return {
        "first_step": rows[0]["step"],
        "last_step": rows[-1]["step"],
        "mean_nll": nll,
        "perplexity": perplexity(nll),
        "target_tokens": targets,
        "all_tokens": sum(row["tokens"] for row in rows),
        "gradient_norm_min": min(norms),
        "gradient_norm_median": median(norms),
        "gradient_norm_max": max(norms),
        "max_learning_rate": max(row["learning_rate"] for row in rows),
        "cuda_peak_allocated_bytes": max(row["vram_peak_bytes"] for row in rows),
        "cuda_peak_reserved_bytes": max(row["vram_reserved_bytes"] for row in rows),
        "update_seconds": math.fsum(row["seconds"] for row in rows),
    }


def checkpoints(training, evaluations):
    require([row["step"] for row in training] == list(range(1, len(training) + 1)),
            "Bước cập nhật cần liên tục")
    result = []
    previous = 0
    for evaluation in evaluations:
        step = evaluation.get("step")
        require(type(step) is int and previous < step <= len(training),
                "Bước validation sai thứ tự")
        window = summarize_updates(training[previous:step])
        val = finite(evaluation.get("mean_nll"), "validation mean NLL")
        result.append({
            "step": step,
            "validation_nll": val,
            "validation_perplexity": perplexity(val),
            "validation_minus_window_train_nll": val - window["mean_nll"],
            "exact_generalization_gap": None,
            "preceding_training_window": window,
            "checkpoint_manifest_sha256": evaluation.get("manifest_sha256"),
        })
        previous = step
    require(previous == len(training), "Thiếu lượt validation tại checkpoint cuối")
    return result


def cost_summary(observations):
    """Use the union of overlapping observed workspace meter intervals."""
    require(bool(observations), "Thiếu biên nhận chi phí")
    intervals = []
    for row in observations:
        try:
            start = Decimal(row["metered_start_usd"])
            end = Decimal(row["metered_end_usd"])
        except (TypeError, InvalidOperation) as exc:
            raise ValueError("Số liệu chi phí không hợp lệ") from exc
        require(start.is_finite() and end.is_finite() and 0 <= start <= end, "Số liệu chi phí không hợp lệ")
        intervals.append((start, end))
    deltas = [end - start for start, end in intervals]
    covered = Decimal(0)
    farthest = Decimal(0)
    for start, end in sorted(intervals):
        covered += max(Decimal(0), end - max(farthest, start))
        farthest = max(farthest, end)
    return {
        "per_arm_workspace_delta_usd": [format(delta, "f") for delta in deltas],
        "workspace_meter_span_usd": format(max(end for _, end in intervals) - min(start for start, _ in intervals), "f"),
        "observed_interval_union_usd": format(covered, "f"),
        "overlap_usd": format(sum(deltas) - covered, "f"),
    }


def validate_pair(pair):
    require(re.fullmatch(r"[a-zA-Z0-9-]+", pair["run"]) is not None, "Định danh cặp lượt không hợp lệ")
    require(pair.get("acceptance_evidence") is False and all(
        isinstance(pair.get(arm), dict) and pair[arm].get("acceptance_evidence") is False
        for arm in ARMS
    ), "Biên nhận phải ghi acceptance_evidence=false cho cả cặp và từng nhánh")


def checkpoint_proof(project, inventory, arm, run_path, comparison, item, bundle_pin, run):
    step = item["step"]
    location = f"{run_path}/result/step-{step:06}"
    manifest = read_json(project, f"{location}/MANIFEST.json", inventory, pin=item["manifest_sha256"])
    require(manifest["step"] == step and manifest["identity"]["arm"] == arm and
            manifest["identity"]["data_digest"] == bundle_pin and
            manifest["identity"]["run_id"] == run["run_id"] and
            manifest["identity"]["seed"] == run["seed"] and
            manifest["identity"]["code_sha"] == run["source_sha256"] and
            manifest["identity"]["config_sha256"] == run["config_sha256"],
            f"Manifest sai nguồn gốc tại {arm} bước {step}")
    result = {
        "manifest_sha256": item["manifest_sha256"],
        "step": step,
        "adapter_sha256": manifest["files"]["adapter_model.safetensors"]["sha256"],
        "shortlisted": False,
    }
    matching = [row for row in comparison["candidates"] if row["step"] == step]
    if not matching:
        return result
    require(len(matching) == 1 and matching[0]["mean_nll"] == item["mean_nll"] and
            matching[0]["manifest_sha256"] == item["manifest_sha256"], "Sai lệch danh sách checkpoint")
    shortlist = f"{PAIR_ROOT}/{arm}-shortlist/step-{step:06}"
    receipt = read_json(project, f"{shortlist}/receipt.json", inventory, pin=matching[0]["receipt_sha256"])
    require(receipt["arm"] == arm and receipt["step"] == step and
            receipt["run_id"] == run["run_id"] and receipt["bundle_sha256"] == bundle_pin and
            receipt["run_receipt_sha256"] == comparison["run_receipt_sha256"] and
            receipt["checkpoint_sha256"] == result["manifest_sha256"] and
            receipt["adapter_sha256"] == result["adapter_sha256"] and
            receipt["validation_mean_nll"] == item["mean_nll"], "Sai nguồn gốc adapter")
    verify_weight(project, f"{shortlist}/adapter_model.safetensors", inventory,
                  manifest["files"]["adapter_model.safetensors"])
    result["shortlisted"] = True
    return result


def compile_arm(project, pair, bundle, bundle_pin, arm, inventory):
    comparison = pair[arm]
    run_path = f"{PAIR_ROOT}/runs/{pair['run']}/{arm}-train"
    receipt_path = f"{run_path}/result/run-receipt.json"
    run = read_json(project, receipt_path, inventory, pin=comparison["run_receipt_sha256"])
    readback_path = f"{run_path}/readback.json"
    readback = read_json(project, readback_path, inventory, pin=comparison["readback_sha256"])
    conf = bundle["config"]
    require(run["schema"] == "vietlaw-modal-t4-train/1" and
            readback["schema"] == "vietlaw-modal-t4-readback/1" and
            comparison["schema"] == "vietlaw-modal-t4-shortlist/1" and
            run["provider"] == readback["provider"] == "modal" and run["phase"] == "train" and
            run["arm"] == comparison["arm"] == readback["arm"] == arm and
            run["pair_run_id"] == comparison["run_id"] == readback["run_id"] == pair["run"] and
            run["run_id"] == f"{pair['run']}-{arm}" and
            run["seed"] == comparison["seed"] == bundle["recipe"]["seed"] and
            run["bundle_sha256"] == comparison["bundle_pin"] == bundle_pin and
            run["job_sha256"] == comparison["job_sha256"] == readback["job_sha256"] and
            run["finished_unix"] == readback["finished_unix"] and
            run["started_unix"] == readback["started_unix"] and
            readback["stopped_unix"] == comparison["stopped_unix"] and
            readback["run_receipt_sha256"] == comparison["run_receipt_sha256"] and
            readback["status"] == "completed" and readback["provider_state"] == "stopped",
            f"Biên nhận không khớp nguồn gốc cho {arm}")
    training = run["training"]
    validation = run["validation"]
    require(run["early_stop"] is False and comparison["early_stop"] is False and
            comparison["updates"] == conf["updates"] == len(training) and
            validation == comparison["validation"] and conf["boundaries"] == [x["step"] for x in validation] and
            run["last"] == validation[-1] and
            run["best"] == min(validation, key=lambda x: (x["mean_nll"], x["step"])),
            f"Thiếu hoặc sai thông tin checkpoint cho {arm}")
    for row in training:
        validate_update(row)
        stored = read_json(project, f"{run_path}/result/update-{row['step']:06}.json", inventory)
        require(stored == row, f"Log từng bước và biên nhận không khớp tại {arm} bước {row['step']}")
    summary = summarize_updates(training)
    require(summary["target_tokens"] == conf["supervised_per_epoch"] * conf["epochs"] and
            summary["all_tokens"] == conf["train_tokens"][arm] * conf["epochs"],
            f"Đếm token sai lệch với gói huấn luyện tại {arm}")
    by_epoch = []
    for epoch in range(1, conf["epochs"] + 1):
        digest = summarize_updates([row for row in training if row["epoch"] == epoch])
        require(digest["target_tokens"] == conf["supervised_per_epoch"] and
                digest["all_tokens"] == conf["train_tokens"][arm], f"Sai mẫu số của epoch {epoch}")
        by_epoch.append({"epoch": epoch, **digest})
    for key in ("elapsed_seconds", "runner_seconds"):
        finite(run[key], key, positive=True)
    checkpoint_rows = checkpoints(training, validation)
    for reference, evaluation in zip(checkpoint_rows, validation, strict=True):
        verified = checkpoint_proof(project, inventory, arm, run_path, comparison, evaluation, bundle_pin, run)
        reference.update(verified)
    require(sum(row["shortlisted"] for row in checkpoint_rows) == 2, "Danh sách ngắn thiếu checkpoint")
    return {
        "arm": arm, "recipe": ARMS[arm], "run_id": run["run_id"], "device": run["device"],
        "cuda": run["cuda"], "vram_capacity_mib": run["vram_mib"], "seed": run["seed"],
        "trainable_parameters": run["trainable_parameters"], "run_receipt": receipt_path,
        "provider_readback": readback_path, "run_elapsed_seconds": run["elapsed_seconds"],
        "runner_seconds": run["runner_seconds"], "workspace_billed_cost_usd_at_readback": readback["billed_cost_usd"],
        "training_summary": summary, "training_updates": training, "training_epochs": by_epoch,
        "validation": checkpoint_rows, "last_batch_nll": training[-1]["mean_nll"],
        "best_nll_step": run["best"]["step"],
        "gradient_norm_clip_count": sum(row["gradient_norm"] > conf["clip"] for row in training),
        "supervised_token_accuracy": None, "exact_generalization_gap": None,
    }, readback


def build_report(project, pair_pin):
    inventory = {}
    require(re.fullmatch(r"[a-f0-9]{64}", pair_pin) is not None, "Cần SHA-256 của biên nhận cặp")
    pair = read_json(project, f"{PAIR_ROOT}/pair.json", inventory, pin=pair_pin)
    validate_pair(pair)
    bundle_pin = pair["C3"]["bundle_pin"]
    require(pair["C4"]["bundle_pin"] == bundle_pin, "Hai nhánh dùng khác gói")
    binary = read_source(project, BUNDLE_PATH, inventory, pin=bundle_pin)
    with gzip.open(BytesIO(binary), "rt", encoding="utf-8") as stream:
        bundle = json.load(stream)
    conf = bundle["config"]
    require(bundle["recipe"]["version"] == "V2" and conf["revision"] == bundle["revision"] and
            conf["validation_policy"] == "clean", "Sai phiên bản hoặc điều kiện đối chứng của gói")
    compiled = {arm: compile_arm(project, pair, bundle, bundle_pin, arm, inventory) for arm in ARMS}
    require(compiled["C3"][0]["device"] == compiled["C4"][0]["device"], "Hai nhánh dùng phần cứng khác nhau")
    safe_keys = (
        "train", "validation", "validation_tokens", "validation_supervised", "epochs", "updates",
        "supervised_per_epoch", "train_tokens", "clip", "lr", "microbatch", "accumulation",
        "optimizer", "dtype", "quantization", "scheduler", "warmup", "distractor_counts", "versions",
    )
    return {
        "schema": "vietlaw-v2-training-report/1",
        "scope": "historical_training_and_validation",
        "acceptance_evidence": False,
        "independent_legal_grading": None,
        "production_checkpoint": None,
        "run_pair": pair["run"],
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "model_revision": bundle["revision"],
        "bundle_sha256": bundle_pin,
        "configuration": {name: conf[name] for name in safe_keys},
        "rank": bundle["recipe"]["rank"],
        "seed": bundle["recipe"]["seed"],
        "measurement": {
            "validation_mean_nll": "Sum of supervised token negative natural-log probabilities divided by supervised tokens, in eval mode.",
            "training_window_mean_nll": "Mean of pre-update train-mode NLL over the previous validation interval, weighted by target_tokens.",
            "perplexity": "exp(supervised-token mean NLL).",
            "validation_minus_window_train_nll": "Descriptive validation minus window train NLL. Exact gap would need train-set evaluation with the same checkpoint and objective.",
            "gradient_norm": "Global L2 norm across adapter parameters before clipping.",
            "supervised_token_accuracy": "Unavailable: neither receipts nor update journals record the count of correctly predicted supervised tokens.",
            "billing": "Modal workspace meter observations. Overlap is counted once and no cost is attributed to a task.",
        },
        "arms": {arm: value[0] for arm, value in compiled.items()},
        "billing": cost_summary([value[1] for value in compiled.values()]),
        "source_inventory": inventory,
    }


def chart(title, units, series, max_step, *, minimum=None):
    """Inline vector chart with paired axes and an accessible title."""
    width, height, left, right, top, bottom = 640, 240, 64, 19, 14, 51
    values = [value for rows in series.values() for _, value in rows]
    low = min(values) if minimum is None else minimum
    high = max(values)
    padding = max(0.001, (high - low) * 0.08) if high - low > 1e-4 else max(high * 0.08, 1e-8)
    low = max(0, low - padding) if minimum is None else minimum
    high += padding
    plot_width, plot_height = width - left - right, height - top - bottom

    def px(step):
        return left + (step - 1) / max(1, max_step - 1) * plot_width

    def py(value):
        return top + (high - value) / (high - low) * plot_height

    parts = [
        f'<figure><figcaption>{escape(title)}</figcaption>',
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">',
        f'<title>{escape(title)} ({escape(units)})</title>',
    ]
    for tick in range(5):
        value = low + (high - low) * tick / 4
        y = py(value)
        parts.extend((f'<line class="grid" x1="{left}" y1="{y:.2f}" x2="{width-right}" y2="{y:.2f}"/>',
                      f'<text x="{left-9}" y="{y+4:.2f}" text-anchor="end">{value:.3g}</text>'))
    for step in sorted({1, max_step, *(int(max_step * p / 4) for p in range(1, 4))} - {0}):
        x = px(step)
        parts.append(f'<text x="{x:.2f}" y="{height-29}" text-anchor="middle">{step}</text>')
    parts.append(f'<text x="{width/2:.2f}" y="{height-7}" text-anchor="middle">Bước cập nhật</text>')
    for index, (label, rows) in enumerate(series.items()):
        color = COLORS[index]
        points = " ".join(f"{px(step):.2f},{py(value):.2f}" for step, value in rows)
        dash = ' stroke-dasharray="6 3"' if index % 2 else ""
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.1"{dash} points="{points}"/>')
        if len(rows) <= 8:
            parts.extend(
                f'<circle cx="{px(step):.2f}" cy="{py(value):.2f}" r="4" fill="{color}">'
                f'<title>{escape(label)} · bước {step} · {value:.6g}</title></circle>' for step, value in rows
            )
    parts.extend(("</svg>", '<ul class="legend">'))
    for index, label in enumerate(series):
        style = "dashed" if index % 2 else "solid"
        parts.append(f'<li><span style="border-color:{COLORS[index]};border-top-style:{style}"></span>{escape(label)}</li>')
    parts.append("</ul></figure>")
    return "".join(parts)


def render(data):
    arms = data["arms"]
    config = data["configuration"]
    all_steps = config["updates"]
    lr_series = {
        arm: [(row["step"], row["learning_rate"]) for row in evidence["training_updates"]]
        for arm, evidence in arms.items()
    }
    common_schedule = lr_series["C3"] == lr_series["C4"]
    if common_schedule:
        lr_series = {"Lịch chung C3 và C4": lr_series["C3"]}
    schedule_note = "C3 và C4 dùng cùng lịch học." if common_schedule else "Xem đường riêng của hai nhánh trong biểu đồ tốc độ học."
    plots = "".join([
        chart("Validation NLL trên tập sạch", "NLL/token", {
            arm: [(row["step"], row["validation_nll"]) for row in evidence["validation"]]
            for arm, evidence in arms.items()
        }, all_steps),
        chart("NLL huấn luyện theo bước", "NLL/token", {
            arm: [(row["step"], row["mean_nll"]) for row in evidence["training_updates"]]
            for arm, evidence in arms.items()
        }, all_steps),
        chart("Perplexity validation", "exp(NLL/token)", {
            arm: [(row["step"], row["validation_perplexity"]) for row in evidence["validation"]]
            for arm, evidence in arms.items()
        }, all_steps),
        chart("Chuẩn gradient trước cắt", "Chuẩn L2", {
            **{arm: [(row["step"], row["gradient_norm"]) for row in evidence["training_updates"]]
               for arm, evidence in arms.items()},
            "Ngưỡng cắt": [(1, config["clip"]), (all_steps, config["clip"])],
        }, all_steps, minimum=0),
        chart("Tốc độ học", "Learning rate", lr_series, all_steps, minimum=0),
    ])
    rows = []
    proof_rows = []
    for arm, evidence in arms.items():
        for row in evidence["validation"]:
            window = row["preceding_training_window"]
            rows.append(
                f"<tr><th>{arm}</th><td>{row['step']}</td>"
                f"<td>{row['validation_nll']:.6f}</td><td>{row['validation_perplexity']:.4f}</td>"
                f"<td>{window['mean_nll']:.6f}</td><td>{window['perplexity']:.4f}</td>"
                f"<td>{row['validation_minus_window_train_nll']:+.6f}</td><td>{window['target_tokens']:,}</td></tr>"
            )
            if row["shortlisted"]:
                proof_rows.append(
                    f"<tr><th>{arm}</th><td>{row['step']}</td><td><code>{escape(row['adapter_sha256'])}</code></td></tr>"
                )
    metrics = []
    for index, (arm, evidence) in enumerate(arms.items()):
        summary = evidence["training_summary"]
        delta = Decimal(data["billing"]["per_arm_workspace_delta_usd"][index])
        metrics.append(
            f"<tr><th>{arm}</th><td>{evidence['run_elapsed_seconds']/60:.2f}</td>"
            f"<td>{evidence['runner_seconds']/60:.2f}</td><td>{summary['cuda_peak_allocated_bytes']/GIB:.3f}</td>"
            f"<td>{summary['cuda_peak_reserved_bytes']/GIB:.3f}</td>"
            f"<td>{summary['gradient_norm_median']:.3f} / {summary['gradient_norm_max']:.3f}</td>"
            f"<td>{evidence['gradient_norm_clip_count']}/{all_steps}</td><td>{summary['target_tokens']:,}</td>"
            f"<td>{delta:.2f}</td></tr>"
        )
    c3, c4 = (evidence["validation"][-1]["validation_nll"] for evidence in arms.values())
    d3, d4 = (evidence["validation"][0]["validation_nll"] - evidence["validation"][-1]["validation_nll"]
              for evidence in arms.values())
    coverage = len(data["source_inventory"])
    overlap = Decimal(data["billing"]["overlap_usd"])
    meter_span = Decimal(data["billing"]["workspace_meter_span_usd"])
    plot_html, nll_html, resource_html, proof_html = plots, "".join(rows), "".join(metrics), "".join(proof_rows)
    return f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VietLawAssist — Kết quả huấn luyện V2</title>
<style>
:root{{color:#19283b;background:#edf1f6;font:16px/1.55 system-ui,"Segoe UI",sans-serif}}
*{{box-sizing:border-box}}
body{{margin:0}}
main{{max-width:1120px;margin:auto;padding:32px 24px 60px}}
header{{background:#142a45;color:#fff;border-radius:18px;padding:clamp(24px,5vw,56px);border-bottom:7px solid #82c9bd}}
.eyebrow{{margin:0;color:#bee3e3;font-size:.77rem;font-weight:750;letter-spacing:.1em;text-transform:uppercase}}
h1{{font-size:clamp(2rem,5.3vw,3.65rem);line-height:1.08;margin:.15em 0 .38em;letter-spacing:-.032em}}
h2{{font-size:clamp(1.25rem,2.8vw,1.7rem);margin:0 0 .75em;line-height:1.2}}
p{{margin:.75em 0}}
header p{{max-width:72ch}}
section{{background:#fff;margin:20px 0;padding:clamp(17px,3vw,32px);border:1px solid #dce4ef;border-radius:14px}}
.cards,.plots{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:14px}}
.plots{{grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr))}}
.cards article{{padding:16px 20px;border-radius:10px;background:#edf5fc;border:1px solid #d2e4f6}}
.cards article:nth-child(2){{background:#fcf1ed;border-color:#f3d9cf}}
small,.muted{{color:#415670}}
.big{{font-size:clamp(1.6rem,3vw,2.15rem);display:block;line-height:1.1;color:#132e49;font-weight:750}}
figure{{margin:0;padding:12px;border:1px solid #e0e8f1;border-radius:10px;min-width:0}}
figcaption{{font-weight:700;padding:4px 0 .3em}}
svg{{width:100%;height:auto;display:block;overflow:visible}}
svg text{{fill:#435873;font-size:15px;font-family:system-ui,sans-serif}}
.grid{{stroke:#dce6f0;stroke-width:1}}
.legend{{display:flex;flex-wrap:wrap;gap:.3em .9em;list-style:none;padding:0;margin:.35em 0;font-size:.875rem}}
.legend span{{display:inline-block;vertical-align:middle;border-top:2px solid;width:1.35em;margin-right:.35em}}
.table-wrap{{overflow:auto;max-width:100%;outline-offset:4px}}
table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;border-bottom:1px solid #dee6ef;padding:8px 10px;white-space:nowrap}}
thead th{{background:#edf4fc;white-space:normal}}
tbody tr:nth-child(even){{background:#f5f8fc}}
code{{overflow-wrap:anywhere;white-space:normal;font-size:.81em}}
a{{color:#174b92;text-underline-offset:.17em}}
li{{padding-bottom:.18em}}
@media print{{:root{{background:#fff}}main{{max-width:100%;padding:0}}header{{color:#142a45;background:#edf4fc}}.eyebrow{{color:#174b92}}figure,tr{{break-inside:avoid}}thead{{display:table-header-group}}th,td{{padding:4px;white-space:normal;font-size:9pt}}.table-wrap{{overflow:visible}}}}
</style>
</head>
<body><main>
<header><p class="eyebrow">VietLawAssist · Hồ sơ bảo vệ đồ án DUT</p>
<h1>Kết quả huấn luyện V2</h1>
<p>{escape(data['model'])} trên Tesla T4 · {config['train']} mẫu huấn luyện · {config['validation']} mẫu validation · seed {data['seed']} · {all_steps} cập nhật mỗi nhánh</p>
<p>Validation NLL giảm qua bốn mốc ở cả hai nhánh. Để kết luận về năng lực giải đề mới, cần chấm độc lập đầu ra pháp lý trên bộ đề tách họ và so sánh ghép cặp với đối chứng.</p></header>
<section aria-labelledby="overview"><h2 id="overview">Validation ở bước cuối</h2>
<div class="cards">
<article><strong>C3 · QLoRA-SFT</strong><p><span class="big">{c3:.6f}</span>NLL trên token đáp án</p><small>Giảm {d3:.6f} so với bước 28 · PPL {perplexity(c3):.4f}</small></article>
<article><strong>C4 · QLoRA-RAFT-SFT</strong><p><span class="big">{c4:.6f}</span>NLL trên token đáp án</p><small>Giảm {d4:.6f} so với bước 28 · PPL {perplexity(c4):.4f}</small></article>
</div>
<p>Cả hai nhánh bắt đầu từ cùng mô hình nền. C4 thêm đoạn nhiễu cho 427/448 mẫu huấn luyện. Hai nhánh sử dụng cùng tập validation sạch gồm {config['validation_supervised']:,} token đáp án.</p></section>
<section aria-labelledby="trajectory"><h2 id="trajectory">Diễn biến trong quá trình huấn luyện</h2>
<div class="plots">{plot_html}</div>
<p class="muted">NLL từng bước huấn luyện được tính trước khi cập nhật trọng số. Đường gradient biểu diễn chuẩn trước cắt và tốc độ học lấy theo giá trị tối ưu hóa thực dùng ở mỗi bước. {schedule_note}</p></section>
<section aria-labelledby="checkpoints"><h2 id="checkpoints">Đối chiếu từng checkpoint</h2>
<div class="table-wrap" tabindex="0" role="region" aria-label="Chỉ số theo checkpoint"><table>
<thead><tr><th>Nhánh</th><th>Bước</th><th>NLL validation</th><th>PPL validation</th><th>NLL cửa sổ train</th><th>PPL cửa sổ train</th><th>Chênh NLL</th><th>Token đáp án train</th></tr></thead>
<tbody>{nll_html}</tbody></table></div>
<p>PPL bằng exp(NLL trung bình trên token đáp án). NLL train của mỗi cửa sổ được gia quyền theo số token đáp án từng bước kể từ mốc validation trước. Chênh NLL lấy validation trừ giá trị train này. Việc đo khoảng cách khái quát hóa tại cùng checkpoint cần một lượt đánh giá bổ sung trên tập train ở chế độ đánh giá. Log hiện có cũng thiếu số token dự đoán đúng để tính token accuracy.</p></section>
<section aria-labelledby="resources"><h2 id="resources">Tài nguyên ghi trong biên nhận</h2>
<div class="table-wrap" tabindex="0" role="region" aria-label="Tài nguyên từng nhánh"><table>
<thead><tr><th>Nhánh</th><th>Thời gian lượt (phút)</th><th>Thời gian trình chạy (phút)</th><th>Đỉnh cấp phát (GiB)</th><th>Đỉnh dự trữ (GiB)</th><th>Gradient trung vị / cực đại</th><th>Bước vượt ngưỡng cắt</th><th>Token đáp án qua 2 epoch</th><th>Chênh số đo workspace (USD)</th></tr></thead>
<tbody>{resource_html}</tbody></table></div>
<p>Số đo Modal thuộc workspace. Hai khoảng đọc trùng {overlap:.2f} USD. Chênh từ lần đọc đầu tới lần cuối là {meter_span:.2f} USD. Phân bổ chi phí riêng từng tác vụ cần thêm dữ liệu tính cước chi tiết theo tác vụ.</p></section>
<section aria-labelledby="sources"><h2 id="sources">Minh chứng có thể đối chiếu</h2>
<p>Hai checkpoint bước 84 và 112 của mỗi nhánh được đưa vào danh sách so sánh (shortlist) theo NLL validation.</p>
<div class="table-wrap" tabindex="0" role="region" aria-label="Mã băm trọng số"><table>
<thead><tr><th>Nhánh</th><th>Bước</th><th>SHA-256 trọng số adapter</th></tr></thead>
<tbody>{proof_html}</tbody></table></div>
<ul><li>Cặp lượt <code>{escape(data['run_pair'])}</code></li>
<li>Revision mô hình nền <code>{escape(data['model_revision'])}</code></li>
<li>SHA-256 gói V2 <code>{escape(data['bundle_sha256'])}</code></li>
<li>Danh mục {coverage} tệp nguồn, số đo từng bước, giá trị gốc và cách tính trong <a href="training-evidence.json">training-evidence.json</a>.</li></ul>
</section>
</main></body></html>
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True, help="Thư mục .codex/vietlaw-v3 để đọc minh chứng")
    parser.add_argument("--pair-sha256", required=True, help="SHA-256 pair.json từ bàn giao")
    parser.add_argument("--output", type=Path, required=True, help="Thư mục xuất mới hoặc còn trống")
    args = parser.parse_args(argv)
    data = build_report(args.project_dir, args.pair_sha256)
    html = render(data)
    args.output.mkdir(parents=True, exist_ok=True)
    require(not any(args.output.iterdir()), "Cần thư mục xuất trống")
    with (args.output / "training-evidence.json").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False, sort_keys=False) + "\n")
    with (args.output / "index.html").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(html)
    print(f"Đã kiểm chứng {len(data['source_inventory'])} tệp nguồn và tạo {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
