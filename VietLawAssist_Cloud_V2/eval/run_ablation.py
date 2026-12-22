"""Ablation Runner for VietLawAssist Cloud V2 (C1, C2, C3a, C3b, C4).

Supports:
- `--mini-gate` (deterministic 24 items = 3 per mode across 8 modes, preserving Abstain traps).
- Full 100-item Holdout V2 run.
- `--dry-run` / `--mock` for offline unit tests (explicitly marks `is_mock=True`, `server_online=False`).
- `--resume` to append only unfinished items after a Cloud tunnel disconnect.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from statistics import median
import sys
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence
from urllib.parse import urlsplit, urlunsplit

from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient, CloudLLMError
from VietLawAssist_Cloud_V2.backend.prompts import build_messages, resolve_temperature
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import build_symbolic_anchor
from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.eval.external_judge import OFFICIAL_MODES
from VietLawAssist_Cloud_V2.eval.freeze_holdout import (
    DEFAULT_DB_PATH,
    DEFAULT_HOLDOUT_PATH,
    DEFAULT_SHA_PATH,
    compute_file_sha256,
    verify_freeze,
)
from VietLawAssist_Cloud_V2.rag.abstain_gate import (
    AbstainDecision,
    AbstainReason,
    format_abstain_response,
)
from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DENSE_INDEX_DIR = _CLOUD_V2_ROOT / "runtime_data" / "indices"
DEFAULT_RUNS_DIR = _CLOUD_V2_ROOT / "eval" / "runs"

ABLATION_CONFIGS = ("C1", "C2", "C3a", "C3b", "C4")


class MockAblationLLMClient:
    """Offline deterministic mock client for unit tests (--dry-run / --mock)."""

    def __init__(self, model: str = "mock/qwen2.5-7b-offline") -> None:
        self.base_url = "mock://offline"
        self.model = model

    async def check_ready(self) -> Dict[str, Any]:
        return {
            "ready": False,
            "endpoint": self.base_url,
            "model": self.model,
            "served_models": [],
            "detail": "Offline mock client (--dry-run)",
        }

    async def stream_chat(
        self,
        *,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int = 2048,
    ) -> AsyncIterator[Dict[str, Any]]:
        user_q = messages[-1]["content"] if messages else ""
        text = (
            "<think>Phân tích câu hỏi theo ngữ cảnh được cung cấp.</think>\n"
            f"[MOCK_OUTPUT temp={temperature}] Câu trả lời mô phỏng cho: {user_q[:80]}"
        )
        yield {"type": "delta", "content": text}
        yield {"type": "usage", "prompt_tokens": 120, "completion_tokens": 35}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


def select_holdout_items(
    items: Sequence[Dict[str, Any]],
    *,
    mini_gate: bool = False,
) -> List[Dict[str, Any]]:
    """Select all 100 items or deterministic 24-item mini-gate (3 per mode, keeping abstain traps)."""
    if not mini_gate:
        return list(items)

    by_mode: Dict[str, List[Dict[str, Any]]] = {m: [] for m in OFFICIAL_MODES}
    for it in items:
        mode = str(it.get("mode", ""))
        if mode in by_mode:
            by_mode[mode].append(dict(it))

    selected: List[Dict[str, Any]] = []
    for m in OFFICIAL_MODES:
        pool = by_mode[m]
        traps = [x for x in pool if x.get("expect_abstain")]
        normals = [x for x in pool if not x.get("expect_abstain")]
        if traps:
            picked = normals[:2] + traps[:1]
        else:
            picked = pool[:3]
        selected.extend(picked)
    return selected


def _percentile(values: Sequence[float], q: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if q == 50:
        return round(float(median(ordered)), 2)
    idx = min(len(ordered) - 1, max(0, int(round((q / 100.0) * (len(ordered) - 1)))))
    return round(float(ordered[idx]), 2)


def _build_c1_messages(query: str) -> List[Dict[str, str]]:
    """C1 Zero-shot prompt without RAG evidence or Symbolic Anchor."""
    return [
        {
            "role": "system",
            "content": (
                "Bạn là trợ lý AI giải đáp câu hỏi môn Pháp luật Đại cương Việt Nam. "
                "Hãy trả lời ngắn gọn, chính xác và rõ ràng."
            ),
        },
        {"role": "user", "content": query},
    ]


def _build_c3a_legacy_bundle(
    store: CorpusStore,
    query: str,
    mode: ArchetypeMode,
) -> EvidenceBundle:
    """C3a V1 Legacy simulation: FTS-only top-3 context, no Abstain Gate, no Symbolic Anchor."""
    arts = store.search_fts_articles(query, top_k=2)
    tbs = store.search_fts_textbook(query, top_k=1)
    docs = arts + tbs
    ctx = RAGPipelineV2._format_context(docs) if docs else ""
    return EvidenceBundle(
        query=query,
        mode=mode,
        corpus_sha256=store.corpus_sha256,
        evidence=docs,
        abstain=AbstainDecision(
            should_abstain=False,
            reason=AbstainReason.PASS_EVIDENCE,
            message_vi="V1 Legacy FTS-only (Abstain Gate disabled).",
        ),
        missing_citations=[],
        formatted_context=ctx,
        telemetry={"legacy_v1_fts_only": True},
    )


async def _evaluate_one_item(
    *,
    item: Dict[str, Any],
    config: str,
    store: CorpusStore,
    rag_pipeline: Optional[RAGPipelineV2],
    llm_client: Any,
    max_tokens: int,
) -> Dict[str, Any]:
    mode = ArchetypeMode(item["mode"])
    query = item["question"]

    if config == "C1":
        temperature = 0.05 if mode != ArchetypeMode.FREE_CHAT else 0.4
        messages = _build_c1_messages(query)
        anchor = None
        actual_abstain = False
        abstain_reason = "DISABLED_C1"
        retrieved_ids: List[str] = []
    elif config == "C3a":
        temperature = 0.1
        bundle = _build_c3a_legacy_bundle(store, query, mode)
        anchor = None
        actual_abstain = False
        abstain_reason = "DISABLED_C3A"
        retrieved_ids = [d.doc_id for d in bundle.evidence]
        messages = build_messages(
            query=query,
            mode=mode,
            evidence_bundle=bundle,
            symbolic_anchor=None,
        )
    else:
        # C2, C3b, C4 all use full RAG V2 + Neuro-Symbolic V2 + 0.05/0.40 policy
        assert rag_pipeline is not None
        temperature = resolve_temperature(mode)
        t_ret = time.perf_counter()
        bundle = rag_pipeline.retrieve(query, mode=mode)
        actual_abstain = bool(bundle.abstain.should_abstain)
        abstain_reason = bundle.abstain.reason.value
        retrieved_ids = [d.doc_id for d in bundle.evidence]
        if actual_abstain:
            return {
                "id": item["id"],
                "mode": item["mode"],
                "config": config,
                "question": query,
                "expected_citations": item.get("expected_citations", []),
                "expected_key_points": item.get("expected_key_points", []),
                "expect_abstain": bool(item.get("expect_abstain", False)),
                "actual_abstain": True,
                "abstain_reason": abstain_reason,
                "abstain_short_circuited": True,
                "retrieved_ids": retrieved_ids,
                "symbolic_anchor": None,
                "temperature": temperature,
                "think": "",
                "answer": format_abstain_response(bundle.abstain, bundle.missing_citations),
                "raw_llm_used": False,
                "outcome": "abstain",
                "quality_scorable": bool(item.get("expect_abstain")),
                "finish_reason": None,
                "done": True,
                "ttft_ms": 0.0,
                "first_visible_ms": None,
                "total_ms": round((time.perf_counter() - t_ret) * 1000.0, 2),
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "error": None,
            }
        anchor = build_symbolic_anchor(mode, query)
        messages = build_messages(
            query=query,
            mode=mode,
            evidence_bundle=bundle,
            symbolic_anchor=anchor,
        )

    t0 = time.perf_counter()
    ttft_ms: Optional[float] = None
    fsm = ThinkStreamFSM()
    answer_parts: List[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    error_detail: Optional[str] = None
    first_visible_ms: Optional[float] = None
    finish_reason: Optional[str] = None
    upstream_done = False
    used_fallback = False

    try:
        async for chunk in llm_client.stream_chat(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            if chunk["type"] == "usage":
                prompt_tokens = int(chunk.get("prompt_tokens") or 0)
                completion_tokens = int(chunk.get("completion_tokens") or 0)
                continue
            if chunk["type"] == "finish":
                finish_reason = chunk.get("finish_reason")
                upstream_done = chunk.get("done") is True
                continue
            delta = chunk.get("content", "")
            if not delta:
                continue
            if ttft_ms is None:
                ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            for ch, seg in fsm.feed(delta):
                if ch == "think":
                    continue
                answer_parts.append(seg)
                if seg.strip() and first_visible_ms is None:
                    first_visible_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        for ch, seg in fsm.flush():
            if ch == "think":
                continue
            answer_parts.append(seg)
            if seg.strip() and first_visible_ms is None:
                first_visible_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    except CloudLLMError as exc:
        error_detail = exc.code
        if anchor is not None:
            used_fallback = True
            answer_parts.append(f"**Kết luận tất định (Symbolic Anchor):** {anchor['verdict']}")

    answer = "".join(answer_parts)
    if used_fallback:
        outcome = "fallback"
    elif error_detail:
        outcome = "error"
    elif finish_reason == "length":
        outcome = "truncated"
    elif not upstream_done:
        outcome = "missing_done"
    elif not answer.strip():
        outcome = "empty"
    elif finish_reason != "stop":
        outcome = "unverified"
    else:
        outcome = "answer"

    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "id": item["id"],
        "mode": item["mode"],
        "config": config,
        "question": query,
        "expected_citations": item.get("expected_citations", []),
        "expected_key_points": item.get("expected_key_points", []),
        "expect_abstain": bool(item.get("expect_abstain", False)),
        "actual_abstain": actual_abstain,
        "abstain_reason": abstain_reason,
        "abstain_short_circuited": False,
        "retrieved_ids": retrieved_ids,
        "symbolic_anchor": anchor,
        "temperature": temperature,
        "think": "",
        "answer": answer,
        "raw_llm_used": outcome == "answer",
        "outcome": outcome,
        "quality_scorable": outcome == "answer",
        "finish_reason": finish_reason,
        "done": upstream_done,
        "ttft_ms": ttft_ms if ttft_ms is not None else total_ms,
        "first_visible_ms": first_visible_ms,
        "total_ms": total_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "error": error_detail,
    }


def _source_fingerprint() -> str:
    """Bind resumes to the working tree implementation, including local edits."""
    digest = hashlib.sha256()
    paths = {Path(__file__).resolve()}
    for package in ("backend", "rag", "symbolic", "data", "contracts"):
        paths.update((_CLOUD_V2_ROOT / package).glob("*.py"))
    for path in sorted(paths):
        digest.update(path.relative_to(_CLOUD_V2_ROOT).as_posix().encode("utf-8"))
        digest.update(bytes.fromhex(compute_file_sha256(path)))
    return digest.hexdigest()


def _metadata_endpoint(endpoint: str) -> str:
    parsed = urlsplit(endpoint)
    return urlunsplit((parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], parsed.path, "", ""))


def _resume_rows(
    output_dir: Path,
    run_spec: Dict[str, Any],
    items: Sequence[Dict[str, Any]],
    *,
    resume: bool,
) -> Dict[str, Dict[str, Any]]:
    spec_path = output_dir / "run_spec.json"
    outputs_path = output_dir / "outputs.jsonl"
    if any((output_dir / filename).exists() for filename in ("run_spec.json", "run_meta.json", "outputs.jsonl")):
        if not resume:
            raise FileExistsError(f"Run directory already contains results: {output_dir}")
        if not spec_path.is_file() or json.loads(spec_path.read_text(encoding="utf-8")) != run_spec:
            raise ValueError("Cannot resume: evaluation fingerprint changed or run manifest is missing.")
    else:
        with spec_path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(run_spec, handle, ensure_ascii=False, indent=2)
            handle.write("\n")

    rows: Dict[str, Dict[str, Any]] = {}
    expected = {item["id"]: item for item in items}
    if outputs_path.is_file():
        for line in outputs_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            case_id = rec["id"]
            if (
                case_id in rows
                or case_id not in expected
                or rec.get("question") != expected[case_id]["question"]
                or rec.get("mode") != expected[case_id]["mode"]
                or rec.get("config") != run_spec["config"]
                or rec.get("run_fingerprint") != run_spec["fingerprint"]
            ):
                raise ValueError(f"Cannot resume: duplicate or incompatible result for {case_id}.")
            rows[case_id] = rec
    return rows


async def run_ablation_suite(
    *,
    config: str,
    output_dir: Path,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
    sha_path: Path = DEFAULT_SHA_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    dense_index_dir: Path = DEFAULT_DENSE_INDEX_DIR,
    endpoint: str = "http://127.0.0.1:8000/v1",
    model: str = "Qwen/Qwen2.5-7B-Instruct-AWQ",
    api_key: str = "",
    mini_gate: bool = False,
    load_neural_models: bool = False,
    dry_run: bool = False,
    resume: bool = False,
    max_tokens: int = 2048,
    timeout: float = 120.0,
    adapter_tag: Optional[str] = None,
    adapter_sha256: Optional[str] = None,
    model_sha256: Optional[str] = None,
    llm_client: Optional[Any] = None,
    corpus_store: Optional[CorpusStore] = None,
    rag_pipeline: Optional[RAGPipelineV2] = None,
) -> Dict[str, Any]:
    """Run ablation configuration over holdout_v2 and write outputs.jsonl + run_meta.json."""
    if config not in ABLATION_CONFIGS:
        raise ValueError(f"Unsupported config '{config}'. Expected one of {ABLATION_CONFIGS}")
    for name, value in (("model_sha256", model_sha256), ("adapter_sha256", adapter_sha256)):
        if value is not None and re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError(f"{name} must be a lowercase SHA-256 digest.")
    if resume and not dry_run and not model_sha256:
        raise ValueError("Resuming a live run requires --model-sha256 from the served model artifact.")

    holdout_data = json.loads(holdout_path.read_text(encoding="utf-8"))
    items = select_holdout_items(holdout_data["items"], mini_gate=mini_gate)
    if not items or len({item["id"] for item in items}) != len(items):
        raise ValueError("Ablation requires a non-empty holdout with unique case IDs.")
    holdout_sha = compute_file_sha256(holdout_path)
    freeze_info = verify_freeze(holdout_path, sha_path)
    if not freeze_info["matched"]:
        raise ValueError("Holdout digest mismatch. Use the SHA file for this exact version.")

    owns_store = corpus_store is None
    store = corpus_store or CorpusStore(db_path)

    try:
        index_sha256 = {}
        if rag_pipeline is not None:
            if resume:
                raise ValueError("Cannot resume an injected retrieval pipeline without an artifact fingerprint.")
            rag = rag_pipeline
        elif config in ("C2", "C3b", "C4"):
            dense_idx = None
            encoder = None
            reranker = None
            if load_neural_models and (dense_index_dir / "embeddings_bge_m3.npy").exists():
                dense_idx = DenseIndex.load(dense_index_dir, store.corpus_sha256)
                index_sha256 = {
                    name: compute_file_sha256(dense_index_dir / name)
                    for name in (DenseIndex.EMBEDDINGS_FILE, DenseIndex.META_FILE)
                }
                encoder = BgeM3Encoder()
                reranker = BgeRerankerV2M3()
            rag = RAGPipelineV2(store, dense_index=dense_idx, encoder=encoder, reranker=reranker)
        else:
            rag = None

        if llm_client is not None:
            client = llm_client
        elif dry_run:
            client = MockAblationLLMClient(model=model)
        else:
            client = CloudLLMClient(endpoint, model, api_key=api_key, timeout=timeout)

        is_mock = isinstance(client, MockAblationLLMClient) or dry_run
        active_endpoint = getattr(client, "base_url", endpoint)
        scope = f"mini-gate-{len(items)}" if mini_gate else f"full-{len(items)}"
        run_spec = {
            "version": 1,
            "config": config,
            "scope": scope,
            "model": getattr(client, "model", model),
            "model_sha256": model_sha256,
            "endpoint": _metadata_endpoint(active_endpoint),
            "endpoint_sha256": hashlib.sha256(active_endpoint.encode("utf-8")).hexdigest(),
            "holdout_sha256": holdout_sha,
            "holdout_frozen_match": bool(freeze_info.get("matched", False)),
            "corpus_sha256": store.corpus_sha256,
            "corpus_db_sha256": compute_file_sha256(store.db_path),
            "dense_index_sha256": index_sha256,
            "load_neural_models": load_neural_models,
            "injected_rag": rag_pipeline is not None,
            "is_mock": is_mock,
            "adapter_tag": adapter_tag,
            "adapter_sha256": adapter_sha256,
            "max_tokens": max_tokens,
            "timeout": timeout,
            "source_sha256": _source_fingerprint(),
        }
        run_spec["fingerprint"] = hashlib.sha256(
            json.dumps(run_spec, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        output_dir.mkdir(parents=True, exist_ok=True)
        outputs_path = output_dir / "outputs.jsonl"
        meta_path = output_dir / "run_meta.json"

        existing_rows = _resume_rows(output_dir, run_spec, items, resume=resume)

        ready_info = await client.check_ready()
        server_online = bool(ready_info.get("ready", False))
        started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        all_rows: List[Dict[str, Any]] = []
        mode_flag = "a" if (resume and outputs_path.exists()) else "x"
        with outputs_path.open(mode_flag, encoding="utf-8", newline="\n") as fh:
            for item in items:
                if item["id"] in existing_rows:
                    all_rows.append(existing_rows[item["id"]])
                    continue
                rec = await _evaluate_one_item(
                    item=item,
                    config=config,
                    store=store,
                    rag_pipeline=rag,
                    llm_client=client,
                    max_tokens=max_tokens,
                )
                rec["run_fingerprint"] = run_spec["fingerprint"]
                all_rows.append(rec)
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()

        finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        n_total = len(all_rows)
        abstain_short_circuit_count = sum(1 for r in all_rows if r.get("abstain_short_circuited"))
        non_abstained_total = sum(1 for r in all_rows if not r.get("abstain_short_circuited"))
        raw_count = sum(1 for r in all_rows if r.get("raw_llm_used"))
        raw_llm_rate = round(raw_count / non_abstained_total, 4) if non_abstained_total else 0.0
        abstain_count = sum(1 for r in all_rows if r.get("actual_abstain"))
        ttfts = [float(r["ttft_ms"]) for r in all_rows if r.get("raw_llm_used")]
        totals = [float(r["total_ms"]) for r in all_rows if r.get("raw_llm_used")]
        visible = [float(r["first_visible_ms"]) for r in all_rows if r.get("raw_llm_used") and r.get("first_visible_ms") is not None]

        tp = sum(1 for r in all_rows if r.get("expect_abstain") and r.get("actual_abstain"))
        fp = sum(1 for r in all_rows if not r.get("expect_abstain") and r.get("actual_abstain"))
        fn = sum(1 for r in all_rows if r.get("expect_abstain") and not r.get("actual_abstain"))

        run_meta = {
            "config": config,
            "scope": scope,
            "model": run_spec["model"],
            "endpoint": run_spec["endpoint"],
            "model_sha256": model_sha256,
            "run_fingerprint": run_spec["fingerprint"],
            "is_mock": is_mock,
            "server_online": server_online,
            "total_items": n_total,
            "non_abstained_items": non_abstained_total,
            "abstain_short_circuit_count": abstain_short_circuit_count,
            "raw_llm_count": raw_count,
            "raw_llm_rate": raw_llm_rate,
            "ttft_p50_ms": _percentile(ttfts, 50),
            "ttft_p95_ms": _percentile(ttfts, 95),
            "first_visible_p50_ms": _percentile(visible, 50),
            "first_visible_p95_ms": _percentile(visible, 95),
            "total_ms_p50": _percentile(totals, 50),
            "outcome_counts": dict(Counter(row["outcome"] for row in all_rows)),
            "quality_scorable_count": sum(row["quality_scorable"] for row in all_rows),
            "abstain_count": abstain_count,
            "abstain_rate": round(abstain_count / max(1, n_total), 4),
            "abstain_precision": round(tp / (tp + fp), 4) if (tp + fp) else 1.0,
            "abstain_recall": round(tp / (tp + fn), 4) if (tp + fn) else 1.0,
            "corpus_sha256": store.corpus_sha256,
            "holdout_sha256": holdout_sha,
            "holdout_frozen_match": bool(freeze_info.get("matched", False)),
            "adapter_tag": adapter_tag,
            "adapter_sha256": adapter_sha256,
            "started_at_utc": started_at,
            "finished_at_utc": finished_at,
        }
        meta_path.write_text(
            json.dumps(run_meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return run_meta
    finally:
        if owns_store:
            store.close()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run VietLawAssist Cloud V2 Ablation Evaluation.")
    parser.add_argument("--config", required=True, choices=ABLATION_CONFIGS)
    parser.add_argument("--mini-gate", action="store_true", help="Run 24-item Decision Gate (3 per mode)")
    parser.add_argument("--endpoint", default=os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8000/v1"))
    parser.add_argument("--model", default=os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct-AWQ"))
    parser.add_argument("--api-key", default=os.getenv("VLLM_API_KEY", ""))
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    parser.add_argument("--sha-file", type=Path, default=DEFAULT_SHA_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--dense-index-dir", type=Path, default=DEFAULT_DENSE_INDEX_DIR)
    parser.add_argument("--load-neural-models", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--dry-run", "--mock", dest="dry_run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--adapter-tag", type=str, default=None)
    parser.add_argument("--adapter-sha256", type=str, default=None)
    parser.add_argument("--model-sha256", type=str, default=None)
    args = parser.parse_args(argv)

    scope_tag = "mini24" if args.mini_gate else "full100"
    if args.resume and args.output_dir is None:
        parser.error("--resume requires the existing --output-dir")
    run_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    out_dir = args.output_dir or (DEFAULT_RUNS_DIR / f"{args.config}_{scope_tag}_{run_stamp}")

    meta = asyncio.run(
        run_ablation_suite(
            config=args.config,
            output_dir=out_dir,
            holdout_path=args.holdout,
            sha_path=args.sha_file,
            db_path=args.db,
            dense_index_dir=args.dense_index_dir,
            endpoint=args.endpoint,
            model=args.model,
            api_key=args.api_key,
            mini_gate=args.mini_gate,
            load_neural_models=args.load_neural_models,
            dry_run=args.dry_run,
            resume=args.resume,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
            adapter_tag=args.adapter_tag,
            adapter_sha256=args.adapter_sha256,
            model_sha256=args.model_sha256,
        )
    )
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
