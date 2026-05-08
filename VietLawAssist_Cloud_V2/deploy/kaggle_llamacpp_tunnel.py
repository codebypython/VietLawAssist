"""Kaggle T4x2 ($0) Backup Server: CUDA llama-server (Q5_K_M) + Cloudflare Tunnel.

Follows MLOps Cloud Discipline (AGENTS.md 2.4):
- Isolates single GPU via CUDA_VISIBLE_DEVICES=0 to avoid T4x2 Turing SM 7.5 deadlocks.
- Discovers cached GGUF weights across /kaggle/input/** and /kaggle/working/** via glob.glob.
- Pinned cloudflared version (2024.12.2) — no hardcoded secrets or API keys.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional

CLOUDFLARED_VERSION = "2024.12.2"
CLOUDFLARED_URL = (
    f"https://github.com/cloudflare/cloudflared/releases/download/"
    f"{CLOUDFLARED_VERSION}/cloudflared-linux-amd64"
)
DEFAULT_GGUF_REPO = os.getenv("GGUF_REPO_ID", "bartowski/Qwen2.5-7B-Instruct-GGUF")
DEFAULT_GGUF_FILE = os.getenv("GGUF_FILENAME", "Qwen2.5-7B-Instruct-Q5_K_M.gguf")
DEFAULT_LORA_FILE = os.getenv("GGUF_LORA_FILE", "").strip()
DEFAULT_MODEL_ALIAS = os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct-Q5_K_M")
SERVER_PORT = int(os.getenv("LLAMA_SERVER_PORT", "8000"))
WORK_DIR = Path(os.getenv("KAGGLE_WORK_DIR", "/kaggle/working/vla_backup"))


def find_existing_gguf(filename: str) -> Optional[Path]:
    """Scan /kaggle/input/** and /kaggle/working/** for pre-cached GGUF model."""
    search_roots = ["/kaggle/input", "/kaggle/working", str(WORK_DIR)]
    for root in search_roots:
        if not Path(root).exists():
            continue
        matches = glob.glob(f"{root}/**/{filename}", recursive=True)
        if matches:
            return Path(matches[0])
    return None


def find_existing_lora(filename: str) -> Optional[Path]:
    """Scan /kaggle/input/** and /kaggle/working/** for a GGUF LoRA adapter (C3b/C4)."""
    clean = (filename or "").strip()
    if not clean:
        return None
    return find_existing_gguf(clean)


def ensure_gguf_model(repo_id: str, filename: str, target_dir: Path) -> Path:
    """Locate cached GGUF or download via huggingface_hub."""
    existing = find_existing_gguf(filename)
    if existing is not None and existing.is_file():
        print(f"[OK] Found cached GGUF model: {existing}")
        return existing

    target_dir.mkdir(parents=True, exist_ok=True)
    print(f"[INFO] Downloading {repo_id}/{filename} into {target_dir} ...")
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise RuntimeError(
            "huggingface_hub is required. Run: pip install -q huggingface_hub"
        ) from exc

    downloaded = hf_hub_download(
        repo_id=repo_id,
        filename=filename,
        local_dir=str(target_dir),
    )
    return Path(downloaded)


def ensure_cloudflared(bin_dir: Path) -> Path:
    """Ensure pinned cloudflared binary is available."""
    sys_cf = shutil.which("cloudflared")
    if sys_cf:
        return Path(sys_cf)
    bin_dir.mkdir(parents=True, exist_ok=True)
    cf_path = bin_dir / "cloudflared"
    if not cf_path.exists():
        print(f"[INFO] Downloading cloudflared {CLOUDFLARED_VERSION} ...")
        urllib.request.urlretrieve(CLOUDFLARED_URL, str(cf_path))
        cf_path.chmod(0o755)
    return cf_path


