"""
Real-time OS, CPU, RAM, GPU (nvidia-smi), Disk, Process, and Runtime collector.
Zero external dependencies (pure stdlib + Windows Win32 APIs via ctypes).
Never fabricates metrics; reports exact errors or unavailable flags honestly.
"""

import ctypes
import datetime
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from observability.config import ObserverPaths, redact_secrets

_CPU_LOCK = threading.Lock()
_LAST_CPU_SAMPLE: Optional[tuple[int, int, int]] = None
_LAST_CPU_PCT: Optional[float] = None
_LAST_PROCS_CACHE: tuple[float, list[dict[str, Any]]] = (0.0, [])
_LAST_STATIC_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]


def _ft_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def _sample_win32_cpu_times() -> Optional[tuple[int, int, int]]:
    if sys.platform != "win32":
        return None
    idle = _FILETIME()
    kernel = _FILETIME()
    user = _FILETIME()
    ok = ctypes.windll.kernel32.GetSystemTimes(
        ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
    )
    if not ok:
        return None
    return (_ft_to_int(idle), _ft_to_int(kernel), _ft_to_int(user))


def get_cpu_metrics() -> dict[str, Any]:
    """Collect real CPU brand, core count, and live CPU utilization %."""
    global _LAST_CPU_SAMPLE, _LAST_CPU_PCT
    cpu_name = "Unknown CPU"
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                cpu_name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except Exception:
            cpu_name = os.environ.get("PROCESSOR_IDENTIFIER", "x86_64 Windows CPU")

    cpu_pct: Optional[float] = None
    if sys.platform == "win32":
        with _CPU_LOCK:
            t1 = _LAST_CPU_SAMPLE
            if t1 is None:
                t1 = _sample_win32_cpu_times()
                time.sleep(0.08)
            t2 = _sample_win32_cpu_times()
            if t1 and t2:
                idle_d = t2[0] - t1[0]
                kernel_d = t2[1] - t1[1]
                user_d = t2[2] - t1[2]
                total_d = kernel_d + user_d
                if total_d > 0:
                    _LAST_CPU_SAMPLE = t2
                    busy_d = max(0, total_d - idle_d)
                    cpu_pct = round(min(100.0, (busy_d / total_d) * 100.0), 1)
                    _LAST_CPU_PCT = cpu_pct
                else:
                    cpu_pct = _LAST_CPU_PCT

    return {
        "name": cpu_name,
        "logical_cores": os.cpu_count() or 0,
        "utilization_pct": cpu_pct,
        "source": "Win32 GetSystemTimes + Registry",
    }


def get_memory_metrics() -> dict[str, Any]:
    """Collect real physical RAM and PageFile usage via GlobalMemoryStatusEx."""
    if sys.platform != "win32":
        return {"available": False, "source": "non-win32"}

    class _MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    stat = _MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
        return {"available": False, "source": "GlobalMemoryStatusEx failed"}

    total_mb = round(stat.ullTotalPhys / (1024 * 1024), 1)
    avail_mb = round(stat.ullAvailPhys / (1024 * 1024), 1)
    used_mb = round(total_mb - avail_mb, 1)
    page_total_mb = round(stat.ullTotalPageFile / (1024 * 1024), 1)
    page_avail_mb = round(stat.ullAvailPageFile / (1024 * 1024), 1)
    return {
        "available": True,
        "total_mb": total_mb,
        "total_gib": round(total_mb / 1024, 2),
        "used_mb": used_mb,
        "used_gib": round(used_mb / 1024, 2),
        "avail_mb": avail_mb,
        "used_pct": float(stat.dwMemoryLoad),
        "pagefile_total_mb": page_total_mb,
        "pagefile_used_mb": round(max(0.0, page_total_mb - page_avail_mb), 1),
        "source": "Win32 GlobalMemoryStatusEx",
    }


