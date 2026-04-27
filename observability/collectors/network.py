"""
Real-time Network Traffic, TCP Socket Bindings, Service Endpoint Probes & PM2 Collector.
Measures real loopback HTTP latencies, TCP connection states, and Windows NIC throughput
without fabricating any packets or synthetic bandwidth numbers.
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from observability.config import ObserverPaths

_NET_LOCK = threading.Lock()
_LAST_NET_SAMPLE: Optional[tuple[float, int, int]] = None
_LAST_NET_RATES: tuple[Optional[float], Optional[float]] = (None, None)
_LAST_PM2_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

SYSTEM_PORTS = {
    8000: "PBL6 FastAPI Backend",
    8088: "llama-server.exe (GGUF)",
    20128: "9Router Hub",
    8787: "Headroom AST Sidecar",
    5173: "PBL6 Vite Dev UI",
    8099: "System Observer Console",
}


def _read_hermes_router_key(paths: ObserverPaths) -> Optional[str]:
    env_file = paths.hermes_home / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("OPENAI_API_KEY="):
                val = line.split("=", 1)[1].strip()
                if val:
                    return val
    return None


def probe_http_endpoint(
    name: str,
    url: str,
    port: int,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 1.0,
) -> dict[str, Any]:
    """Perform a live HTTP GET probe measuring real latency in milliseconds."""
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            elapsed = round((time.perf_counter() - t0) * 1000, 2)
            raw_body = resp.read().decode("utf-8", errors="replace")
            parsed: Any = None
            try:
                parsed = json.loads(raw_body)
            except Exception:
                parsed = raw_body[:300]
            return {
                "name": name,
                "port": port,
                "url": url,
                "online": resp.status in (200, 204),
                "status_code": resp.status,
                "latency_ms": elapsed,
                "error": None,
                "detail": parsed,
            }
    except urllib.error.HTTPError as exc:
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "name": name,
            "port": port,
            "url": url,
            "online": exc.code < 500,
            "status_code": exc.code,
            "latency_ms": elapsed,
            "error": f"HTTP {exc.code}: {exc.reason}",
            "detail": None,
        }
    except Exception as exc:
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "name": name,
            "port": port,
            "url": url,
            "online": False,
            "status_code": None,
            "latency_ms": elapsed,
            "error": str(exc),
            "detail": None,
        }


def probe_all_services(paths: ObserverPaths, observer_port: int = 8099) -> list[dict[str, Any]]:
    """Probe all 4 core ecosystem services + Headroom /stats when live."""
    r_key = _read_hermes_router_key(paths)
    r_headers = {"Authorization": f"Bearer {r_key}"} if r_key else {}

    pbl6_url = os.getenv("VIETLAW_API_URL", "http://127.0.0.1:8000")
    gguf_url = os.getenv("VIETLAW_GGUF_URL", "http://127.0.0.1:8088")
    router_url = os.getenv("NINE_ROUTER_URL", "http://127.0.0.1:20128")
    headroom_url = os.getenv("HEADROOM_URL", "http://127.0.0.1:8787")

    probe_specs = [
        ("PBL6 FastAPI", f"{pbl6_url}/health", 8000, None),
        ("llama-server.exe", f"{gguf_url}/health", 8088, None),
        ("9Router Hub", f"{router_url}/v1/models", 20128, r_headers),
        ("Headroom Sidecar", f"{headroom_url}/livez", 8787, None),
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        probes = list(
            pool.map(
                lambda spec: probe_http_endpoint(spec[0], spec[1], spec[2], headers=spec[3], timeout=0.45),
                probe_specs,
            )
        )

    # Normalize 9Router model count summary without dumping raw huge objects
    router_probe = probes[2]
    if isinstance(router_probe.get("detail"), dict) and isinstance(router_probe["detail"].get("data"), list):
        models = router_probe["detail"]["data"]
        router_probe["detail"] = {
            "models_count": len(models),
            "sample_ids": [m.get("id") for m in models[:8] if isinstance(m, dict)],
        }

    # If llama-server is online, also check /slots if exposed
    if probes[1]["online"]:
        slots_probe = probe_http_endpoint("llama-server slots", f"{gguf_url}/slots", 8088)
        if slots_probe["online"] and isinstance(slots_probe.get("detail"), list):
            probes[1]["slots"] = slots_probe["detail"]

    # If Headroom is online, attach live /stats
    if probes[3]["online"]:
        stats_probe = probe_http_endpoint("Headroom stats", f"{headroom_url}/stats", 8787)
        if stats_probe["online"]:
            probes[3]["stats"] = stats_probe["detail"]

    return probes


def _get_pid_name_map() -> dict[int, str]:
    if sys.platform != "win32":
        return {}
    mapping: dict[int, str] = {}
    try:
        res = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 2 and parts[1].isdigit():
                    mapping[int(parts[1])] = parts[0]
    except Exception:
        pass
    return mapping


def get_tcp_connections() -> dict[str, Any]:
    """Read live TCP sockets via netstat -ano -p tcp and map to process names."""
    pid_names = _get_pid_name_map()
    state_counts: dict[str, int] = {}
    system_sockets: list[dict[str, Any]] = []
    external_established: list[dict[str, Any]] = []

    try:
        res = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                line = line.strip()
                if not line.startswith("TCP"):
                    continue
                parts = line.split()
                if len(parts) < 5:
                    continue
                local_addr, remote_addr, state, pid_str = parts[1], parts[2], parts[3], parts[4]
                pid = int(pid_str) if pid_str.isdigit() else 0
                proc_name = pid_names.get(pid, "unknown")
                state_counts[state] = state_counts.get(state, 0) + 1

                l_port = _extract_port(local_addr)
                r_port = _extract_port(remote_addr)

                if l_port in SYSTEM_PORTS or r_port in SYSTEM_PORTS:
                    system_sockets.append(
                        {
                            "service": SYSTEM_PORTS.get(l_port) or SYSTEM_PORTS.get(r_port),
                            "local": local_addr,
                            "remote": remote_addr,
                            "local_port": l_port,
                            "remote_port": r_port,
                            "state": state,
                            "pid": pid,
                            "process": proc_name,
                        }
                    )
                elif state == "ESTABLISHED" and not _is_loopback(remote_addr):
                    external_established.append(
                        {
                            "local": local_addr,
                            "remote": remote_addr,
                            "local_port": l_port,
                            "remote_port": r_port,
                            "state": state,
                            "pid": pid,
                            "process": proc_name,
                        }
                    )
    except Exception as exc:
        return {"error": str(exc), "state_counts": {}, "system_sockets": [], "external_established": []}

    return {
        "state_counts": state_counts,
        "system_sockets": system_sockets,
        "external_established": external_established[:40],
        "source": "netstat -ano -p tcp + tasklist",
    }


def _extract_port(addr: str) -> int:
    if ":" not in addr:
        return 0
    tail = addr.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def _is_loopback(addr: str) -> bool:
    return addr.startswith("127.0.0.1:") or addr.startswith("[::1]:") or addr.startswith("0.0.0.0:")


def get_interface_throughput() -> dict[str, Any]:
    """Read real OS network interface byte counters and compute live RX/TX delta throughput."""
    global _LAST_NET_SAMPLE, _LAST_NET_RATES
    now = time.time()
    rx_bytes = 0
    tx_bytes = 0
    rx_packets = 0
    tx_packets = 0
    adapters: list[dict[str, Any]] = []
    source = "netstat -e"

    # Prefer Get-NetAdapterStatistics on Windows for per-NIC breakdown; fallback to netstat -e
    if sys.platform == "win32":
        try:
            ps = (
                "Get-NetAdapterStatistics | "
                "Select-Object Name,ReceivedBytes,SentBytes,ReceivedUnicastPackets,SentUnicastPackets | "
                "ConvertTo-Json -Compress"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4,
            )
            if res.returncode == 0 and res.stdout.strip():
                raw = json.loads(res.stdout.strip())
                rows = raw if isinstance(raw, list) else [raw]
                for r in rows:
                    rb = int(r.get("ReceivedBytes") or 0)
                    sb = int(r.get("SentBytes") or 0)
                    rp = int(r.get("ReceivedUnicastPackets") or 0)
                    sp = int(r.get("SentUnicastPackets") or 0)
                    rx_bytes += rb
                    tx_bytes += sb
                    rx_packets += rp
                    tx_packets += sp
                    adapters.append(
                        {
                            "name": str(r.get("Name") or "NIC"),
                            "rx_mb": round(rb / (1024 * 1024), 2),
                            "tx_mb": round(sb / (1024 * 1024), 2),
                            "rx_packets": rp,
                            "tx_packets": sp,
                        }
                    )
                source = "PowerShell Get-NetAdapterStatistics"
        except Exception:
            pass

    if not adapters:
        try:
            res = subprocess.run(
                ["netstat", "-e"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    nums = re.findall(r"\b\d+\b", line)
                    if "bytes" in line.lower() and len(nums) >= 2:
                        rx_bytes = int(nums[0])
                        tx_bytes = int(nums[1])
                    elif "unicast" in line.lower() and len(nums) >= 2:
                        rx_packets = int(nums[0])
                        tx_packets = int(nums[1])
        except Exception:
            pass

    rx_bps: Optional[float] = None
    tx_bps: Optional[float] = None
    with _NET_LOCK:
        if _LAST_NET_SAMPLE is not None:
            prev_t, prev_rx, prev_tx = _LAST_NET_SAMPLE
            dt = now - prev_t
            if dt > 0.25 and rx_bytes >= prev_rx and tx_bytes >= prev_tx:
                rx_bps = round((rx_bytes - prev_rx) / dt, 1)
                tx_bps = round((tx_bytes - prev_tx) / dt, 1)
                _LAST_NET_RATES = (rx_bps, tx_bps)
                _LAST_NET_SAMPLE = (now, rx_bytes, tx_bytes)
            else:
                rx_bps, tx_bps = _LAST_NET_RATES
        else:
            _LAST_NET_SAMPLE = (now, rx_bytes, tx_bytes)

    return {
        "total_rx_mb": round(rx_bytes / (1024 * 1024), 2),
        "total_tx_mb": round(tx_bytes / (1024 * 1024), 2),
        "rx_packets": rx_packets,
        "tx_packets": tx_packets,
        "rx_bytes_per_sec": rx_bps,
        "tx_bytes_per_sec": tx_bps,
        "adapters": adapters,
        "source": source,
    }


def get_pm2_processes(paths: ObserverPaths) -> dict[str, Any]:
    """Query PM2 daemon status safely without blocking."""
    pm2_cmd = shutil.which("pm2.cmd") or shutil.which("pm2")
    if not pm2_cmd:
        return {"available": False, "apps": [], "note": "pm2 not found in PATH"}
    try:
        env = os.environ.copy()
        env["PM2_HOME"] = str(paths.pm2_home)
        res = subprocess.run([pm2_cmd, "jlist"], capture_output=True, text=True, timeout=4, env=env)
        if res.returncode == 0:
            for line in reversed(res.stdout.splitlines()):
                s = line.strip()
                if s.startswith("[") and s.endswith("]"):
                    apps = json.loads(s)
                    return {
                        "available": True,
                        "apps": [
                            {
                                "name": a.get("name"),
                                "status": (a.get("pm2_env") or {}).get("status"),
                                "pid": a.get("pid"),
                                "restarts": (a.get("pm2_env") or {}).get("restart_time", 0),
                                "memory_mb": round(((a.get("monit") or {}).get("memory", 0)) / (1024 * 1024), 1),
                                "cpu_pct": (a.get("monit") or {}).get("cpu", 0),
                            }
                            for a in apps
                        ],
                    }
    except Exception as exc:
        return {"available": False, "apps": [], "note": str(exc)}
    return {"available": True, "apps": [], "note": "No active PM2 processes"}


def collect_network_snapshot(paths: ObserverPaths, pm2_cache_ttl: float = 0.0) -> dict[str, Any]:
    """Collect all real network endpoints, TCP sockets, interface counters, and PM2 state."""
    now = time.time()
    pm2_key = str(paths.pm2_home)
    cached_pm2 = _LAST_PM2_CACHE.get(pm2_key)
    use_cached_pm2 = pm2_cache_ttl > 0 and cached_pm2 is not None and (now - cached_pm2[0]) < pm2_cache_ttl

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_endpoints = pool.submit(probe_all_services, paths)
        f_sockets = pool.submit(get_tcp_connections)
        f_throughput = pool.submit(get_interface_throughput)
        f_pm2 = None if use_cached_pm2 else pool.submit(get_pm2_processes, paths)

        pm2_data = cached_pm2[1] if f_pm2 is None else f_pm2.result()
        if f_pm2 is not None:
            _LAST_PM2_CACHE[pm2_key] = (now, pm2_data)

        return {
            "collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "endpoints": f_endpoints.result(),
            "sockets": f_sockets.result(),
            "throughput": f_throughput.result(),
            "pm2": pm2_data,
        }