def find_llama_server() -> Optional[Path]:
    """Locate llama-server binary in PATH or standard build locations."""
    which_bin = shutil.which("llama-server")
    if which_bin:
        return Path(which_bin)
    candidates = [
        WORK_DIR / "llama.cpp" / "build" / "bin" / "llama-server",
        Path("/kaggle/working/llama.cpp/build/bin/llama-server"),
        Path("/usr/local/bin/llama-server"),
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def wait_for_local_server(port: int, timeout_sec: int = 120) -> bool:
    """Poll http://127.0.0.1:<port>/v1/models until HTTP 200."""
    url = f"http://127.0.0.1:{port}/v1/models"
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(2)
    return False


def start_tunnel(cf_path: Path, port: int, log_path: Path) -> tuple[subprocess.Popen, str]:
    """Launch cloudflared quick tunnel and extract public trycloudflare URL."""
    log_file = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            str(cf_path),
            "tunnel",
            "--url",
            f"http://127.0.0.1:{port}",
            "--no-autoupdate",
        ],
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )
    pattern = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
    deadline = time.time() + 45
    while time.time() < deadline:
        if log_path.exists():
            content = log_path.read_text(encoding="utf-8", errors="ignore")
            m = pattern.search(content)
            if m:
                return proc, m.group(0)
        time.sleep(1.5)
    raise RuntimeError(f"Cloudflare Tunnel URL not found within 45s. Check {log_path}")


def main() -> int:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    gguf_path = ensure_gguf_model(DEFAULT_GGUF_REPO, DEFAULT_GGUF_FILE, WORK_DIR / "models")
    cf_path = ensure_cloudflared(WORK_DIR / "bin")

    llama_bin = find_llama_server()
    if llama_bin is None:
        print(
            "[FAIL] llama-server binary not found. Build llama.cpp with CUDA (-DGGML_CUDA=ON) "
            "or run VietLawAssist_Cloud_V2/deploy/kaggle_llamacpp_tunnel.ipynb.",
            file=sys.stderr,
        )
        return 1

    env = os.environ.copy()
    env["CUDA_VISIBLE_DEVICES"] = env.get("CUDA_VISIBLE_DEVICES", "0")

    cmd = [
        str(llama_bin),
        "--model",
        str(gguf_path),
        "--host",
        "127.0.0.1",
        "--port",
        str(SERVER_PORT),
        "--ctx-size",
        "8192",
        "--n-gpu-layers",
        "99",
        "--parallel",
        "2",
        "--cont-batching",
        "--alias",
        DEFAULT_MODEL_ALIAS,
    ]
    if DEFAULT_LORA_FILE:
        lora_path = find_existing_lora(DEFAULT_LORA_FILE)
        if lora_path is None:
            print(f"[FAIL] GGUF_LORA_FILE '{DEFAULT_LORA_FILE}' not found in /kaggle/input or /kaggle/working.", file=sys.stderr)
            return 1
        print(f"[OK] Attaching LoRA GGUF adapter: {lora_path}")
        cmd.extend(["--lora", str(lora_path)])
    api_key = os.getenv("VLLM_API_KEY", "").strip()
    if api_key:
        cmd.extend(["--api-key", api_key])

    llama_log = (WORK_DIR / "llama_server.log").open("w", encoding="utf-8")
    print(f"[INFO] Starting llama-server (CUDA_VISIBLE_DEVICES={env['CUDA_VISIBLE_DEVICES']}) ...")
    llama_proc = subprocess.Popen(cmd, env=env, stdout=llama_log, stderr=subprocess.STDOUT)

    if not wait_for_local_server(SERVER_PORT, timeout_sec=120):
        print("[FAIL] llama-server did not become ready in 120s.", file=sys.stderr)
        llama_proc.terminate()
        return 1

    print(f"[OK] llama-server online at http://127.0.0.1:{SERVER_PORT}/v1")
    cf_proc, tunnel_url = start_tunnel(cf_path, SERVER_PORT, WORK_DIR / "cloudflared.log")
    endpoint = f"{tunnel_url}/v1"
    print("=" * 72)
    print(f"[OK] KAGGLE TUNNEL ENDPOINT: {endpoint}")
    print(f"[INFO] PowerShell: $env:VLLM_BASE_URL=\"{endpoint}\"")
    print(f"[INFO] Verify    : curl.exe -s {endpoint}/models")
    print("=" * 72)

    def _shutdown(_signum: int, _frame: object) -> None:
        cf_proc.terminate()
        llama_proc.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    while llama_proc.poll() is None and cf_proc.poll() is None:
        time.sleep(5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