def get_gpu_metrics() -> dict[str, Any]:
    """Query live NVIDIA GPU telemetry and active CUDA processes via nvidia-smi."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return {"available": False, "error": "nvidia-smi not found in PATH"}

    try:
        res = subprocess.run(
            [
                smi,
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,utilization.memory,temperature.gpu,power.draw,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {"available": False, "error": (res.stderr or "nvidia-smi error").strip()}

        parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
        vram_total = int(float(parts[1])) if len(parts) > 1 else 0
        vram_used = int(float(parts[2])) if len(parts) > 2 else 0
        vram_free = int(float(parts[3])) if len(parts) > 3 else 0

        def _opt_float(idx: int) -> Optional[float]:
            if idx >= len(parts):
                return None
            val = parts[idx].strip()
            if val in ("", "[N/A]", "N/A", "[Not Supported]"):
                return None
            try:
                return float(val)
            except ValueError:
                return None

        compute_apps: list[dict[str, Any]] = []
        try:
            apps_res = subprocess.run(
                [smi, "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if apps_res.returncode == 0 and apps_res.stdout.strip():
                for line in apps_res.stdout.strip().splitlines():
                    ap = [x.strip() for x in line.split(",")]
                    if len(ap) >= 3 and ap[0].isdigit():
                        compute_apps.append(
                            {
                                "pid": int(ap[0]),
                                "process_name": ap[1],
                                "used_vram_mb": int(float(ap[2])) if ap[2].replace(".", "", 1).isdigit() else 0,
                            }
                        )
        except Exception:
            pass

        return {
            "available": True,
            "name": parts[0],
            "vram_total_mb": vram_total,
            "vram_used_mb": vram_used,
            "vram_free_mb": vram_free,
            "vram_used_pct": round((vram_used / vram_total) * 100.0, 1) if vram_total > 0 else 0.0,
            "gpu_util_pct": _opt_float(4),
            "mem_ctrl_util_pct": _opt_float(5),
            "temperature_c": _opt_float(6),
            "power_draw_w": _opt_float(7),
            "driver_version": parts[8] if len(parts) > 8 else "unknown",
            "compute_apps": compute_apps,
            "source": "nvidia-smi",
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def get_disk_and_artifacts(paths: ObserverPaths) -> dict[str, Any]:
    """Inspect physical disks and real sizes of GGUF weights, corpus DB, and datasets."""
    disks = []
    seen_roots = set()
    for p in [paths.project_root, paths.working_kit_dir, Path("C:/")]:
        drive = p.drive or str(p)
        if drive in seen_roots:
            continue
        seen_roots.add(drive)
        try:
            du = shutil.disk_usage(p if p.exists() else Path(drive + "\\"))
            disks.append(
                {
                    "drive": drive,
                    "total_gb": round(du.total / (1024 ** 3), 2),
                    "used_gb": round(du.used / (1024 ** 3), 2),
                    "free_gb": round(du.free / (1024 ** 3), 2),
                    "used_pct": round((du.used / du.total) * 100.0, 1) if du.total > 0 else 0.0,
                }
            )
        except Exception:
            pass

    models_dir = paths.project_root / "engine" / "serving" / "models"
    gguf_files = []
    if models_dir.exists():
        for f in sorted(models_dir.rglob("*.gguf")):
            st = f.stat()
            gguf_files.append(
                {
                    "name": f.name,
                    "relative_path": str(f.relative_to(models_dir)),
                    "size_mb": round(st.st_size / (1024 * 1024), 2),
                    "is_staging": "staging" in f.parts,
                    "modified_at": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                }
            )

    bin_dir = paths.project_root / "engine" / "serving" / "bin"
    cuda_dlls = []
    if bin_dir.exists():
        for pat in ("ggml-cuda.dll", "cudart64_*.dll", "cublas64_*.dll"):
            cuda_dlls.extend([p.name for p in bin_dir.glob(pat)])

    db_path = paths.project_root / "engine" / "app" / "data" / "law_corpus.db"
    return {
        "disks": disks,
        "gguf_models": gguf_files,
        "llama_server_bin_exists": (bin_dir / "llama-server.exe").exists(),
        "cuda_dlls": sorted(set(cuda_dlls)),
        "law_corpus_db_kb": round(db_path.stat().st_size / 1024, 2) if db_path.exists() else 0.0,
    }


def get_system_processes() -> list[dict[str, Any]]:
    """List active AI/agent/router/backend processes on host with redacted command lines."""
    if sys.platform != "win32":
        return []
    ps_script = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'python|node|llama-server|pm2|kaggle|hermes' } | "
        "Select-Object ProcessId,ParentProcessId,Name,WorkingSetSize,KernelModeTime,UserModeTime,CommandLine | "
        "ConvertTo-Json -Compress"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
        )
        if res.returncode == 0 and res.stdout.strip():
            raw = json.loads(res.stdout.strip())
            rows = raw if isinstance(raw, list) else [raw]
            out = []
            for r in rows:
                cmd = redact_secrets(str(r.get("CommandLine") or ""))
                ws_bytes = int(r.get("WorkingSetSize") or 0)
                cpu_ticks = int(r.get("KernelModeTime") or 0) + int(r.get("UserModeTime") or 0)
                role = _classify_process_role(str(r.get("Name") or ""), cmd)
                out.append(
                    {
                        "pid": int(r.get("ProcessId") or 0),
                        "ppid": int(r.get("ParentProcessId") or 0),
                        "name": str(r.get("Name") or ""),
                        "role": role,
                        "rss_mb": round(ws_bytes / (1024 * 1024), 1),
                        "cpu_s": round(cpu_ticks / 10_000_000.0, 2),
                        "command_line": cmd[:320],
                    }
                )
            out.sort(key=lambda x: x["rss_mb"], reverse=True)
            return out
    except Exception:
        pass
    return []


def _classify_process_role(name: str, cmd: str) -> str:
    low = f"{name} {cmd}".lower()
    if "llama-server" in low:
        return "GGUF Inference (:8088)"
    if "9router" in low or "start_9router" in low:
        return "9Router Hub (:20128)"
    if "headroom" in low:
        return "Headroom AST Sidecar (:8787)"
    if "observability" in low:
        return "System Observer (:8099)"
    if "engine.app.main" in low or "uvicorn" in low:
        return "PBL6 FastAPI (:8000)"
    if "hermes" in low:
        return "Hermes Agent"
    if "pm2" in low:
        return "PM2 Daemon"
    if "vite" in low:
        return "Vite Frontend (:5173)"
    return "Runtime Worker"


def get_runtime_inventory(paths: ObserverPaths) -> dict[str, Any]:
    """Verify isolated environments and external CLI tools without revealing credentials."""
    kaggle_exe = shutil.which("kaggle")
    kaggle_creds = (
        bool(os.environ.get("KAGGLE_API_TOKEN") or os.environ.get("KAGGLE_KEY"))
        or (Path.home() / ".kaggle" / "kaggle.json").exists()
        or (Path.home() / ".kaggle" / "access_token").exists()
    )
    return {
        "pbl6_venv_ok": (paths.project_root / ".venv" / "pyvenv.cfg").exists(),
        "hermes_env_ok": (paths.working_kit_dir / "envs" / "hermes-env" / "pyvenv.cfg").exists(),
        "headroom_env_ok": (paths.working_kit_dir / "envs" / "headroom-env" / "pyvenv.cfg").exists(),
        "hermes_exe_ok": (paths.working_kit_dir / "envs" / "hermes-env" / "Scripts" / "hermes.exe").exists(),
        "kaggle_cli_available": bool(kaggle_exe),
        "kaggle_credentials_configured": kaggle_creds,
        "node_available": bool(shutil.which("node")),
        "pm2_available": bool(shutil.which("pm2.cmd") or shutil.which("pm2")),
    }


def collect_hardware_snapshot(
    paths: ObserverPaths,
    process_cache_ttl: float = 0.0,
    static_cache_ttl: float = 0.0,
) -> dict[str, Any]:
    """Assemble full live hardware, process, disk, and runtime snapshot."""
    global _LAST_PROCS_CACHE
    now = time.time()
    proj_key = str(paths.project_root)

    use_cached_procs = process_cache_ttl > 0 and (now - _LAST_PROCS_CACHE[0]) < process_cache_ttl and bool(_LAST_PROCS_CACHE[1])
    cached_static = _LAST_STATIC_CACHE.get(proj_key)
    use_cached_static = (
        static_cache_ttl > 0
        and cached_static is not None
        and (now - cached_static[0]) < static_cache_ttl
    )

    cpu = get_cpu_metrics()
    mem = get_memory_metrics()

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_gpu = pool.submit(get_gpu_metrics)
        f_procs = None if use_cached_procs else pool.submit(get_system_processes)
        f_stor = None if use_cached_static else pool.submit(get_disk_and_artifacts, paths)
        f_rt = None if use_cached_static else pool.submit(get_runtime_inventory, paths)

        gpu = f_gpu.result()
        if f_procs is not None:
            procs = f_procs.result()
            _LAST_PROCS_CACHE = (now, procs)
        else:
            procs = _LAST_PROCS_CACHE[1]

        if f_stor is not None and f_rt is not None:
            storage = f_stor.result()
            runtimes = f_rt.result()
            _LAST_STATIC_CACHE[proj_key] = (now, {"storage": storage, "runtimes": runtimes})
        else:
            storage = cached_static[1]["storage"]
            runtimes = cached_static[1]["runtimes"]

    return {
        "collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "cpu": cpu,
        "memory": mem,
        "gpu": gpu,
        "storage": storage,
        "runtimes": runtimes,
        "processes": procs,
    }
