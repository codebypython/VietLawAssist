"""
VietLawAssist Unified — Setup Local Llama Server Binary (CPU & Windows CUDA)
=============================================================================
Checks or downloads precompiled Windows llama.cpp binaries (CUDA 12.4/13.5 or CPU)
into engine/serving/bin/ from official ggml-org/llama.cpp GitHub releases.
"""

import argparse
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SERVING_BIN = PROJECT_ROOT / "engine" / "serving" / "bin"
TARGET_EXE = SERVING_BIN / "llama-server.exe"
GITHUB_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8"


def detect_local_nvidia_gpu() -> tuple[bool, str]:
    """Detect NVIDIA GPU via nvidia-smi."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return False, "nvidia-smi not found"
    try:
        res = subprocess.run(
            [smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            return True, res.stdout.strip().splitlines()[0].strip()
    except Exception as exc:
        return False, str(exc)
    return False, "No NVIDIA GPU detected"


def detect_installed_backend(bin_dir: Path = SERVING_BIN) -> dict:
    """Inspect current binaries in engine/serving/bin/."""
    exe_ok = (bin_dir / "llama-server.exe").exists()
    cuda_dlls = []
    if bin_dir.exists():
        for pat in ("ggml-cuda.dll", "cudart64_*.dll", "cublas64_*.dll"):
            cuda_dlls.extend(p.name for p in bin_dir.glob(pat))
    return {
        "bin_dir": str(bin_dir),
        "llama_server_present": exe_ok,
        "cuda_enabled": bool(cuda_dlls),
        "cuda_dlls": sorted(set(cuda_dlls)),
    }


def select_cuda_assets_from_release(release: dict, backend: str = "cuda", cuda_version: str = "12.4") -> list[dict]:
    """Select matching Windows llama.cpp zip assets from a single GitHub release object."""
    assets = release.get("assets", [])
    if backend == "cuda":
        llama_asset = None
        cudart_asset = None
        for a in assets:
            name = a.get("name", "").lower()
            if f"bin-win-cuda-{cuda_version}-x64.zip" in name and name.startswith("llama-"):
                llama_asset = a
            elif f"bin-win-cuda-{cuda_version}-x64.zip" in name and name.startswith("cudart-"):
                cudart_asset = a
        if llama_asset and cudart_asset:
            return [llama_asset, cudart_asset]
    else:
        for a in assets:
            name = a.get("name", "").lower()
            if "bin-win-cpu-x64.zip" in name and name.startswith("llama-"):
                return [a]
    return []


def resolve_release_assets(backend: str = "cuda", cuda_version: str = "12.4") -> tuple[str, list[dict]]:
    """Query GitHub Releases API for matching Windows llama.cpp ZIP assets."""
    req = urllib.request.Request(
        GITHUB_RELEASES_API,
        headers={"User-Agent": "VietLawAssist-Setup/1.0", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        releases = json.loads(resp.read().decode("utf-8"))

    for rel in releases:
        tag = rel.get("tag_name", "")
        picked = select_cuda_assets_from_release(rel, backend=backend, cuda_version=cuda_version)
        if picked:
            return tag, picked

    raise RuntimeError(f"Could not find matching Windows assets for backend={backend}, cuda={cuda_version}")


def download_and_extract_zip(url: str, dest_zip: Path, bin_dir: Path) -> list[str]:
    """Download a release zip and extract .exe and .dll files into bin_dir."""
    req = urllib.request.Request(url, headers={"User-Agent": "VietLawAssist-Setup/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest_zip, "wb") as out_f:
        total = int(resp.headers.get("content-length", 0))
        downloaded = 0
        while True:
            chunk = resp.read(1024 * 512)
            if not chunk:
                break
            out_f.write(chunk)
            downloaded += len(chunk)
            if total > 0:
                pct = (downloaded / total) * 100
                print(
                    f"\r  Progress: {downloaded / (1024*1024):.1f}/{total / (1024*1024):.1f} MB ({pct:.1f}%)",
                    end="",
                    flush=True,
                )
    print("")
    extracted = []
    with zipfile.ZipFile(dest_zip, "r") as z:
        for member in z.namelist():
            if member.endswith(".exe") or member.endswith(".dll"):
                target_name = Path(member).name
                if not target_name:
                    continue
                target_file = bin_dir / target_name
                with z.open(member) as src, open(target_file, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted.append(target_name)
    if dest_zip.exists():
        dest_zip.unlink()
    return extracted


def print_manual_fallback(backend: str, cuda_version: str) -> None:
    print("[INFO] Manual fallback instructions:")
    print("  1. Open: https://github.com/ggml-org/llama.cpp/releases")
    if backend == "cuda":
        print(f"  2. Download BOTH: llama-bXXXX-bin-win-cuda-{cuda_version}-x64.zip AND cudart-llama-bin-win-cuda-{cuda_version}-x64.zip")
    else:
        print("  2. Download: llama-bXXXX-bin-win-cpu-x64.zip")
    print(f"  3. Extract all .exe and .dll files directly into: {SERVING_BIN}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Setup llama-server binary (CPU or Windows CUDA)")
    parser.add_argument("--backend", choices=["auto", "cuda", "cpu"], default="auto")
    parser.add_argument("--cuda-version", choices=["12.4", "13.5"], default="12.4")
    parser.add_argument("--force", action="store_true", help="Re-download even if binary already exists")
    parser.add_argument("--check", action="store_true", help="Only inspect installed backend & GPU")
    parser.add_argument("--dry-run", action="store_true", help="Resolve GitHub release URLs without downloading")
    args = parser.parse_args()

    SERVING_BIN.mkdir(parents=True, exist_ok=True)
    status = detect_installed_backend(SERVING_BIN)
    has_gpu, gpu_desc = detect_local_nvidia_gpu()

    chosen_backend = args.backend
    if chosen_backend == "auto":
        chosen_backend = "cuda" if has_gpu else "cpu"

    print("=" * 72)
    print("VIETLAWASSIST UNIFIED -- LLAMA.CPP BINARY SETUP")
    print("=" * 72)
    print(f"  NVIDIA GPU detected : {has_gpu} ({gpu_desc})")
    print(f"  Current bin status  : exe={status['llama_server_present']}, cuda_enabled={status['cuda_enabled']}")
    if status["cuda_dlls"]:
        print(f"  CUDA DLLs found     : {', '.join(status['cuda_dlls'])}")
    print(f"  Selected backend    : {chosen_backend} (cuda={args.cuda_version})")

    if args.check:
        return 0

    if not args.force and not args.dry_run and status["llama_server_present"]:
        if chosen_backend == "cpu" or status["cuda_enabled"]:
            print(f"[OK] Required backend '{chosen_backend}' already ready in {SERVING_BIN}.")
            return 0
        print("[INFO] CPU llama-server is present, but CUDA DLLs are missing. Use --force --backend cuda to upgrade.")
        return 0

    try:
        tag, assets = resolve_release_assets(backend=chosen_backend, cuda_version=args.cuda_version)
        print(f"[OK] Resolved release {tag}:")
        for a in assets:
            size_mb = a.get("size", 0) / (1024 * 1024)
            print(f"  - {a['name']} ({size_mb:.1f} MB) -> {a['browser_download_url']}")
    except Exception as exc:
        print(f"[FAIL] Could not query GitHub releases: {exc}")
        print_manual_fallback(chosen_backend, args.cuda_version)
        return 1

    if args.dry_run:
        print("[OK] Dry-run complete. No files downloaded.")
        return 0

    try:
        for a in assets:
            zip_path = SERVING_BIN / a["name"]
            print(f"[*] Downloading {a['name']}...")
            extracted = download_and_extract_zip(a["browser_download_url"], zip_path, SERVING_BIN)
            print(f"[OK] Extracted {len(extracted)} files from {a['name']}")
        print(f"[OK] Setup complete at: {TARGET_EXE}")
        return 0
    except Exception as exc:
        print(f"[FAIL] Download/extract error: {exc}")
        print_manual_fallback(chosen_backend, args.cuda_version)
        return 1


if __name__ == "__main__":
    sys.exit(main())
