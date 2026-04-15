"""
VietLawAssist Unified -- Kaggle CLI Runner (Primary QLoRA Track)
=================================================================
Automates dataset packaging, metadata validation, kernel push, deterministic
status polling (0 LLM tokens), artifact download to staging, and local GGUF LoRA
conversion via convert_lora_local.py.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from academic_governance.scripts.train_qwen7b_kaggle import (
    generate_kernel_metadata,
    validate_kaggle_dataset_metadata,
)

GOLD_DIR = PROJECT_ROOT / "academic_governance" / "dataset_gold"
VAL_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_val.json"
TRAIN_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_train.json"
VAL_GOLD_PATH = GOLD_DIR / "sft_vietlaw_gold_val.json"
TRAIN_GOLD_PATH = GOLD_DIR / "sft_vietlaw_gold_train.json"
ENRICHED_TRAIN_PATH = GOLD_DIR / "enriched" / "sft_vietlaw_enriched_train.json"
STAGING_MODELS_DIR = PROJECT_ROOT / "engine" / "serving" / "models" / "staging"
KAGGLE_TRAIN_SCRIPT = PROJECT_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py"
KAGGLE_STAGE1_7B_NOTEBOOK = (
    PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_7b_stage1.ipynb"
)
KAGGLE_STAGE1_3B_NOTEBOOK = (
    PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_3b_stage1.ipynb"
)
KAGGLE_STAGE1_NOTEBOOK = KAGGLE_STAGE1_7B_NOTEBOOK


def check_kaggle_credentials() -> tuple[bool, str]:
    """Verify Kaggle CLI executable and token presence without leaking secrets."""
    kaggle_exe = shutil.which("kaggle")
    if not kaggle_exe:
        return False, "kaggle.exe not found in PATH"

    token_env = bool(os.environ.get("KAGGLE_API_TOKEN") or os.environ.get("KAGGLE_KEY"))
    kaggle_dir = Path.home() / ".kaggle"
    has_file = (kaggle_dir / "kaggle.json").exists() or (kaggle_dir / "access_token").exists()
    if not (token_env or has_file):
        return False, (
            "Kaggle credentials missing. Save ~/.kaggle/kaggle.json or ~/.kaggle/access_token "
            "or run `kaggle auth login`."
        )
    return True, kaggle_exe


def resolve_kaggle_username(explicit_username: str = "") -> str:
    if explicit_username and "<" not in explicit_username:
        return explicit_username.strip()
    env_u = os.environ.get("KAGGLE_USERNAME", "").strip()
    if env_u and "<" not in env_u:
        return env_u
    kj = Path.home() / ".kaggle" / "kaggle.json"
    if kj.exists():
        try:
            data = json.loads(kj.read_text(encoding="utf-8"))
            if data.get("username"):
                return str(data["username"]).strip()
        except Exception:
            pass
    return ""


def is_kaggle_authenticated(explicit_username: str = "") -> tuple[bool, str]:
    """Verify Kaggle CLI is present, credentials exist, and username is resolvable."""
    cred_ok, cred_msg = check_kaggle_credentials()
    if not cred_ok:
        return False, cred_msg
    user = resolve_kaggle_username(explicit_username)
    if not user:
        return False, "Missing Kaggle username. Set KAGGLE_USERNAME or provide ~/.kaggle/kaggle.json."
    return True, user


def prepare_kaggle_dataset_bundle(
    bundle_dir: Path,
    kaggle_username: str,
    dataset_slug: str = "dut-vietlaw-assist-gold-sft",
    train_file: Optional[Path] = None,
    val_file: Optional[Path] = None,
) -> Path:
    """Create dataset upload directory with dataset-metadata.json + train/val JSONs."""
    t_path = train_file or (
        TRAIN_15K_PATH
        if TRAIN_15K_PATH.exists()
        else (ENRICHED_TRAIN_PATH if ENRICHED_TRAIN_PATH.exists() else TRAIN_GOLD_PATH)
    )
    v_path = val_file or (VAL_15K_PATH if VAL_15K_PATH.exists() else VAL_GOLD_PATH)

    bundle_dir.mkdir(parents=True, exist_ok=True)
    if t_path == TRAIN_15K_PATH:
        shutil.copy2(t_path, bundle_dir / "sft_vietlaw_gold_15k_train.json")
    if v_path == VAL_15K_PATH:
        shutil.copy2(v_path, bundle_dir / "sft_vietlaw_gold_15k_val.json")
    shutil.copy2(t_path, bundle_dir / "sft_vietlaw_enriched_train.json")
    shutil.copy2(t_path, bundle_dir / "sft_vietlaw_gold_train.json")
    shutil.copy2(v_path, bundle_dir / "sft_vietlaw_gold_val.json")
    if KAGGLE_TRAIN_SCRIPT.exists():
        shutil.copy2(KAGGLE_TRAIN_SCRIPT, bundle_dir / "train_qwen7b_kaggle.py")

    ds_id = dataset_slug if "/" in dataset_slug else f"{kaggle_username}/{dataset_slug}"
    meta = {
        "title": "VietLawAssist Gold SFT Dataset (DUT)",
        "id": ds_id,
        "licenses": [{"name": "CC0-1.0"}],
    }
    meta_path = bundle_dir / "dataset-metadata.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ok, msg = validate_kaggle_dataset_metadata(meta_path)
    if not ok:
        raise ValueError(msg)
    return bundle_dir


def prepare_kaggle_kernel_bundle(
    kernel_dir: Path,
    kaggle_username: str,
    kernel_slug: str = "vietlawassist-qwen7b-qlora",
    dataset_slug: str = "dut-vietlaw-assist-gold-sft",
    model_tag: str = "7b",
    use_notebook: bool = False,
) -> Path:
    """Prepare kernel directory with train_qwen7b_kaggle.py (or Stage 1 wrapper .ipynb) and kernel-metadata.json."""
    kernel_dir.mkdir(parents=True, exist_ok=True)
    normalized_tag = "3b" if str(model_tag).strip().lower() == "3b" else "7b"
    script_text = KAGGLE_TRAIN_SCRIPT.read_text(encoding="utf-8")
    if normalized_tag == "3b":
        script_text = script_text.replace(
            'MODEL_TAG = os.environ.get("VIETLAW_MODEL_TAG", "").strip().lower()',
            'MODEL_TAG = os.environ.get("VIETLAW_MODEL_TAG", "3b").strip().lower()',
        )
    (kernel_dir / "train_qwen7b_kaggle.py").write_text(script_text, encoding="utf-8")

    code_file = "train_qwen7b_kaggle.py"
    if use_notebook:
        target_stage1_nb = KAGGLE_STAGE1_3B_NOTEBOOK if normalized_tag == "3b" else KAGGLE_STAGE1_7B_NOTEBOOK
        if not target_stage1_nb.exists():
            target_stage1_nb = KAGGLE_STAGE1_7B_NOTEBOOK
        if not target_stage1_nb.exists():
            raise FileNotFoundError(f"Missing Stage 1 wrapper notebook: {target_stage1_nb}")
        nb_data = json.loads(target_stage1_nb.read_text(encoding="utf-8"))
        if normalized_tag == "3b":
            for cell in nb_data.get("cells", []):
                if cell.get("cell_type") == "code":
                    src_joined = "".join(cell.get("source", []))
                    if 'os.environ.setdefault("VIETLAW_MODEL_TAG", "3b")' not in src_joined:
                        new_src: list[str] = []
                        injected = False
                        for line in cell.get("source", []):
                            new_src.append(line)
                            if not injected and line.strip() == "import os":
                                new_src.append('os.environ.setdefault("VIETLAW_MODEL_TAG", "3b")\n')
                                new_src.append('os.environ.setdefault("VIETLAW_BASE_MODEL", "Qwen/Qwen2.5-3B-Instruct")\n')
                                injected = True
                        cell["source"] = new_src
        serialized_nb = json.dumps(nb_data, ensure_ascii=False, indent=1) + "\n"
        (kernel_dir / target_stage1_nb.name).write_text(serialized_nb, encoding="utf-8")
        if normalized_tag == "3b" and target_stage1_nb.name != KAGGLE_STAGE1_7B_NOTEBOOK.name:
            # Keep backward-compatible staged alias so callers inspecting either filename see 3B config
            (kernel_dir / KAGGLE_STAGE1_7B_NOTEBOOK.name).write_text(serialized_nb, encoding="utf-8")
        code_file = target_stage1_nb.name

    generate_kernel_metadata(
        output_dir=kernel_dir,
        kaggle_username=kaggle_username,
        kernel_slug=kernel_slug,
        dataset_slug=dataset_slug,
        code_file=code_file,
    )
    return kernel_dir


def run_kaggle_cycle(
    work_dir: Path,
    kaggle_username: str = "",
    dataset_slug: str = "dut-vietlaw-assist-gold-sft",
    kernel_slug: str = "vietlawassist-qwen7b-qlora",
    model_tag: str = "7b",
    poll_interval_s: int = 30,
    max_wait_s: int = 39600,
    dry_run: bool = False,
    use_notebook: bool = False,
) -> dict:
    """Execute or dry-run a Kaggle QLoRA dataset push -> kernel push -> poll -> stage GGUF."""
    user = resolve_kaggle_username(kaggle_username)
    if not user and dry_run:
        user = "dryrun-user"
    if not user:
        return {
            "success": False,
            "error": "Missing Kaggle username. Set KAGGLE_USERNAME or provide ~/.kaggle/kaggle.json.",
        }

    ds_dir = prepare_kaggle_dataset_bundle(work_dir / "dataset_bundle", user, dataset_slug)
    k_dir = prepare_kaggle_kernel_bundle(
        work_dir / "kernel_bundle",
        user,
        kernel_slug,
        dataset_slug,
        model_tag=model_tag,
        use_notebook=use_notebook,
    )
    kernel_ref = f"{user}/{kernel_slug}"
    dataset_ref = dataset_slug if "/" in dataset_slug else f"{user}/{dataset_slug}"

    commands = [
        ["kaggle", "datasets", "version", "-p", str(ds_dir), "-m", "Autonomous loop dataset refresh"],
        ["kaggle", "kernels", "push", "-p", str(k_dir)],
        ["kaggle", "kernels", "status", kernel_ref],
        ["kaggle", "kernels", "output", kernel_ref, "-p", str(work_dir / "kernel_output")],
    ]

    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "dataset_ref": dataset_ref,
            "kernel_ref": kernel_ref,
            "planned_commands": [" ".join(c) for c in commands],
            "staging_dir": str(STAGING_MODELS_DIR),
        }

    cred_ok, cred_info = check_kaggle_credentials()
    if not cred_ok:
        return {"success": False, "error": cred_info}

    # 1. Push or create dataset
    ver_res = subprocess.run(commands[0], capture_output=True, text=True, timeout=180)
    if ver_res.returncode != 0:
        create_res = subprocess.run(["kaggle", "datasets", "create", "-p", str(ds_dir)], capture_output=True, text=True, timeout=180)
        if create_res.returncode != 0:
            return {
                "success": False,
                "error": f"Dataset upload failed: {ver_res.stderr or ver_res.stdout} | {create_res.stderr or create_res.stdout}",
            }

    # 2. Push kernel
    push_res = subprocess.run(commands[1], capture_output=True, text=True, timeout=120)
    if push_res.returncode != 0:
        return {"success": False, "error": f"Kernel push failed: {push_res.stderr or push_res.stdout}"}

    # 3. Deterministic polling (0 LLM tokens)
    deadline = time.time() + max_wait_s
    last_status = ""
    while time.time() < deadline:
        st_res = subprocess.run(commands[2], capture_output=True, text=True, timeout=30)
        last_status = (st_res.stdout or st_res.stderr or "").strip()
        lower_st = last_status.lower()
        if "complete" in lower_st:
            break
        if "error" in lower_st or "cancel" in lower_st:
            return {"success": False, "error": f"Kaggle kernel failed: {last_status}"}
        time.sleep(poll_interval_s)
    else:
        return {"success": False, "error": f"Kaggle kernel poll timed out after {max_wait_s}s (last={last_status})"}

    # 4. Download output
    out_dir = work_dir / "kernel_output"
    out_dir.mkdir(parents=True, exist_ok=True)
    dl_res = subprocess.run(["kaggle", "kernels", "output", kernel_ref, "-p", str(out_dir)], capture_output=True, text=True, timeout=300)
    if dl_res.returncode != 0:
        return {"success": False, "error": f"Kernel output download failed: {dl_res.stderr or dl_res.stdout}"}

    # 5. Locate zip and convert to staging GGUF LoRA
    zips = list(out_dir.glob("*.zip"))
    if not zips:
        return {"success": False, "error": f"No adapter zip found in {out_dir}"}

    STAGING_MODELS_DIR.mkdir(parents=True, exist_ok=True)
    staged_lora = STAGING_MODELS_DIR / f"candidate_vietlaw_lora_{model_tag}.gguf"
    conv_script = PROJECT_ROOT / "academic_governance" / "scripts" / "convert_lora_local.py"
    conv_res = subprocess.run(
        [
            sys.executable,
            str(conv_script),
            "--model",
            model_tag,
            "--adapter_zip",
            str(zips[0]),
            "--output",
            str(staged_lora),
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if conv_res.returncode != 0:
        return {"success": False, "error": f"LoRA GGUF conversion failed: {conv_res.stderr or conv_res.stdout}"}

    return {
        "success": True,
        "dry_run": False,
        "kernel_ref": kernel_ref,
        "staged_lora_path": str(staged_lora),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="VietLawAssist Kaggle QLoRA Runner")
    parser.add_argument("--work-dir", type=str, default=str(PROJECT_ROOT / "academic_governance" / "loop_runs" / "kaggle_tmp"))
    parser.add_argument("--kaggle-username", type=str, default="")
    parser.add_argument("--dataset-slug", type=str, default="dut-vietlaw-assist-gold-sft")
    parser.add_argument("--kernel-slug", type=str, default="vietlawassist-qwen7b-qlora")
    parser.add_argument("--model-tag", type=str, default="7b", choices=["3b", "7b"])
    parser.add_argument("--use-notebook", action="store_true", help="Push 2-cell Stage 1 wrapper .ipynb instead of raw .py")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    res = run_kaggle_cycle(
        work_dir=Path(args.work_dir),
        kaggle_username=args.kaggle_username,
        dataset_slug=args.dataset_slug,
        kernel_slug=args.kernel_slug,
        model_tag=args.model_tag,
        dry_run=args.dry_run,
        use_notebook=args.use_notebook,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
