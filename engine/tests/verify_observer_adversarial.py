"""
Adversarial Stress Test and Boundary Verification Suite for Observability Dashboard (Port 8099).
Empirically challenges concurrency, boundaries, edge cases, and crash resilience.
"""

import asyncio
import statistics
import sys
import time
from typing import Any, Dict, List
import httpx

BASE_URL = "http://127.0.0.1:8099"


async def test_baseline_endpoints(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    results = []
    endpoints = [
        ("/health", 200, lambda r: r.json().get("status") == "healthy"),
        ("/api/observer/hardware", 200, lambda r: "cpu" in r.json() and "memory" in r.json()),
        ("/api/observer/network", 200, lambda r: "endpoints" in r.json() and "sockets" in r.json()),
        ("/api/observer/tokens", 200, lambda r: "llama_server" in r.json() and "hermes_tokens" in r.json()),
        ("/api/observer/agents", 200, lambda r: "hermes_profiles" in r.json() and "loop_supervisor" in r.json()),
        ("/api/observer/traces?limit=10", 200, lambda r: "traces" in r.json() and isinstance(r.json()["traces"], list)),
        ("/api/observer/logs?source=telemetry_events&tail=20", 200, lambda r: "log" in r.json() and "sources" in r.json()),
        ("/api/observer/stream?once=true", 200, lambda r: "data: " in r.text),
        ("/api/observer/export", 200, lambda r: "topology" in r.json()),
        ("/api/observer/snapshot", 200, lambda r: all(k in r.json() for k in ["hardware", "network", "tokens_and_speed", "agents", "topology", "traces"])),
    ]

    for path, expected_status, validator in endpoints:
        t0 = time.perf_counter()
        resp = await client.get(path, timeout=15.0)
        dur = round((time.perf_counter() - t0) * 1000, 2)
        valid = resp.status_code == expected_status and validator(resp)
        results.append({
            "test": f"Baseline GET {path}",
            "status_code": resp.status_code,
            "expected_status": expected_status,
            "latency_ms": dur,
            "valid": valid,
            "error": None if valid else f"Validation failed on {path}: status={resp.status_code}, snippet={resp.text[:120]}",
        })
    return results


async def stress_concurrency(
    client: httpx.AsyncClient,
    path: str,
    concurrency: int,
    test_name: str,
) -> Dict[str, Any]:
    async def single_request(i: int):
        t0 = time.perf_counter()
        try:
            r = await client.get(path, timeout=30.0)
            latency = (time.perf_counter() - t0) * 1000
            return r.status_code, latency, None
        except Exception as exc:
            latency = (time.perf_counter() - t0) * 1000
            return 0, latency, str(exc)

    t_start = time.perf_counter()
    tasks = [single_request(i) for i in range(concurrency)]
    responses = await asyncio.gather(*tasks)
    total_duration_sec = time.perf_counter() - t_start

    status_codes = [r[0] for r in responses]
    latencies = [r[1] for r in responses]
    errors = [r[2] for r in responses if r[2] is not None]
    success_count = sum(1 for sc in status_codes if sc == 200)

    return {
        "test": test_name,
        "concurrency": concurrency,
        "path": path,
        "total_duration_sec": round(total_duration_sec, 3),
        "success_count": success_count,
        "error_count": len(errors),
        "min_latency_ms": round(min(latencies), 2),
        "max_latency_ms": round(max(latencies), 2),
        "avg_latency_ms": round(statistics.mean(latencies), 2),
        "p95_latency_ms": round(sorted(latencies)[int(concurrency * 0.95)], 2),
        "errors": errors[:3],
    }


async def stress_mixed_traffic(client: httpx.AsyncClient) -> Dict[str, Any]:
    """Concurrent mixed request storm across multiple distinct endpoints simultaneously."""
    targets = [
        "/health",
        "/api/observer/traces?limit=25",
        "/api/observer/hardware",
        "/api/observer/network",
        "/api/observer/tokens",
        "/api/observer/agents",
        "/api/observer/snapshot",
    ] * 5  # 35 concurrent requests across 7 distinct endpoints

    async def single_req(url: str):
        t0 = time.perf_counter()
        try:
            r = await client.get(url, timeout=30.0)
            latency = (time.perf_counter() - t0) * 1000
            return url, r.status_code, latency, None
        except Exception as exc:
            latency = (time.perf_counter() - t0) * 1000
            return url, 0, latency, str(exc)

    t_start = time.perf_counter()
    tasks = [single_req(u) for u in targets]
    resps = await asyncio.gather(*tasks)
    total_duration = time.perf_counter() - t_start

    success_cnt = sum(1 for _, sc, _, _ in resps if sc == 200)
    latencies = [lat for _, _, lat, _ in resps]
    errors = [err for _, _, _, err in resps if err is not None]

    return {
        "test": "Mixed Endpoint Storm (35 concurrent requests across 7 endpoints)",
        "total_requests": len(targets),
        "success_count": success_cnt,
        "error_count": len(errors),
        "total_duration_sec": round(total_duration, 3),
        "avg_latency_ms": round(statistics.mean(latencies), 2),
        "p95_latency_ms": round(sorted(latencies)[int(len(targets) * 0.95)], 2),
        "errors": errors[:3],
    }


async def test_edge_cases(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    cases = [
        # 404 Non-existent endpoints
        {"method": "GET", "url": "/api/observer/nonexistent", "payload": None, "exp_status": 404, "name": "404 on unknown endpoint"},
        {"method": "GET", "url": "/admin/debug", "payload": None, "exp_status": 404, "name": "404 on admin route"},
        {"method": "GET", "url": "/static/../../secret.txt", "payload": None, "exp_status": 404, "name": "404 path traversal attempt"},
        # 422 Invalid query parameters (FastAPI validation boundaries)
        {"method": "GET", "url": "/api/observer/logs?tail=-1", "payload": None, "exp_status": 422, "name": "422 on negative tail limit"},
        {"method": "GET", "url": "/api/observer/logs?tail=99999", "payload": None, "exp_status": 422, "name": "422 on excessive tail limit (>1000)"},
        {"method": "GET", "url": "/api/observer/traces?limit=0", "payload": None, "exp_status": 422, "name": "422 on trace limit=0"},
        {"method": "GET", "url": "/api/observer/traces?limit=9999", "payload": None, "exp_status": 422, "name": "422 on excessive trace limit (>500)"},
        {"method": "GET", "url": "/api/observer/traces?limit=invalid_type", "payload": None, "exp_status": 422, "name": "422 on non-integer limit"},
        # 404 on missing session
        {"method": "GET", "url": "/api/observer/agent-session/nonexistent_profile/nonexistent_session", "payload": None, "exp_status": 404, "name": "404 on missing agent session"},
        # Non-existent log source: resilient 200 with error structure
        {"method": "GET", "url": "/api/observer/logs?source=nonexistent_log_source", "payload": None, "exp_status": 200, "name": "Resilient 200 with found=False on unknown log source"},
        # 405 Method Not Allowed
        {"method": "POST", "url": "/health", "payload": {}, "exp_status": 405, "name": "405 on POST to /health"},
        {"method": "PUT", "url": "/api/observer/snapshot", "payload": {}, "exp_status": 405, "name": "405 on PUT to /api/observer/snapshot"},
        {"method": "DELETE", "url": "/api/observer/traces", "payload": None, "exp_status": 405, "name": "405 on DELETE to /api/observer/traces"},
        # 422 Malformed Probe Requests
        {"method": "POST", "url": "/api/observer/probe/preflight", "payload": {}, "exp_status": 200, "name": "Preflight probe default body ({}) is allowed (defaults to 3b)"},
        {"method": "POST", "url": "/api/observer/probe/preflight", "payload": {"model_size": "999b"}, "exp_status": 422, "name": "422 on preflight invalid model_size regex"},
        {"method": "POST", "url": "/api/observer/probe/inference", "payload": {}, "exp_status": 422, "name": "422 on inference probe missing required query"},
        {"method": "POST", "url": "/api/observer/probe/inference", "payload": {"query": "test", "model_type": "invalid_model_xyz"}, "exp_status": 422, "name": "422 on inference probe invalid model_type"},
        # Ignored query noise
        {"method": "GET", "url": "/health?param1=noise&param2=123&test=true", "payload": None, "exp_status": 200, "name": "200 on health check with noise params"},
    ]

    results = []
    for case in cases:
        t0 = time.perf_counter()
        if case["method"] == "GET":
            resp = await client.get(case["url"], timeout=10.0)
        elif case["method"] == "POST":
            resp = await client.post(case["url"], json=case["payload"], timeout=10.0)
        elif case["method"] == "PUT":
            resp = await client.put(case["url"], json=case["payload"], timeout=10.0)
        elif case["method"] == "DELETE":
            resp = await client.delete(case["url"], timeout=10.0)
        else:
            continue
        latency = round((time.perf_counter() - t0) * 1000, 2)
        passed = resp.status_code == case["exp_status"]
        if case["url"] == "/api/observer/logs?source=nonexistent_log_source":
            passed = passed and (resp.json().get("log", {}).get("found") is False)

        results.append({
            "name": case["name"],
            "url": case["url"],
            "method": case["method"],
            "expected_status": case["exp_status"],
            "actual_status": resp.status_code,
            "latency_ms": latency,
            "passed": passed,
        })
    return results


async def main():
    print("=" * 70)
    print("ADVERSARIAL STRESS TEST & BOUNDARY VERIFICATION (SYSTEM X-RAY 8099)")
    print("=" * 70)

    async with httpx.AsyncClient(base_url=BASE_URL) as client:
        # Phase 1: Baseline Health & Endpoints
        print("\n--- PHASE 1: Baseline Endpoint Verification ---")
        baseline_res = await test_baseline_endpoints(client)
        for r in baseline_res:
            status_str = "PASS" if r["valid"] else "FAIL"
            print(f"[{status_str}] {r['test']}: HTTP {r['status_code']} (took {r['latency_ms']} ms)")
            if not r["valid"]:
                print(f"    Error: {r['error']}")

        # Phase 2: Concurrent Stress Test
        print("\n--- PHASE 2: High Concurrency Stress Testing ---")
        stress_configs = [
            ("/health", 30, "Concurrency 30x on /health"),
            ("/api/observer/traces?limit=40", 25, "Concurrency 25x on /api/observer/traces"),
            ("/api/observer/snapshot", 15, "Concurrency 15x on /api/observer/snapshot"),
        ]
        stress_results = []
        for path, conc, name in stress_configs:
            print(f"Launching {name}...")
            sres = await stress_concurrency(client, path, conc, name)
            stress_results.append(sres)
            print(f"  Result: {sres['success_count']}/{sres['concurrency']} passed ({sres['error_count']} errors) "
                  f"in {sres['total_duration_sec']}s. Latency: avg={sres['avg_latency_ms']}ms, "
                  f"p95={sres['p95_latency_ms']}ms, min={sres['min_latency_ms']}ms, max={sres['max_latency_ms']}ms")

        print("Launching Mixed Endpoint Storm...")
        mixed_res = await stress_mixed_traffic(client)
        print(f"  Result: {mixed_res['success_count']}/{mixed_res['total_requests']} passed ({mixed_res['error_count']} errors) "
              f"in {mixed_res['total_duration_sec']}s. Latency: avg={mixed_res['avg_latency_ms']}ms, p95={mixed_res['p95_latency_ms']}ms")

        # Phase 3: Adversarial Edge Cases & Boundary Limits
        print("\n--- PHASE 3: Adversarial Edge Cases & Boundary Validation ---")
        edge_results = await test_edge_cases(client)
        for er in edge_results:
            p_str = "PASS" if er["passed"] else "FAIL"
            print(f"[{p_str}] {er['name']} ({er['method']} {er['url']}) -> Expected {er['expected_status']}, Got {er['actual_status']} ({er['latency_ms']} ms)")

        # Phase 4: Post-Stress Survival Verification
        print("\n--- PHASE 4: Post-Stress Server Survival Check ---")
        t0 = time.perf_counter()
        resp = await client.get("/health", timeout=5.0)
        dur = round((time.perf_counter() - t0) * 1000, 2)
        survived = resp.status_code == 200 and resp.json().get("status") == "healthy"
        print(f"Post-Stress Health Check: HTTP {resp.status_code} ({dur} ms) -> {'ALIVE & HEALTHY' if survived else 'DEGRADED/DEAD'}")

    # Summary
    all_baseline_passed = all(r["valid"] for r in baseline_res)
    all_stress_passed = all(s["error_count"] == 0 and s["success_count"] == s["concurrency"] for s in stress_results) and (mixed_res["error_count"] == 0 and mixed_res["success_count"] == mixed_res["total_requests"])
    all_edge_passed = all(e["passed"] for e in edge_results)
    overall_success = all_baseline_passed and all_stress_passed and all_edge_passed and survived

    print("\n" + "=" * 70)
    print(f"OVERALL EMPIRICAL VERDICT: {'ALL TESTS PASSED - SYSTEM RESILIENT' if overall_success else 'FAILURES DETECTED'}")
    print("=" * 70)

    if not overall_success:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
