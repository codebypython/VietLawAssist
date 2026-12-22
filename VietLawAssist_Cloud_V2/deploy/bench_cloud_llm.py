"""Async benchmark tool for Cloud vLLM and VietLawAssist Cloud V2 SSE endpoints.

Supports:
  - `--target vllm`    : OpenAI-compatible `/v1/chat/completions` (streaming or non-streaming)
  - `--target backend` : VietLawAssist Cloud V2 `/api/v1/chat` 8-event SSE pipeline
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence

import httpx

LEGAL_PROBE_PROMPTS: List[Dict[str, str]] = [
    {
        "mode": "TRUE_FALSE",
        "query": "Nhận định sau đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
    },
    {
        "mode": "CRIMINAL_AGE",
        "query": "A sinh ngày 10/05/2009, ngày 01/06/2024 thực hiện hành vi cướp giật tài sản theo Khoản 1 Điều 171 BLHS 2015. A có phải chịu TNHS không?",
    },
    {
        "mode": "VPPL_ELEMENTS",
        "query": "Phân tích cấu thành vi phạm pháp luật khi B lái xe vượt đèn đỏ gây tai nạn làm hư hỏng tài sản của C trị giá 3 triệu đồng.",
    },
    {
        "mode": "QPPL_STRUCTURE",
        "query": "Xác định giả định, quy định, chế tài của quy phạm: Người nào cố ý gây thương tích cho người khác với tỷ lệ tổn thương cơ thể từ 11% đến 30% thì bị phạt cải tạo không giam giữ đến 3 năm hoặc phạt tù từ 6 tháng đến 3 năm.",
    },
]


@dataclass
class ProbeResult:
    run_index: int
    mode: str
    ok: bool
    ttft_ms: Optional[float]
    latency_ms: float
    completion_tokens: int
    chunk_count: int
    error: Optional[str] = None


def _percentile(values: Sequence[float], pct: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 2)
    frac = rank - lo
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * frac, 2)


async def _probe_vllm(
    client: httpx.AsyncClient,
    *,
    run_index: int,
    probe: Dict[str, str],
    base_url: str,
    model: str,
    api_key: str,
    max_tokens: int,
    stream: bool,
) -> ProbeResult:
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: Dict[str, Any] = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "Bạn là trợ lý pháp luật đại cương ĐHBK Đà Nẵng. Trả lời ngắn gọn, chính xác.",
            },
            {"role": "user", "content": probe["query"]},
        ],
        "temperature": 0.05,
        "max_tokens": max_tokens,
        "stream": stream,
    }
    if stream:
        payload["stream_options"] = {"include_usage": True}

    t0 = time.perf_counter()
    ttft_ms: Optional[float] = None
    completion_tokens = 0
    chunk_count = 0

    try:
        if not stream:
            resp = await client.post(url, headers=headers, json=payload)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if resp.status_code >= 400:
                return ProbeResult(
                    run_index=run_index,
                    mode=probe["mode"],
                    ok=False,
                    ttft_ms=None,
                    latency_ms=latency_ms,
                    completion_tokens=0,
                    chunk_count=0,
                    error=f"HTTP {resp.status_code}: {resp.text[:240]}",
                )
            data = resp.json()
            usage = data.get("usage") or {}
            completion_tokens = int(usage.get("completion_tokens") or 0)
            if completion_tokens == 0:
                choices = data.get("choices") or []
                if choices:
                    content = (choices[0].get("message") or {}).get("content") or ""
                    completion_tokens = max(1, len(content.split()))
            return ProbeResult(
                run_index=run_index,
                mode=probe["mode"],
                ok=True,
                ttft_ms=latency_ms,
                latency_ms=latency_ms,
                completion_tokens=completion_tokens,
                chunk_count=1,
            )

        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return ProbeResult(
                    run_index=run_index,
                    mode=probe["mode"],
                    ok=False,
                    ttft_ms=None,
                    latency_ms=latency_ms,
                    completion_tokens=0,
                    chunk_count=0,
                    error=f"HTTP {resp.status_code}: {body[:240]}",
                )

            async for raw_line in resp.aiter_lines():
                line = raw_line.strip()
                if not line or not line.startswith("data: "):
                    continue
                data_str = line[6:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    event = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                usage = event.get("usage")
                if isinstance(usage, dict) and usage.get("completion_tokens") is not None:
                    completion_tokens = int(usage["completion_tokens"])
                choices = event.get("choices") or []
                if choices:
                    delta = (choices[0].get("delta") or {}).get("content") or ""
                    if delta:
                        chunk_count += 1
                        if ttft_ms is None:
                            ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if completion_tokens == 0 and chunk_count > 0:
            completion_tokens = chunk_count
        return ProbeResult(
            run_index=run_index,
            mode=probe["mode"],
            ok=True,
            ttft_ms=ttft_ms if ttft_ms is not None else latency_ms,
            latency_ms=latency_ms,
            completion_tokens=completion_tokens,
            chunk_count=chunk_count,
        )
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ProbeResult(
            run_index=run_index,
            mode=probe["mode"],
            ok=False,
            ttft_ms=ttft_ms,
            latency_ms=latency_ms,
            completion_tokens=completion_tokens,
            chunk_count=chunk_count,
            error=str(exc),
        )


async def _probe_backend(
    client: httpx.AsyncClient,
    *,
    run_index: int,
    probe: Dict[str, str],
    base_url: str,
) -> ProbeResult:
    url = f"{base_url.rstrip('/')}/api/v1/chat"
    payload = {
        "query": probe["query"],
        "archetype_mode": probe["mode"],
        "stream": True,
    }
    t0 = time.perf_counter()
    ttft_ms: Optional[float] = None
    completion_tokens = 0
    chunk_count = 0
    sse_error: Optional[str] = None

    try:
        async with client.stream("POST", url, json=payload) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return ProbeResult(
                    run_index=run_index,
                    mode=probe["mode"],
                    ok=False,
                    ttft_ms=None,
                    latency_ms=latency_ms,
                    completion_tokens=0,
                    chunk_count=0,
                    error=f"HTTP {resp.status_code}: {body[:240]}",
                )

            async for raw_line in resp.aiter_lines():
                line = raw_line.strip()
                if not line or not line.startswith("data: "):
                    continue
                data_str = line[6:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    event = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                ev_type = event.get("type")
                if ev_type in ("think", "answer"):
                    chunk_count += 1
                    if ttft_ms is None:
                        ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                elif ev_type == "telemetry":
                    tel = event.get("data") or {}
                    completion_tokens = int(tel.get("completion_tokens") or completion_tokens)
                elif ev_type == "error":
                    sse_error = f"{event.get('code', 'SSE_ERROR')}: {event.get('message', '')}"

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if sse_error is not None:
            return ProbeResult(
                run_index=run_index,
                mode=probe["mode"],
                ok=False,
                ttft_ms=ttft_ms,
                latency_ms=latency_ms,
                completion_tokens=completion_tokens,
                chunk_count=chunk_count,
                error=sse_error,
            )
        if completion_tokens == 0 and chunk_count > 0:
            completion_tokens = chunk_count
        return ProbeResult(
            run_index=run_index,
            mode=probe["mode"],
            ok=True,
            ttft_ms=ttft_ms if ttft_ms is not None else latency_ms,
            latency_ms=latency_ms,
            completion_tokens=completion_tokens,
            chunk_count=chunk_count,
        )
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ProbeResult(
            run_index=run_index,
            mode=probe["mode"],
            ok=False,
            ttft_ms=ttft_ms,
            latency_ms=latency_ms,
            completion_tokens=completion_tokens,
            chunk_count=chunk_count,
            error=str(exc),
        )


def summarize_results(
    results: Sequence[ProbeResult],
    *,
    target: str,
    base_url: str,
    model: str,
    runs: int,
    concurrency: int,
    stream: bool,
) -> Dict[str, Any]:
    ok_rows = [r for r in results if r.ok]
    err_rows = [r for r in results if not r.ok]
    ttfts = [r.ttft_ms for r in ok_rows if r.ttft_ms is not None]
    latencies = [r.latency_ms for r in ok_rows]
    tok_rates = [
        r.completion_tokens / max(r.latency_ms / 1000.0, 0.001)
        for r in ok_rows
        if r.completion_tokens > 0
    ]
    total_tokens = sum(r.completion_tokens for r in ok_rows)

    return {
        "target": target,
        "base_url": base_url.rstrip("/"),
        "model": model,
        "runs": runs,
        "concurrency": concurrency,
        "stream": stream,
        "success_count": len(ok_rows),
        "error_count": len(err_rows),
        "ttft_p50_ms": _percentile(ttfts, 50.0),
        "ttft_p95_ms": _percentile(ttfts, 95.0),
        "latency_p50_ms": _percentile(latencies, 50.0),
        "latency_p95_ms": _percentile(latencies, 95.0),
        "mean_tok_per_sec": round(sum(tok_rates) / len(tok_rates), 2) if tok_rates else 0.0,
        "total_completion_tokens": total_tokens,
        "errors": [{"run_index": r.run_index, "mode": r.mode, "error": r.error} for r in err_rows],
        "results": [asdict(r) for r in results],
    }


async def run_benchmark(
    *,
    target: str = "vllm",
    base_url: str,
    model: str = "Qwen/Qwen2.5-7B-Instruct-AWQ",
    api_key: str = "",
    runs: int = 6,
    concurrency: int = 2,
    max_tokens: int = 256,
    timeout: float = 120.0,
    stream: bool = True,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> Dict[str, Any]:
    """Run concurrent latency/throughput probes against vLLM or Cloud V2 Backend."""
    if runs < 1 or concurrency < 1:
        raise ValueError("runs and concurrency must be >= 1")

    sem = asyncio.Semaphore(concurrency)
    client_kwargs: Dict[str, Any] = {
        "timeout": httpx.Timeout(connect=15.0, read=timeout, write=30.0, pool=10.0)
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    async with httpx.AsyncClient(**client_kwargs) as client:
        async def _worker(idx: int) -> ProbeResult:
            probe = LEGAL_PROBE_PROMPTS[idx % len(LEGAL_PROBE_PROMPTS)]
            async with sem:
                if target == "vllm":
                    return await _probe_vllm(
                        client,
                        run_index=idx,
                        probe=probe,
                        base_url=base_url,
                        model=model,
                        api_key=api_key,
                        max_tokens=max_tokens,
                        stream=stream,
                    )
                return await _probe_backend(
                    client,
                    run_index=idx,
                    probe=probe,
                    base_url=base_url,
                )

        rows = await asyncio.gather(*[_worker(i) for i in range(runs)])

    return summarize_results(
        rows,
        target=target,
        base_url=base_url,
        model=model,
        runs=runs,
        concurrency=concurrency,
        stream=stream,
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark Cloud vLLM or VietLawAssist Cloud V2 SSE.")
    parser.add_argument("--target", choices=["vllm", "backend"], default="vllm")
    parser.add_argument("--base-url", default=os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8000/v1"))
    parser.add_argument("--model", default=os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct-AWQ"))
    parser.add_argument("--api-key", default=os.getenv("VLLM_API_KEY", ""))
    parser.add_argument("--runs", type=int, default=6)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--no-stream", action="store_true")
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args(argv)

    summary = asyncio.run(
        run_benchmark(
            target=args.target,
            base_url=args.base_url,
            model=args.model,
            api_key=args.api_key,
            runs=args.runs,
            concurrency=args.concurrency,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
            stream=not args.no_stream,
        )
    )
    rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if summary["error_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
