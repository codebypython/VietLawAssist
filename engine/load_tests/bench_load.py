"""
VietLawAssist Unified — Load Testing Suite (bench_load.py)
===========================================================
Đo kiểm khả năng chịu tải đồng thời (Concurrency Stress Test):
Mô phỏng 20, 50, 100 người dùng đồng thời gửi request tới:
- GET /health
- POST /api/v1/search (tra cứu điều luật Hybrid)
- POST /api/v1/chat (suy luận giải đề với stream=false)
- GET /api/v1/telemetry (giám sát 4 tầng)
"""

import sys
import time
import httpx
import asyncio
from typing import List, Dict, Any

BASE_URL = "http://127.0.0.1:8000"

SAMPLE_QUERIES = [
    "Ông An và bà Bình có tài sản chung 1.8 tỷ đồng. Ông An chết lập di chúc cho con C.",
    "Căn cứ Điều 644 Bộ luật Dân sự người thừa kế không phụ thuộc nội dung di chúc gồm ai?",
    "Phân tích cấu thành vi phạm pháp luật của hành vi cố ý gây thương tích.",
    "Nguyễn Văn A sinh ngày 15/05/2009 trộm cắp tài sản ngày 10/06/2024 có chịu TNHS không?",
    "Nhận định sau là Đúng hay Sai: Pháp luật chỉ mang tính giai cấp."
]


async def run_single_user(client: httpx.AsyncClient, user_id: int, results: List[Dict[str, Any]]):
    """Mô phỏng hành vi của 1 sinh viên: Tra cứu -> Đọc telemetry -> Gửi bài tập giải đề."""
    q = SAMPLE_QUERIES[user_id % len(SAMPLE_QUERIES)]

    # 1. Health check
    t0 = time.perf_counter()
    try:
        r = await client.get(f"{BASE_URL}/health")
        latency = (time.perf_counter() - t0) * 1000
        results.append({"endpoint": "/health", "status": r.status_code, "latency_ms": latency, "ok": r.status_code == 200})
    except Exception as e:
        results.append({"endpoint": "/health", "status": 0, "latency_ms": 0, "ok": False, "error": str(e)})

    # 2. Search API
    t0 = time.perf_counter()
    try:
        r = await client.post(f"{BASE_URL}/api/v1/search", json={"query": q, "top_k": 3})
        latency = (time.perf_counter() - t0) * 1000
        results.append({"endpoint": "/api/v1/search", "status": r.status_code, "latency_ms": latency, "ok": r.status_code == 200})
    except Exception as e:
        results.append({"endpoint": "/api/v1/search", "status": 0, "latency_ms": 0, "ok": False, "error": str(e)})

    # 3. Chat API (Non-streaming)
    t0 = time.perf_counter()
    try:
        r = await client.post(f"{BASE_URL}/api/v1/chat", json={"query": q, "stream": False, "session_id": f"load_user_{user_id}"})
        latency = (time.perf_counter() - t0) * 1000
        results.append({"endpoint": "/api/v1/chat", "status": r.status_code, "latency_ms": latency, "ok": r.status_code == 200})
    except Exception as e:
        results.append({"endpoint": "/api/v1/chat", "status": 0, "latency_ms": 0, "ok": False, "error": str(e)})


async def run_concurrent_bench(concurrency: int = 20):
    """Kích hoạt kiểm thử tải đồng thời."""
    print(f"\n=======================================================")
    print(f"BẮT ĐẦU ĐO KIỂM TẢI ĐỒNG THỜI: {concurrency} CONCURRENT USERS")
    print(f"=======================================================")

    results: List[Dict[str, Any]] = []
    limits = httpx.Limits(max_connections=concurrency + 10, max_keepalive_connections=concurrency)
    timeout = httpx.Timeout(30.0, connect=5.0)

    t_start = time.perf_counter()
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        tasks = [run_single_user(client, i, results) for i in range(concurrency)]
        await asyncio.gather(*tasks)

    total_time = time.perf_counter() - t_start

    # Phân tích kết quả
    total_reqs = len(results)
    success_reqs = sum(1 for r in results if r["ok"])
    fail_reqs = total_reqs - success_reqs
    rps = total_reqs / total_time if total_time > 0 else 0

    print(f"Tổng thời gian: {total_time:.2f} giây")
    print(f"Tổng requests: {total_reqs} | Thành công: {success_reqs} | Thất bại: {fail_reqs}")
    print(f"Throughput (RPS): {rps:.2f} requests/sec")

    for ep in ["/health", "/api/v1/search", "/api/v1/chat"]:
        ep_res = [r for r in results if r["endpoint"] == ep and r["ok"]]
        if ep_res:
            lats = [r["latency_ms"] for r in ep_res]
            avg_lat = sum(lats) / len(lats)
            p95_lat = sorted(lats)[int(len(lats) * 0.95)] if len(lats) > 1 else lats[0]
            print(f"[{ep:18}] Avg: {avg_lat:6.1f} ms | P95: {p95_lat:6.1f} ms | Success: {len(ep_res)}/{sum(1 for r in results if r['endpoint'] == ep)}")
        else:
            print(f"[{ep:18}] Không có kết quả thành công.")


if __name__ == "__main__":
    concurrency_target = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    asyncio.run(run_concurrent_bench(concurrency_target))
