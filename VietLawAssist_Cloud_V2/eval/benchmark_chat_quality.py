"""Evaluate visible Cloud V2 output through the real AUTO chat SSE endpoint."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx

from VietLawAssist_Cloud_V2.eval.external_judge import OFFICIAL_MODES
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_HOLDOUT_PATH, DEFAULT_SHA_PATH, verify_freeze
from VietLawAssist_Cloud_V2.eval.run_ablation import _percentile, select_holdout_items


async def probe_chat(client: httpx.AsyncClient, item: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    """Capture a complete isolated turn and classify failures before quality grading."""
    started = perf_counter()
    first_visible_ms = None
    answer_parts: list[str] = []
    errors: list[str] = []
    provenance: dict[str, Any] = {}
    telemetry: dict[str, Any] = {}
    anchor: dict[str, Any] | None = None
    http_status = None
    done = False
    body = {"query": item["question"], "archetype_mode": "AUTO", "stream": True}
    try:
        async with asyncio.timeout(timeout):
            async with client.stream("POST", "/api/v1/chat", json=body) as response:
                http_status = response.status_code
                if not response.is_success:
                    errors.append(f"HTTP_{http_status}")
                elif not response.headers.get("content-type", "").lower().startswith("text/event-stream"):
                    errors.append("UNEXPECTED_CONTENT_TYPE")
                else:
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            done = True
                            break
                        try:
                            event = json.loads(data)
                        except ValueError:
                            errors.append("MALFORMED_SSE")
                            continue
                        if not isinstance(event, dict):
                            errors.append("MALFORMED_SSE")
                            continue
                        event_type = event.get("type")
                        if event_type in {"answer", "answer_replace"}:
                            content = event.get("content")
                            if not isinstance(content, str):
                                errors.append("MALFORMED_ANSWER")
                                continue
                            if content.strip() and first_visible_ms is None:
                                first_visible_ms = round((perf_counter() - started) * 1000, 2)
                            if event_type == "answer_replace":
                                answer_parts = [content]
                            else:
                                answer_parts.append(content)
                        elif event_type == "provenance" and isinstance(event.get("data"), dict):
                            provenance = event["data"]
                        elif event_type == "telemetry" and isinstance(event.get("data"), dict):
                            telemetry = event["data"]
                        elif event_type == "symbolic_anchor":
                            anchor = {key: event[key] for key in ("status", "verdict", "citations") if key in event}
                        elif event_type == "error":
                            errors.append(str(event.get("code") or "SSE_ERROR"))
    except (TimeoutError, httpx.TimeoutException):
        errors.append("TIMEOUT")
    except httpx.HTTPError as exc:
        errors.append(type(exc).__name__)

    answer = "".join(answer_parts).strip()
    finish_reason = telemetry.get("finish_reason")
    answer_source = telemetry.get("answer_source")
    declared_outcome = telemetry.get("outcome")
    if finish_reason == "length" or declared_outcome in {"length", "truncated"}:
        outcome = "truncated"
    elif declared_outcome == "fallback" or (errors and answer and answer_source in {"evidence_only", "symbolic"}):
        outcome = "fallback"
    elif errors:
        outcome = "error"
    elif not done:
        outcome = "missing_done"
    elif declared_outcome == "error":
        outcome = "error"
    elif declared_outcome == "empty" or not answer:
        outcome = "empty"
    elif declared_outcome in {"answer", "answered", "completed"}:
        outcome = "unverified" if answer_source == "llm" and finish_reason != "stop" else "answer"
    elif declared_outcome in {"abstain", "clarification"}:
        outcome = declared_outcome
    else:
        outcome = "unverified"

    expected_abstain = bool(item.get("expect_abstain"))
    expected_clarification = bool(item.get("expect_clarification"))
    actual_abstain = done and not errors and outcome == "abstain"
    actual_clarification = done and not errors and outcome == "clarification"
    actual_answer = done and not errors and outcome == "answer"
    quality_scorable = (
        actual_answer
        or (actual_abstain and expected_abstain)
        or (actual_clarification and expected_clarification)
    )
    operational_pass = (
        (actual_abstain if expected_abstain else actual_clarification)
        if expected_abstain or expected_clarification
        else actual_answer
    )
    abstain = provenance.get("abstain")
    hits = [
        (hit["rank"], hit["doc_id"])
        for field in ("statutory_hits", "textbook_hits")
        for hit in (provenance.get(field) or ())
        if isinstance(hit, dict) and isinstance(hit.get("rank"), int) and isinstance(hit.get("doc_id"), str)
    ]
    hit_ids = [doc_id for _, doc_id in sorted(hits)]
    audit = telemetry.get("guardrail")
    citation_failures = []
    if isinstance(audit, dict):
        for citation in audit.get("citations") or ():
            if isinstance(citation, dict) and citation.get("verified") is False:
                citation_failures.append({
                    field: citation.get(field)
                    for field in ("law_code", "article_number", "clause_number", "reason")
                })
    return {
        "id": item["id"],
        "mode": item["mode"],
        "detected_mode": provenance.get("mode") or telemetry.get("mode"),
        "question": item["question"],
        "expected_citations": item.get("expected_citations", []),
        "expected_key_points": item.get("expected_key_points", []),
        "expect_abstain": expected_abstain,
        "expect_clarification": expected_clarification,
        "actual_abstain": actual_abstain,
        "abstain_reason": abstain.get("reason") if isinstance(abstain, dict) else None,
        "outcome": outcome,
        "finish_reason": finish_reason,
        "answer_source": answer_source,
        "quality_scorable": quality_scorable,
        "operational_pass": operational_pass,
        "done": done,
        "http_status": http_status,
        "error_codes": errors,
        "answer": answer,
        "symbolic_anchor": anchor,
        "retrieved_ids": hit_ids,
        "citation_failures": citation_failures,
        "corpus_sha256": provenance.get("corpus_sha256"),
        "raw_llm_used": actual_answer and bool(telemetry.get("raw_llm_used")),
        "ttft_ms": telemetry.get("ttft_ms"),
        "first_visible_ms": first_visible_ms,
        "total_ms": round((perf_counter() - started) * 1000, 2),
    }


async def run_chat_quality(
    *,
    client: httpx.AsyncClient,
    output_dir: Path,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
    sha_path: Path = DEFAULT_SHA_PATH,
    mini_gate: bool = False,
    timeout: float = 120.0,
    is_mock: bool = False,
    resume: bool = False,
) -> dict[str, Any]:
    """Write per-case outcomes and coverage. Legal scoring is a separate step."""
    freeze = verify_freeze(holdout_path, sha_path)
    if not freeze["matched"]:
        raise ValueError("Holdout digest mismatch. Use the SHA file for this exact version.")
    items = select_holdout_items(json.loads(holdout_path.read_text(encoding="utf-8"))["items"], mini_gate=mini_gate)
    if (
        not items
        or len({item["id"] for item in items}) != len(items)
        or any(item["mode"] not in OFFICIAL_MODES for item in items)
        or any(item.get("expect_abstain") and item.get("expect_clarification") for item in items)
    ):
        raise ValueError("Benchmark requires unique IDs, valid modes and one expected outcome per case.")

    output_dir.mkdir(parents=True, exist_ok=True)
    outputs_file = output_dir / "outputs.jsonl"
    rows: list[dict[str, Any]] = []
    done_ids: set[str] = set()
    if resume and outputs_file.exists():
        for line in outputs_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows.append(row)
                done_ids.add(row["id"])

    ready: dict[str, Any] = {}
    try:
        async with asyncio.timeout(timeout):
            response = await client.get("/health/ready")
            if response.is_success:
                payload = response.json()
                if isinstance(payload, dict):
                    ready = payload
    except (TimeoutError, httpx.HTTPError, ValueError):
        pass
    file_mode = "a" if resume else "x"
    with outputs_file.open(file_mode, encoding="utf-8", newline="\n") as output:
        for item in items:
            if item["id"] in done_ids:
                continue
            row = await probe_chat(client, item, timeout=timeout)
            rows.append(row)
            output.write(json.dumps(row, ensure_ascii=False) + "\n")
            output.flush()

    visible = [row["first_visible_ms"] for row in rows if row["operational_pass"] and row["first_visible_ms"] is not None]
    lm_expected = [
        row for row in rows
        if not row["expect_abstain"] and not row["expect_clarification"] and row["answer_source"] != "symbolic"
    ]
    abstain_tp = sum(row["expect_abstain"] and row["actual_abstain"] for row in rows)
    abstain_fp = sum(not row["expect_abstain"] and row["actual_abstain"] for row in rows)
    abstain_fn = sum(row["expect_abstain"] and not row["actual_abstain"] for row in rows)
    corpus_hashes = sorted({row["corpus_sha256"] for row in rows if row["corpus_sha256"]})
    mode_rows = {
        mode: [row for row in rows if row["mode"] == mode]
        for mode in dict.fromkeys(row["mode"] for row in rows)
    }
    llm = ready.get("cloud_llm") or {}
    meta = {
        "config": "LIVE_CHAT_AUTO",
        "scope": f"mini-gate-{len(items)}" if mini_gate else f"full-{len(items)}",
        "server_online": bool(ready.get("ready")),
        "is_mock": is_mock,
        "model": llm.get("model"),
        "holdout_sha256": freeze["actual_sha256"],
        "holdout_frozen_match": True,
        "corpus_sha256": corpus_hashes[0] if len(corpus_hashes) == 1 else None,
        "corpus_hashes": corpus_hashes,
        "total_items": len(rows),
        "raw_llm_rate": round(sum(row["raw_llm_used"] for row in lm_expected) / len(lm_expected), 4) if lm_expected else 0.0,
        "llm_expected_count": len(lm_expected),
        "quality_scorable_count": sum(row["quality_scorable"] for row in rows),
        "operational_pass_count": sum(row["operational_pass"] for row in rows),
        "mode_match_count": sum(row["mode"] == row["detected_mode"] for row in rows),
        "abstain_tp": abstain_tp,
        "abstain_fp": abstain_fp,
        "abstain_fn": abstain_fn,
        "outcome_counts": dict(Counter(row["outcome"] for row in rows)),
        "outcomes_by_mode": {
            mode: dict(Counter(row["outcome"] for row in subset)) for mode, subset in mode_rows.items()
        },
        "first_visible_p50_ms": _percentile(visible, 50),
        "first_visible_p95_ms": _percentile(visible, 95),
        "total_ms_p95": _percentile([row["total_ms"] for row in rows], 95),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    (output_dir / "run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8012")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--holdout", "--cases", dest="holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    parser.add_argument("--sha-file", type=Path, default=None)
    parser.add_argument("--mini-gate", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    sha_file = args.sha_file or args.holdout.with_suffix(".sha256")

    async def run() -> dict[str, Any]:
        async with httpx.AsyncClient(base_url=args.base_url, timeout=args.timeout) as client:
            return await run_chat_quality(
                client=client,
                output_dir=args.output_dir,
                holdout_path=args.holdout,
                sha_path=sha_file,
                mini_gate=args.mini_gate,
                timeout=args.timeout,
                resume=args.resume,
            )

    report = asyncio.run(run())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["operational_pass_count"] != report["total_items"])


if __name__ == "__main__":
    raise SystemExit(main())
