"""Stage 1b On-Policy C3b Rollout Harvester & Deterministic Verifier (Post-Training v2.2).

Generates n=4 rollouts per unique DPO prompt using the Stage 1 C3b LoRA adapter,
scores each rollout with deterministic Task A (JSON/Pydantic/Solver) and Task B
(Math/100% In-Context Citation/Barem/Hygiene) verifiers, pairs PASS chosen with
high-realism FAIL rejected enforcing Gate 7 (<think> symmetry + 0.75..1.30 ratio),
and packages /kaggle/working/vietlaw_v22_on_policy_dpo.zip + .sha256.
"""

from __future__ import annotations

import os

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")

import argparse
import base64
import gc
import glob
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import zipfile
import zlib

_SCRIPT_PATH = Path(__file__).resolve()
_CLOUD_V2_ROOT = _SCRIPT_PATH.parent.parent
_REPO_ROOT = _CLOUD_V2_ROOT.parent
if str(_REPO_ROOT) not in sys.path and (_CLOUD_V2_ROOT / "contracts").is_dir():
    sys.path.insert(0, str(_REPO_ROOT))
for _hit in sorted(glob.glob("/kaggle/input/**/VietLawAssist_Cloud_V2/contracts", recursive=True)):
    _pkg_parent = str(Path(_hit).resolve().parent.parent)
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)

DEFAULT_BASE_MODEL = os.environ.get("VIETLAW_BASE_MODEL", "Qwen/Qwen2.5-7B-Instruct")
DEFAULT_NOTEBOOK_PATH = _SCRIPT_PATH.parent / "notebooks" / "01b_phase4_harvest_on_policy_c3b.ipynb"
DEFAULT_DB_PATH = _CLOUD_V2_ROOT / "runtime_data" / "vietlaw_v2.db"
DEFAULT_OUTPUT_ZIP_NAME = "vietlaw_v22_on_policy_dpo.zip"

DEFAULT_N_ROLLOUTS = 4
DEFAULT_TEMPERATURE = 0.75
DEFAULT_TOP_P = 0.90
DEFAULT_MAX_NEW_TOKENS = 1280
DEFAULT_MAX_PROMPT_TOKENS = 2048
DEFAULT_MIN_LENGTH_RATIO = 0.75
DEFAULT_MAX_LENGTH_RATIO = 1.30

_EMOJI_RE = re.compile("[\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u27BF]", flags=re.UNICODE)
_DPO_PREFIX_RE = re.compile(r"\[DPO\]\s*", re.IGNORECASE)
_RAG_MARKER = "[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]"

_FORBIDDEN_LEAK_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("structured_table_tag", re.compile(r"</?structured_table>", re.IGNORECASE)),
    ("symbolic_anchor_label", re.compile(r"\bSYMBOLIC_ANCHOR\b")),
    ("partial_extraction_label", re.compile(r"\bPARTIAL_EXTRACTION\b")),
    ("pass_exact_label", re.compile(r"\bPASS_EXACT\b")),
    ("pass_quoted_text_label", re.compile(r"\bPASS_QUOTED_TEXT\b")),
    (
        "abstain_reason_leak",
        re.compile(r"\bABSTAIN_(?:OUT_OF_CORPUS_LAW|MISSING_ARTICLE|LOW_CONFIDENCE|EMPTY_RESULTS)\b"),
    ),
    ("english_severity_enum", re.compile(r"\b(?:EXTREMELY_SERIOUS|VERY_SERIOUS|SERIOUS|LESS_SERIOUS)\b")),
    ("che_tai_co_leak", re.compile(r"`Chế tài:\s*Có`", re.IGNORECASE)),
    ("duplicate_qppl_label", re.compile(r"Cấm tuyệt đối:\s*Quy định\s*\(ngầm định\)\s*:", re.IGNORECASE)),
    ("double_period", re.compile(r"(?<!\.)\.\.(?!\.)")),
    ("dpo_prefix_leak", re.compile(r"\[DPO\]\s*", re.IGNORECASE)),
)

_LAW_READABLE_ALIASES: Dict[str, Tuple[str, ...]] = {
    "BLDS2015": ("BLDS2015", "BLDS 2015", "Bộ luật Dân sự 2015", "Bộ luật Dân sự"),
    "BLHS2015": ("BLHS2015", "BLHS 2015", "Bộ luật Hình sự 2015", "Bộ luật Hình sự"),
    "BLTTHS2015": ("BLTTHS2015", "BLTTHS 2015", "Bộ luật Tố tụng hình sự 2015", "Bộ luật Tố tụng hình sự"),
    "BLLD2019": ("BLLD2019", "BLLĐ 2019", "Bộ luật Lao động 2019", "Bộ luật Lao động"),
    "HNGD2014": ("HNGD2014", "HNGĐ 2014", "Luật Hôn nhân và Gia đình 2014", "Luật Hôn nhân và gia đình"),
    "HP2013": ("HP2013", "Hiến pháp 2013", "Hiến pháp"),
    "XLVPHC2012": ("XLVPHC2012", "XLVPHC 2012", "Luật Xử lý vi phạm hành chính"),
    "VBQPPL2015": ("VBQPPL2015", "VBQPPL 2015", "Luật Ban hành văn bản quy phạm pháp luật"),
    "VBQPPL2025": ("VBQPPL2025", "VBQPPL 2025", "Luật Ban hành văn bản quy phạm pháp luật 2025"),
    "PCTN2018": ("PCTN2018", "PCTN 2018", "Luật Phòng, chống tham nhũng"),
    "ND1442021": ("ND1442021", "Nghị định 144/2021"),
    "ND1682024": ("ND1682024", "Nghị định 168/2024"),
    "ND2822025": ("ND2822025", "Nghị định 282/2025"),
    "LDD2013": ("LDD2013", "Luật Đất đai 2013"),
    "LDD2024": ("LDD2024", "Luật Đất đai 2024"),
    "TTATGTDB2024": ("TTATGTDB2024", "Luật Trật tự, an toàn giao thông đường bộ 2024"),
    "TCTAND2024": ("TCTAND2024", "Luật Tổ chức Tòa án nhân dân 2024"),
}


class _BaseCallbackStub:
    """Zero-torch TrainerCallback-compatible base class for safe import before torch."""

    def on_init_end(self, args, state, control, **kwargs):
        pass

    def on_train_begin(self, args, state, control, **kwargs):
        pass

    def on_train_end(self, args, state, control, **kwargs):
        pass

    def on_epoch_begin(self, args, state, control, **kwargs):
        pass

    def on_epoch_end(self, args, state, control, **kwargs):
        pass

    def on_step_begin(self, args, state, control, **kwargs):
        pass

    def on_substep_end(self, args, state, control, **kwargs):
        pass

    def on_pre_optimizer_step(self, args, state, control, **kwargs):
        pass

    def on_optimizer_step(self, args, state, control, **kwargs):
        pass

    def on_step_end(self, args, state, control, **kwargs):
        pass

    def on_evaluate(self, args, state, control, **kwargs):
        pass

    def on_predict(self, args, state, control, **kwargs):
        pass

    def on_prediction_step(self, args, state, control, **kwargs):
        pass

    def on_save(self, args, state, control, **kwargs):
        pass

    def on_log(self, args, state, control, **kwargs):
        pass

    def on_push_begin(self, args, state, control, **kwargs):
        pass


class SafeTimeBudgetCallback(_BaseCallbackStub):
    """Time-budget guard for both Trainer hooks and harvesting loops."""

    def __init__(self, budget_hours: float = 4.0) -> None:
        self.start_ts = time.monotonic()
        self.budget_sec = max(60.0, float(budget_hours) * 3600.0)
        self.halted = False

    def elapsed_sec(self) -> float:
        return time.monotonic() - self.start_ts

    def should_halt(self) -> bool:
        if self.elapsed_sec() >= self.budget_sec:
            self.halted = True
        return self.halted

    def on_train_begin(self, args, state, control, **kwargs):
        self.start_ts = time.monotonic()

    def on_step_end(self, args, state, control, **kwargs):
        if self.should_halt():
            print(
                f"[WARN] Harvest time budget {self.budget_sec / 3600:.2f}h reached; saving progress & exiting.",
                flush=True,
            )
            control.should_evaluate = True
            control.should_save = True
            control.should_training_stop = True
        return control


def _get_work_dir() -> Path:
    return Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()


def _safe_extract_zip(zf: zipfile.ZipFile, dest_dir: Path) -> None:
    """Extract zip safely while rejecting Zip-Slip path traversal entries."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    for member in zf.infolist():
        target = (dest_root / member.filename).resolve()
        if target != dest_root and dest_root not in target.parents:
            raise ValueError(f"Unsafe zip member path rejected: {member.filename}")
    zf.extractall(str(dest_root))


def _default_search_roots(prefer_working: bool = True) -> List[str]:
    env_roots = os.environ.get("VIETLAW_SEARCH_ROOTS", "").strip()
    if env_roots:
        return [r.strip() for r in env_roots.split(os.pathsep) if r.strip()]
    work = str(_get_work_dir())
    roots = [work, "/kaggle/input"] if prefer_working else ["/kaggle/input", work]
    for art_name in ("artifacts_v22", "artifacts_v21", "artifacts"):
        local_art = _SCRIPT_PATH.parent / art_name
        if local_art.is_dir():
            roots.append(str(local_art))
    return list(dict.fromkeys(roots))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_sha256_sidecar(target: Path) -> str:
    digest = _sha256_file(target)
    target.with_suffix(target.suffix + ".sha256").write_text(
        f"{digest}  {target.name}\n", encoding="utf-8", newline="\n"
    )
    return digest


def _compute_adapter_sha256(adapter_dir: Path, source_zip: Optional[Path] = None) -> str:
    if source_zip is not None and source_zip.is_file():
        return _sha256_file(source_zip)
    h = hashlib.sha256()
    files = sorted(p for p in adapter_dir.rglob("*") if p.is_file())
    for fp in files:
        h.update(fp.name.encode("utf-8"))
        with fp.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
    return h.hexdigest()


def resolve_c3b_adapter(
    adapter_override: Optional[str] = None,
    *,
    search_roots: Optional[Sequence[str]] = None,
    extract_dir: Optional[Path] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Locate Stage 1 C3b LoRA adapter directory or vietlaw_c3b_sft_lora.zip and return (dir, sha256)."""
    if adapter_override:
        p = Path(adapter_override)
        if p.is_file() and p.suffix.lower() == ".zip":
            ext = extract_dir or (_get_work_dir() / "extracted_c3b_for_harvest")
            with zipfile.ZipFile(p, "r") as zf:
                _safe_extract_zip(zf, ext)
            hits = sorted(glob.glob(str(ext / "**" / "adapter_config.json"), recursive=True))
            if hits:
                ad_dir = Path(hits[0]).parent
                return str(ad_dir), _compute_adapter_sha256(ad_dir, p)
        elif p.is_dir() and (p / "adapter_config.json").is_file():
            return str(p.resolve()), _compute_adapter_sha256(p.resolve())

    roots = list(search_roots) if search_roots is not None else _default_search_roots(prefer_working=True)
    ext_dir = extract_dir or (_get_work_dir() / "extracted_c3b_for_harvest")

    # Prefer explicit C3b zip first (so adapter_sha256 tracks the exact archive)
    zip_cands: List[str] = []
    for root in roots:
        if not os.path.exists(root):
            continue
        zip_cands.extend(glob.glob(os.path.join(root, "**", "*c3b*lora*.zip"), recursive=True))
    zip_cands = sorted(set(zip_cands), key=lambda z: (0 if "vietlaw_c3b_sft_lora.zip" in z.lower() else 1, z))
    for zp in zip_cands:
        try:
            zp_path = Path(zp)
            with zipfile.ZipFile(zp_path, "r") as zf:
                if not any(Path(n).name == "adapter_config.json" for n in zf.namelist()):
                    continue
                _safe_extract_zip(zf, ext_dir)
            hits = sorted(glob.glob(str(ext_dir / "**" / "adapter_config.json"), recursive=True))
            if hits:
                ad_dir = Path(hits[0]).parent
                return str(ad_dir), _compute_adapter_sha256(ad_dir, zp_path)
        except Exception:
            continue

    dir_cands: List[str] = []
    for root in roots:
        if not os.path.exists(root):
            continue
        dir_cands.extend(glob.glob(os.path.join(root, "**", "adapter_config.json"), recursive=True))
    dir_cands = [c for c in dir_cands if "checkpoint-" not in c]
    if dir_cands:
        dir_cands.sort(key=lambda c: (0 if "c3b" in c.lower() else (2 if "vietlaw_c4" in Path(c).parent.name.lower() else 1), c))
        ad_dir = Path(dir_cands[0]).parent
        return str(ad_dir), _compute_adapter_sha256(ad_dir)

    return None, None


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def resolve_harvest_prompts(
    prompts_override: Optional[str] = None,
    train_override: Optional[str] = None,
    val_override: Optional[str] = None,
    *,
    search_roots: Optional[Sequence[str]] = None,
    extract_dir: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Locate dpo_prompts_v22.jsonl (or train_dpo_v2.jsonl + val_dpo_v2.jsonl) across roots and zips."""
    roots = list(search_roots) if search_roots is not None else _default_search_roots(prefer_working=False)
    ext_dir = extract_dir or (_get_work_dir() / "extracted_phase4_harvest_data")

    def _scan_file(fname: str) -> Optional[Path]:
        for root in roots:
            if not os.path.exists(root):
                continue
            hits = sorted(glob.glob(os.path.join(root, "**", fname), recursive=True))
            if hits:
                return Path(hits[0])
        return None

    prompts_path = Path(prompts_override) if (prompts_override and Path(prompts_override).is_file()) else _scan_file("dpo_prompts_v22.jsonl")
    train_path = Path(train_override) if (train_override and Path(train_override).is_file()) else _scan_file("train_dpo_v2.jsonl")
    val_path = Path(val_override) if (val_override and Path(val_override).is_file()) else _scan_file("val_dpo_v2.jsonl")

    if prompts_path is None and train_path is None:
        zip_cands: List[str] = []
        for root in roots:
            if not os.path.exists(root):
                continue
            zip_cands.extend(glob.glob(os.path.join(root, "**", "*.zip"), recursive=True))
        zip_cands = sorted(set(zip_cands), key=lambda z: (0 if "v22" in z.lower() else 1, z))
        for zp in zip_cands:
            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    names = {Path(m).name for m in zf.namelist()}
                    if "dpo_prompts_v22.jsonl" not in names and "train_dpo_v2.jsonl" not in names:
                        continue
                    _safe_extract_zip(zf, ext_dir)
                prompts_path = prompts_path or _scan_file("dpo_prompts_v22.jsonl") or next(
                    iter(sorted(ext_dir.rglob("dpo_prompts_v22.jsonl"))), None
                )
                train_path = train_path or _scan_file("train_dpo_v2.jsonl") or next(
                    iter(sorted(ext_dir.rglob("train_dpo_v2.jsonl"))), None
                )
                val_path = val_path or _scan_file("val_dpo_v2.jsonl") or next(
                    iter(sorted(ext_dir.rglob("val_dpo_v2.jsonl"))), None
                )
                if prompts_path or train_path:
                    break
            except Exception:
                continue

    seed_by_id: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    if train_path and train_path.is_file():
        for r in _load_jsonl(train_path):
            rid = str(r.get("id", ""))
            if rid:
                seed_by_id[rid] = ("train", r)
    if val_path and val_path.is_file():
        for r in _load_jsonl(val_path):
            rid = str(r.get("id", ""))
            if rid:
                seed_by_id[rid] = ("val", r)

    loaded_rows: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    if prompts_path and prompts_path.is_file():
        for idx, raw_row in enumerate(_load_jsonl(prompts_path)):
            row = dict(raw_row)
            rid = str(row.get("id") or f"PROMPT_{idx:04d}")
            row["id"] = rid
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            seed_split, seed_obj = seed_by_id.get(rid, (None, None))
            split = str(row.get("split") or seed_split or "").strip().lower()
            if split not in ("train", "val"):
                split = "val" if (idx % 7 == 6) else "train"
            row["split"] = split
            if seed_obj is not None:
                if "chosen" not in row and "chosen" in seed_obj:
                    row["chosen"] = seed_obj["chosen"]
                if "rejected" not in row and "rejected" in seed_obj:
                    row["rejected"] = seed_obj["rejected"]
                if "error_category" not in row and "error_category" in seed_obj:
                    row["error_category"] = seed_obj["error_category"]
                if "scenario_family_id" not in row and "scenario_family_id" in seed_obj:
                    row["scenario_family_id"] = seed_obj["scenario_family_id"]
            loaded_rows.append(row)
    elif seed_by_id:
        for split_label, src_path in (("train", train_path), ("val", val_path)):
            if src_path and src_path.is_file():
                for idx, raw_row in enumerate(_load_jsonl(src_path)):
                    row = dict(raw_row)
                    rid = str(row.get("id") or f"{split_label.upper()}_{idx:04d}")
                    row["id"] = rid
                    if rid in seen_ids:
                        continue
                    seen_ids.add(rid)
                    row["split"] = split_label
                    loaded_rows.append(row)

    info = {
        "prompts_path": str(prompts_path.resolve()) if prompts_path and prompts_path.is_file() else None,
        "train_seed_path": str(train_path.resolve()) if train_path and train_path.is_file() else None,
        "val_seed_path": str(val_path.resolve()) if val_path and val_path.is_file() else None,
        "total_prompts": len(loaded_rows),
        "train_prompts": sum(1 for r in loaded_rows if r.get("split") == "train"),
        "val_prompts": sum(1 for r in loaded_rows if r.get("split") == "val"),
    }
    return loaded_rows, info


def resolve_db_path(db_override: Optional[Path] = None) -> Optional[Path]:
    if db_override and Path(db_override).is_file():
        return Path(db_override).resolve()
    if DEFAULT_DB_PATH.is_file():
        return DEFAULT_DB_PATH.resolve()
    for root in _default_search_roots(prefer_working=True):
        if not os.path.exists(root):
            continue
        hits = sorted(glob.glob(os.path.join(root, "**", "vietlaw_v2.db"), recursive=True))
        if hits:
            return Path(hits[0]).resolve()
    return None


def _split_think_and_visible(text: str) -> Tuple[str, str, bool]:
    raw = text or ""
    open_count = raw.count("<think>")
    close_count = raw.count("</think>")
    if open_count == 0 and close_count == 0:
        return "", raw.strip(), True
    if open_count != 1 or close_count != 1:
        return "", raw.strip(), False
    start = raw.index("<think>")
    end = raw.index("</think>")
    if end < start:
        return "", raw.strip(), False
    think = raw[start + len("<think>") : end].strip()
    visible = (raw[:start] + raw[end + len("</think>") :]).strip()
    return think, visible, True


def _extract_msg_text(field: Any) -> str:
    if isinstance(field, str):
        return field
    if isinstance(field, list):
        return "\n".join(str(m.get("content", "")) for m in field if isinstance(m, dict))
    return str(field or "")


def _count_tokens(text: str, tokenizer: Any = None) -> int:
    if tokenizer is not None:
        try:
            return len(tokenizer.encode(text, add_special_tokens=False))
        except TypeError:
            return len(tokenizer.encode(text))
        except Exception:
            pass
    return max(1, int(math.ceil(len(text.strip()) / 2.70)))


def _extract_rag_context_from_prompt(prompt_field: Any) -> str:
    if isinstance(prompt_field, list):
        sys_txt = "\n".join(str(m.get("content", "")) for m in prompt_field if isinstance(m, dict) and m.get("role") == "system")
    else:
        sys_txt = str(prompt_field or "")
    if _RAG_MARKER in sys_txt:
        return sys_txt.split(_RAG_MARKER, 1)[1].strip()
    return ""


def _amount_present_in_text(amount_vnd: int, visible_text: str) -> bool:
    comma_str = f"{amount_vnd:,}"
    dot_str = comma_str.replace(",", ".")
    if amount_vnd == 0:
        low = visible_text.lower()
        return (
            bool(re.search(r"(?<![\d.,])0(?![\d.,])", visible_text))
            or "0 đ" in low
            or "0 đồng" in low
            or "không được hưởng" in low
        )
    return (comma_str in visible_text) or (dot_str in visible_text)


def _citation_in_rag_context(law_code: Optional[str], article_number: int, rag_ctx: str) -> bool:
    """Verify citation appears in THIS prompt's [CĂN CỨ PHÁP LÝ] context block."""
    if not rag_ctx:
        return False
    art_re = re.compile(rf"\bĐiều\s+{article_number}\b", flags=re.IGNORECASE)
    if not law_code:
        return bool(art_re.search(rag_ctx))

    doc_id_re = re.compile(rf"\b{re.escape(law_code)}_D{article_number}\b", flags=re.IGNORECASE)
    if doc_id_re.search(rag_ctx):
        return True

    blocks = re.split(r"\n\s*---\s*\n", rag_ctx)
    aliases = _LAW_READABLE_ALIASES.get(law_code, (law_code,))
    for blk in blocks:
        if not art_re.search(blk):
            continue
        blk_low = blk.lower()
        if any(al.lower() in blk_low for al in aliases):
            return True
    return False


def _check_mode_barem_headers(visible_text: str, *, mode: str, is_abstain: bool) -> List[str]:
    if is_abstain:
        up = visible_text.upper()
        if "TỪ CHỐI" not in up and "KHÔNG ĐỦ CĂN CỨ" not in up:
            return ["abstain output missing refusal header"]
        return []

    errs: List[str] = []
    low = visible_text.lower()
    if mode == "CIVIL_INHERIT":
        for step in ("Bước 1", "Bước 2", "Bước 3", "Bước 4", "Bước 5"):
            if step.lower() not in low:
                errs.append(f"CIVIL_INHERIT missing '{step}'")
        if "|" not in visible_text:
            errs.append("CIVIL_INHERIT missing summary table '|'")
    elif mode == "VPPL_ELEMENTS":
        for req in ("Phần 1", "Phần 2", "Phần 3", "Mặt khách quan", "Mặt chủ quan", "Lý trí", "Ý chí", "Chủ thể", "Khách thể"):
            if req.lower() not in low:
                errs.append(f"VPPL_ELEMENTS missing '{req}'")
    elif mode == "QHPL_STRUCTURE":
        idx_ct = low.find("chủ thể")
        idx_nd = low.find("nội dung")
        idx_kt = low.find("khách thể")
        if idx_ct == -1 or idx_nd == -1 or idx_kt == -1:
            errs.append("QHPL_STRUCTURE missing Chủ thể / Nội dung / Khách thể")
        elif not (idx_ct < idx_nd < idx_kt):
            errs.append("QHPL_STRUCTURE wrong order (Chủ thể -> Nội dung -> Khách thể)")
        if "năng lực pháp luật" not in low or "năng lực hành vi" not in low or "năng lực chủ thể" not in low:
            errs.append("QHPL_STRUCTURE missing NLPL + NLHV => năng lực chủ thể")
    elif mode == "QPPL_STRUCTURE":
        for req in ("giả định", "quy định", "chế tài"):
            if req not in low:
                errs.append(f"QPPL_STRUCTURE missing '{req}'")
    elif mode == "CRIMINAL_AGE":
        for req in ("Bước 1", "Bước 2", "Bước 3", "Điều 9", "Điều 12"):
            if req.lower() not in low:
                errs.append(f"CRIMINAL_AGE missing '{req}'")
    elif mode == "TRUE_FALSE":
        first_line = next((ln.strip() for ln in visible_text.splitlines() if ln.strip()), "")
        clean_first = re.sub(r"[*_`#>\s]+", "", first_line[:24]).upper()
        if not (clean_first.startswith("ĐÚNG.") or clean_first.startswith("SAI.")):
            errs.append(f"TRUE_FALSE line 1 must start with ĐÚNG. or SAI. (got '{first_line[:32]}')")
    return errs


def score_rollout(
    row: Dict[str, Any],
    candidate_text: str,
    store: Any = None,
    *,
    tokenizer: Any = None,
) -> Dict[str, Any]:
    """Deterministically score a C3b rollout for Task A (SLOT_EXTRACT) or Task B (LEGAL_SYNTHESIS)."""
    raw = (candidate_text or "").strip()
    meta = row.get("metadata") or {}
    mode = str(row.get("mode") or meta.get("mode") or "").strip().upper()
    task_type = str(meta.get("task_type") or row.get("task_type") or "LEGAL_SYNTHESIS").strip().upper()
    is_abstain = bool(meta.get("is_abstain", row.get("is_abstain", False)))
    tok_count = _count_tokens(raw, tokenizer)

    if task_type == "SLOT_EXTRACT":
        errors: List[str] = []
        realism = 0.0
        if not raw:
            return {
                "passed": False,
                "score": 0.0,
                "realism_score": 0.0,
                "errors": ["empty candidate"],
                "has_think": False,
                "token_count": 0,
                "hygiene_ok": False,
                "barem_ok": False,
            }
        if "<think>" in raw or "</think>" in raw:
            errors.append("Task A SLOT_EXTRACT must contain zero <think> tags")
        if _EMOJI_RE.search(raw):
            errors.append("decorative emoji detected")

        parsed_obj: Optional[Dict[str, Any]] = None
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                parsed_obj = loaded
                realism += 0.25
            else:
                errors.append("Task A output JSON must be an object")
        except json.JSONDecodeError as exc:
            errors.append(f"invalid JSON: {exc}")

        schema_name = str(meta.get("target_schema") or row.get("target_schema") or "").strip()
        gt_raw = meta.get("ground_truth_slots") or meta.get("case_state") or meta.get("age_input")
        if not schema_name:
            if mode == "CIVIL_INHERIT" or (isinstance(gt_raw, dict) and "deceased_name" in gt_raw):
                schema_name = "InheritanceCaseState"
            else:
                schema_name = "CriminalAgeInput"

        if parsed_obj is not None:
            from VietLawAssist_Cloud_V2.contracts.solver_models import CriminalAgeInput, InheritanceCaseState
            from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age
            from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance

            if schema_name == "InheritanceCaseState":
                try:
                    pred_state = InheritanceCaseState.model_validate(parsed_obj)
                    realism += 0.25
                    pred_res = solve_inheritance(pred_state)
                    realism += 0.15
                    if isinstance(gt_raw, dict):
                        gold_state = InheritanceCaseState.model_validate(gt_raw)
                        gold_res = solve_inheritance(gold_state)
                        if pred_res.net_estate_vnd != gold_res.net_estate_vnd:
                            errors.append(f"net_estate_vnd {pred_res.net_estate_vnd} != {gold_res.net_estate_vnd}")
                        else:
                            realism += 0.15
                        if pred_res.state_escheat_622_vnd != gold_res.state_escheat_622_vnd:
                            errors.append(
                                f"state_escheat_622_vnd {pred_res.state_escheat_622_vnd} != {gold_res.state_escheat_622_vnd}"
                            )
                        pred_allocs = sorted(
                            (a.relation.value, a.exact_fraction, a.amount_vnd) for a in pred_res.allocations
                        )
                        gold_allocs = sorted(
                            (a.relation.value, a.exact_fraction, a.amount_vnd) for a in gold_res.allocations
                        )
                        if pred_allocs != gold_allocs:
                            errors.append(f"allocations mismatch: {pred_allocs} != {gold_allocs}")
                        else:
                            realism += 0.15
                except Exception as exc:
                    errors.append(f"InheritanceCaseState validation/solver error: {exc}")
            else:
                try:
                    pred_inp = CriminalAgeInput.model_validate(parsed_obj)
                    realism += 0.25
                    art417 = bool(meta.get("art_417_applied", False))
                    db_p = getattr(store, "db_path", None)
                    pred_res = solve_criminal_age(pred_inp, art_417_applied=art417, db_path=db_p)
                    realism += 0.15
                    if isinstance(gt_raw, dict):
                        gold_inp = CriminalAgeInput.model_validate(gt_raw)
                        gold_res = solve_criminal_age(gold_inp, art_417_applied=art417, db_path=db_p)
                        if pred_res.liable_for_criminal_responsibility != gold_res.liable_for_criminal_responsibility:
                            errors.append(
                                f"liable {pred_res.liable_for_criminal_responsibility} != {gold_res.liable_for_criminal_responsibility}"
                            )
                        else:
                            realism += 0.15
                        if pred_res.severity_resolved != gold_res.severity_resolved:
                            errors.append(
                                f"severity {pred_res.severity_resolved.value} != {gold_res.severity_resolved.value}"
                            )
                        else:
                            realism += 0.15
                except Exception as exc:
                    errors.append(f"CriminalAgeInput validation/solver error: {exc}")

        passed = len(errors) == 0
        return {
            "passed": passed,
            "score": 1.0 if passed else round(min(0.85, realism), 4),
            "realism_score": round(realism, 4),
            "errors": errors,
            "has_think": False,
            "token_count": tok_count,
            "hygiene_ok": ("<think>" not in raw and "</think>" not in raw and not _EMOJI_RE.search(raw)),
            "barem_ok": passed,
        }

    # Task B: LEGAL_SYNTHESIS
    errors = []
    hygiene_errors: List[str] = []
    think, visible, balanced = _split_think_and_visible(raw)
    has_think = ("<think>" in raw) and ("</think>" in raw) and balanced

    if not balanced:
        hygiene_errors.append("unbalanced <think>...</think> tags")
    if _EMOJI_RE.search(raw):
        hygiene_errors.append("decorative emoji detected")
    for label, pat in _FORBIDDEN_LEAK_PATTERNS:
        if pat.search(raw):
            hygiene_errors.append(f"forbidden internal label '{label}'")
    if not visible.strip():
        hygiene_errors.append("empty visible answer")
    elif not is_abstain and mode != "FREE_CHAT" and len(visible.strip()) < 180:
        hygiene_errors.append(f"stub visible answer ({len(visible.strip())} < 180 chars)")
    if not is_abstain and think and len(visible.strip()) < len(think.strip()):
        hygiene_errors.append("visible answer shorter than <think>")
    errors.extend(hygiene_errors)

    barem_errors = _check_mode_barem_headers(visible, mode=mode, is_abstain=is_abstain)
    errors.extend(barem_errors)

    # Symbolic math & boundary checks
    if not is_abstain:
        if mode == "CIVIL_INHERIT" and isinstance(meta.get("case_state"), dict):
            from VietLawAssist_Cloud_V2.contracts.solver_models import InheritanceCaseState
            from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance

            try:
                st = InheritanceCaseState.model_validate(meta["case_state"])
                res = solve_inheritance(st)
                if not _amount_present_in_text(res.net_estate_vnd, visible):
                    errors.append(f"missing net_estate '{res.net_estate_vnd:,}'")
                for alloc in res.allocations:
                    if not _amount_present_in_text(alloc.amount_vnd, visible):
                        errors.append(f"missing allocation '{alloc.amount_vnd:,}' for {alloc.heir_name}")
                    if alloc.exact_fraction != "0" and alloc.exact_fraction not in visible:
                        errors.append(f"missing fraction '{alloc.exact_fraction}' for {alloc.heir_name}")
                if res.state_escheat_622_vnd > 0:
                    if not _amount_present_in_text(res.state_escheat_622_vnd, visible) or "622" not in visible:
                        errors.append(f"missing Art. 622 state escheat '{res.state_escheat_622_vnd:,}'")
                if not st.has_valid_will:
                    vis_low = visible.lower()
                    if re.search(r"điều\s+644\b", vis_low) or "blds2015_d644" in vis_low:
                        errors.append("intestate case wrongly cites Điều 644")
            except Exception as exc:
                errors.append(f"inheritance verifier error: {exc}")

        elif mode == "CRIMINAL_AGE" and isinstance(meta.get("age_input"), dict):
            from VietLawAssist_Cloud_V2.contracts.solver_models import CriminalAgeInput
            from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
            from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age

            try:
                inp = CriminalAgeInput.model_validate(meta["age_input"])
                art417 = bool(meta.get("art_417_applied", False))
                db_p = getattr(store, "db_path", None)
                res = solve_criminal_age(inp, art_417_applied=art417, db_path=db_p)
                vis_low = visible.lower()
                exp_p = (
                    "phải chịu trách nhiệm hình sự"
                    if res.liable_for_criminal_responsibility
                    else "không phải chịu trách nhiệm hình sự"
                )
                wrong_p = (
                    "không phải chịu trách nhiệm hình sự"
                    if res.liable_for_criminal_responsibility
                    else "phải chịu trách nhiệm hình sự"
                )
                if exp_p not in vis_low:
                    errors.append(f"missing verdict '{exp_p}'")
                elif res.liable_for_criminal_responsibility and wrong_p in vis_low:
                    errors.append(f"contradictory verdict '{wrong_p}'")
                if not art417:
                    if any(c.article_number == 417 for c in parse_legal_query(visible).citations):
                        errors.append("wrongly cites Điều 417 when art_417_applied=False")
            except Exception as exc:
                errors.append(f"criminal_age verifier error: {exc}")

        elif mode == "VPPL_ELEMENTS" and meta.get("is_vppl") is False:
            from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

            norm_v = normalize_for_search(visible)
            neg_markers = (
                "khong phai vi pham phap luat",
                "khong phai la vi pham phap luat",
                "khong phai vppl",
                "khong cau thanh vi pham phap luat",
                "khong cau thanh vppl",
                "su kien bat ngo",
                "phong ve chinh dang",
                "tinh the cap thiet",
                "chua du tuoi",
            )
            if not any(m in norm_v for m in neg_markers):
                errors.append("non-VPPL case missing non-VPPL conclusion")

        # 100% In-Context Citation Grounding + Active DB check
        try:
            from VietLawAssist_Cloud_V2.training.audit_training_data import _parse_legal_citations_v22

            parsed_citations = _parse_legal_citations_v22(visible)
        except Exception:
            from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

            parsed_citations = parse_legal_query(visible).citations

        rag_ctx = _extract_rag_context_from_prompt(row.get("prompt"))
        is_quoted_hist = meta.get("abstain_reason") == "PASS_QUOTED_TEXT"
        for cit in parsed_citations:
            if is_quoted_hist:
                continue
            label = f"{cit.law_code} Điều {cit.article_number}" if cit.law_code else f"Điều {cit.article_number}"
            active_laws: Optional[List[str]] = None
            if store is not None:
                active_hits = store.exact_article_lookup(cit.law_code, cit.article_number, include_inactive=False)
                if not active_hits:
                    errors.append(f"inactive or non-existent DB citation '{label}'")
                    continue
                active_laws = [str(h.law_code).upper() for h in active_hits if h.law_code]
            if cit.law_code is not None:
                in_ctx = _citation_in_rag_context(cit.law_code, cit.article_number, rag_ctx)
            elif active_laws:
                in_ctx = any(_citation_in_rag_context(lc, cit.article_number, rag_ctx) for lc in active_laws)
            else:
                in_ctx = _citation_in_rag_context(None, cit.article_number, rag_ctx)
            if not in_ctx:
                errors.append(f"out-of-context citation '{label}' absent from prompt [CĂN CỨ PHÁP LÝ]")

    hygiene_ok = len(hygiene_errors) == 0
    barem_ok = len(barem_errors) == 0
    passed = len(errors) == 0

    realism = 0.0
    if hygiene_ok:
        realism += 0.35
    if barem_ok:
        realism += 0.35
    if has_think or is_abstain:
        realism += 0.15
    if len(visible.strip()) >= 220:
        realism += 0.10
    if len(errors) == 1:
        realism += 0.05

    return {
        "passed": passed,
        "score": 1.0 if passed else round(min(0.89, realism), 4),
        "realism_score": round(realism, 4),
        "errors": errors,
        "has_think": has_think,
        "token_count": tok_count,
        "hygiene_ok": hygiene_ok,
        "barem_ok": barem_ok,
    }


def check_gate7_pair(
    chosen_text: str,
    rejected_text: str,
    *,
    tokenizer: Any = None,
    min_ratio: float = DEFAULT_MIN_LENGTH_RATIO,
    max_ratio: float = DEFAULT_MAX_LENGTH_RATIO,
) -> Tuple[bool, Dict[str, Any]]:
    """Verify Gate 7 <think> symmetry, length ratio bounds [0.75, 1.30], and clean non-identical pair."""
    c = (chosen_text or "").strip()
    r = (rejected_text or "").strip()
    if not c or not r or c == r:
        return False, {"reason": "empty_or_identical"}
    if _DPO_PREFIX_RE.search(c) or _DPO_PREFIX_RE.search(r):
        return False, {"reason": "forbidden_dpo_prefix"}
    if _EMOJI_RE.search(c) or _EMOJI_RE.search(r):
        return False, {"reason": "emoji_detected"}

    _, _, c_bal = _split_think_and_visible(c)
    _, _, r_bal = _split_think_and_visible(r)
    if not c_bal or not r_bal:
        return False, {"reason": "unbalanced_think"}

    c_has_think = ("<think>" in c) and ("</think>" in c)
    r_has_think = ("<think>" in r) and ("</think>" in r)
    if c_has_think != r_has_think:
        return False, {"reason": "think_asymmetry", "chosen_think": c_has_think, "rejected_think": r_has_think}

    c_tok = _count_tokens(c, tokenizer)
    r_tok = _count_tokens(r, tokenizer)
    ratio = r_tok / max(1, c_tok)
    if ratio < min_ratio or ratio > max_ratio:
        return False, {
            "reason": "length_ratio_out_of_bounds",
            "chosen_tokens": c_tok,
            "rejected_tokens": r_tok,
            "ratio": round(ratio, 4),
        }

    c_chars = len(c)
    r_chars = len(r)
    char_ratio = r_chars / max(1, c_chars)
    if char_ratio < min_ratio or char_ratio > max_ratio:
        return False, {
            "reason": "char_length_ratio_out_of_bounds",
            "chosen_tokens": c_tok,
            "rejected_tokens": r_tok,
            "ratio": round(ratio, 4),
            "chosen_chars": c_chars,
            "rejected_chars": r_chars,
            "char_ratio": round(char_ratio, 4),
        }

    return True, {
        "chosen_tokens": c_tok,
        "rejected_tokens": r_tok,
        "ratio": round(ratio, 4),
        "char_ratio": round(char_ratio, 4),
        "think_symmetry": True,
    }


def select_on_policy_pair(
    row: Dict[str, Any],
    rollouts: Sequence[str],
    *,
    store: Any = None,
    tokenizer: Any = None,
    adapter_sha256: str = "",
    n_rollouts: int = DEFAULT_N_ROLLOUTS,
    temperature: float = DEFAULT_TEMPERATURE,
    min_ratio: float = DEFAULT_MIN_LENGTH_RATIO,
    max_ratio: float = DEFAULT_MAX_LENGTH_RATIO,
) -> Tuple[Optional[Dict[str, Any]], str, Dict[str, Any]]:
    """Pair highest PASS rollout with highest-realism FAIL rollout under Gate 7, or honest seed fallback."""
    scored: List[Tuple[str, Dict[str, Any]]] = [
        (cand, score_rollout(row, cand, store, tokenizer=tokenizer))
        for cand in rollouts
    ]
    pass_items = [(txt, sc) for txt, sc in scored if sc["passed"]]
    fail_items = [(txt, sc) for txt, sc in scored if not sc["passed"]]

    if pass_items and fail_items:
        best_pair: Optional[Tuple[Tuple[str, Dict[str, Any]], Tuple[str, Dict[str, Any]], Dict[str, Any]]] = None
        best_rank = (-1.0, -1.0, -1.0)
        for p_txt, p_sc in pass_items:
            for f_txt, f_sc in fail_items:
                ok, g7_info = check_gate7_pair(
                    p_txt, f_txt, tokenizer=tokenizer, min_ratio=min_ratio, max_ratio=max_ratio
                )
                if not ok:
                    continue
                ratio_closeness = -abs(1.0 - float(g7_info["ratio"]))
                rank = (float(p_sc["score"]), float(f_sc["realism_score"]), ratio_closeness)
                if rank > best_rank:
                    best_rank = rank
                    best_pair = ((p_txt, p_sc), (f_txt, f_sc), g7_info)

        if best_pair is not None:
            (p_txt, p_sc), (f_txt, f_sc), g7_info = best_pair
            meta = dict(row.get("metadata") or {})
            meta["rejected_source"] = "on_policy_c3b"
            meta["rollout_provenance"] = {
                "adapter_sha256": adapter_sha256,
                "n_rollouts": int(n_rollouts),
                "temperature": float(temperature),
                "chosen_tokens": g7_info["chosen_tokens"],
                "rejected_tokens": g7_info["rejected_tokens"],
                "length_ratio": g7_info["ratio"],
                "fail_errors": f_sc["errors"][:5],
            }
            out_row = {
                "id": row["id"],
                "mode": row.get("mode", meta.get("mode", "")),
                "scenario_family_id": row.get("scenario_family_id") or meta.get("scenario_family_id", ""),
                "prompt": row["prompt"],
                "chosen": [{"role": "assistant", "content": p_txt.strip()}],
                "rejected": [{"role": "assistant", "content": f_txt.strip()}],
                "metadata": meta,
            }
            if row.get("error_category"):
                out_row["error_category"] = row["error_category"]
            return out_row, "on_policy_c3b", {"pass_count": len(pass_items), "fail_count": len(fail_items), **g7_info}

        tie_reason = "gate7_rejected_on_policy_pairs"
    elif not fail_items:
        tie_reason = "all_rollouts_passed"
    else:
        tie_reason = "all_rollouts_failed"

    # Honest fallback: ONLY keep existing seed pair if it passes Gate 7, tagged off_policy_hard_negative
    seed_chosen = _extract_msg_text(row.get("chosen")).strip()
    seed_rejected = _extract_msg_text(row.get("rejected")).strip()
    if seed_chosen and seed_rejected:
        ok, g7_info = check_gate7_pair(
            seed_chosen, seed_rejected, tokenizer=tokenizer, min_ratio=min_ratio, max_ratio=max_ratio
        )
        if ok:
            meta = dict(row.get("metadata") or {})
            meta["rejected_source"] = "off_policy_hard_negative"
            meta.pop("rollout_provenance", None)
            out_row = {
                "id": row["id"],
                "mode": row.get("mode", meta.get("mode", "")),
                "scenario_family_id": row.get("scenario_family_id") or meta.get("scenario_family_id", ""),
                "prompt": row["prompt"],
                "chosen": [{"role": "assistant", "content": seed_chosen}],
                "rejected": [{"role": "assistant", "content": seed_rejected}],
                "metadata": meta,
            }
            if row.get("error_category"):
                out_row["error_category"] = row["error_category"]
            return out_row, "off_policy_hard_negative", {"tie_reason": tie_reason, **g7_info}

    return None, "dropped", {"tie_reason": tie_reason, "pass_count": len(pass_items), "fail_count": len(fail_items)}


def format_chatml_generation_prompt(prompt_msgs: Sequence[Dict[str, str]], tokenizer: Any = None) -> str:
    """Format ChatML prompt ending at assistant generation turn."""
    if tokenizer is not None and hasattr(tokenizer, "apply_chat_template"):
        try:
            rendered = tokenizer.apply_chat_template(
                list(prompt_msgs), tokenize=False, add_generation_prompt=True
            )
            if isinstance(rendered, str) and rendered:
                return rendered
        except Exception:
            pass
    parts = [
        f"<|im_start|>{m.get('role', 'user')}\n{m.get('content', '')}<|im_end|>\n"
        for m in prompt_msgs
    ]
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def clean_generated_reply(text: str) -> str:
    """Strip ChatML end/pad tokens while keeping <think>...</think> intact."""
    cleaned = text or ""
    for marker in ("<|im_end|>", "</|im_end|>", "<|endoftext|>", "<|end|>"):
        if marker in cleaned:
            cleaned = cleaned.split(marker, 1)[0]
    return cleaned.strip()


def generate_rollouts_hf(
    model: Any,
    tokenizer: Any,
    prompt_msgs: Sequence[Dict[str, str]],
    *,
    n_rollouts: int = DEFAULT_N_ROLLOUTS,
    temperature: float = DEFAULT_TEMPERATURE,
    top_p: float = DEFAULT_TOP_P,
    max_new_tokens: int = DEFAULT_MAX_NEW_TOKENS,
    max_prompt_tokens: int = DEFAULT_MAX_PROMPT_TOKENS,
    batch_size: int = 4,
) -> List[str]:
    """Generate n_rollouts continuations via HuggingFace model.generate with <|im_end|> stop handling."""
    import torch

    prompt_str = format_chatml_generation_prompt(prompt_msgs, tokenizer)
    encoded = tokenizer(
        prompt_str,
        return_tensors="pt",
        truncation=True,
        max_length=max_prompt_tokens,
        add_special_tokens=False,
    )
    try:
        device = next(model.parameters()).device
    except Exception:
        device = torch.device("cpu")
    input_ids = encoded["input_ids"].to(device)
    attention_mask = encoded.get("attention_mask")
    if attention_mask is None:
        attention_mask = torch.ones_like(input_ids)
    else:
        attention_mask = attention_mask.to(device)
    prompt_len = int(input_ids.shape[1])

    eos_ids: List[int] = []
    if getattr(tokenizer, "eos_token_id", None) is not None:
        eos_ids.append(int(tokenizer.eos_token_id))
    if hasattr(tokenizer, "convert_tokens_to_ids"):
        for tok_str in ("<|im_end|>", "</|im_end|>"):
            try:
                tid = tokenizer.convert_tokens_to_ids(tok_str)
                unk_id = getattr(tokenizer, "unk_token_id", None)
                if isinstance(tid, int) and tid >= 0 and tid != unk_id and tid not in eos_ids:
                    eos_ids.append(tid)
            except Exception:
                pass
    pad_id = getattr(tokenizer, "pad_token_id", None)
    if pad_id is None and eos_ids:
        pad_id = eos_ids[0]

    was_training = bool(getattr(model, "training", False))
    model.eval()
    results: List[str] = []
    remaining = max(1, int(n_rollouts))
    chunk = max(1, int(batch_size))
    do_sample = float(temperature) > 0.0

    try:
        with torch.no_grad():
            while remaining > 0:
                cur_n = min(chunk, remaining)
                gen_kwargs: Dict[str, Any] = {
                    "input_ids": input_ids,
                    "attention_mask": attention_mask,
                    "max_new_tokens": int(max_new_tokens),
                    "do_sample": do_sample,
                    "num_return_sequences": cur_n,
                }
                if do_sample:
                    gen_kwargs["temperature"] = float(temperature)
                    gen_kwargs["top_p"] = float(top_p)
                if pad_id is not None:
                    gen_kwargs["pad_token_id"] = int(pad_id)
                if eos_ids:
                    gen_kwargs["eos_token_id"] = eos_ids[0] if len(eos_ids) == 1 else eos_ids
                oom_retry = False
                try:
                    out_ids = model.generate(**gen_kwargs)
                except RuntimeError as exc:
                    if "out of memory" in str(exc).lower() and chunk > 1:
                        import traceback

                        if exc.__traceback__ is not None:
                            traceback.clear_frames(exc.__traceback__)
                        oom_retry = True
                    else:
                        raise
                if oom_retry:
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                    chunk = 1
                    continue
                for seq in out_ids:
                    gen_tokens = seq[prompt_len:]
                    raw_txt = tokenizer.decode(gen_tokens, skip_special_tokens=False)
                    results.append(clean_generated_reply(raw_txt))
                remaining -= cur_n
    finally:
        if was_training:
            model.train()
    return results


def _write_jsonl(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
        newline="\n",
    )


def run_preflight_check(
    *,
    prompts_file: Optional[str] = None,
    train_file: Optional[str] = None,
    val_file: Optional[str] = None,
    init_adapter: Optional[str] = None,
    base_model: str = DEFAULT_BASE_MODEL,
    db_path: Optional[Path] = None,
    n_rollouts: int = DEFAULT_N_ROLLOUTS,
    temperature: float = DEFAULT_TEMPERATURE,
    top_p: float = DEFAULT_TOP_P,
    max_new_tokens: int = DEFAULT_MAX_NEW_TOKENS,
) -> Dict[str, Any]:
    """Zero-VRAM preflight check verifying C3b adapter, DPO prompts, and corpus DB."""
    work_dir = _get_work_dir()
    rows, info = resolve_harvest_prompts(prompts_file, train_file, val_file)
    if not rows:
        raise FileNotFoundError("Missing dpo_prompts_v22.jsonl or train_dpo_v2.jsonl/val_dpo_v2.jsonl")
    c3b_dir, c3b_sha = resolve_c3b_adapter(init_adapter)
    if not c3b_dir:
        raise FileNotFoundError("Missing Stage 1 C3b adapter (vietlaw_c3b_sft_lora.zip or adapter_config.json)")
    resolved_db = resolve_db_path(db_path)

    manifest = {
        "status": "READY",
        "stage": "STAGE_1B_ON_POLICY_HARVEST_C3B_V22",
        "base_model": base_model,
        "c3b_adapter_dir": c3b_dir,
        "c3b_adapter_sha256": c3b_sha,
        "db_path": str(resolved_db) if resolved_db else None,
        "prompts_info": info,
        "n_rollouts": int(n_rollouts),
        "temperature": float(temperature),
        "top_p": float(top_p),
        "max_new_tokens": int(max_new_tokens),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", "0"),
        "working_dir": str(work_dir),
    }
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "stage1b_harvest_preflight.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def harvest(
    *,
    prompts_file: Optional[str] = None,
    train_file: Optional[str] = None,
    val_file: Optional[str] = None,
    init_adapter: Optional[str] = None,
    base_model: str = DEFAULT_BASE_MODEL,
    db_path: Optional[Path] = None,
    n_rollouts: int = DEFAULT_N_ROLLOUTS,
    temperature: float = DEFAULT_TEMPERATURE,
    top_p: float = DEFAULT_TOP_P,
    max_new_tokens: int = DEFAULT_MAX_NEW_TOKENS,
    max_prompt_tokens: int = DEFAULT_MAX_PROMPT_TOKENS,
    max_hours: float = 4.0,
    smoke_steps: int = 0,
    model_override: Any = None,
    tokenizer_override: Any = None,
    generate_fn: Optional[Callable[[Dict[str, Any], int], List[str]]] = None,
) -> Dict[str, Any]:
    """Run Stage 1b On-Policy C3b rollout harvest, deterministic scoring, Gate 7 pairing & zip packaging."""
    os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("CUDA_VISIBLE_DEVICES", "0")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

    work_dir = _get_work_dir()
    work_dir.mkdir(parents=True, exist_ok=True)
    rows, info = resolve_harvest_prompts(prompts_file, train_file, val_file)
    if not rows:
        raise FileNotFoundError("Missing dpo_prompts_v22.jsonl or train_dpo_v2.jsonl/val_dpo_v2.jsonl")

    c3b_dir, adapter_sha = resolve_c3b_adapter(init_adapter)
    if not c3b_dir and model_override is None and generate_fn is None:
        raise FileNotFoundError("Missing Stage 1 C3b adapter (vietlaw_c3b_sft_lora.zip or adapter_config.json)")
    adapter_sha = adapter_sha or "override-in-memory"

    resolved_db = resolve_db_path(db_path)
    store = None
    if resolved_db is not None:
        from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

        store = CorpusStore(resolved_db)

    model = model_override
    tokenizer = tokenizer_override
    loaded_internally = False

    if generate_fn is None and model is None:
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token
        tokenizer.padding_side = "left"

        if torch.cuda.is_available():
            from transformers import BitsAndBytesConfig

            os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
            bnb_config = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch.float16,
                bnb_4bit_use_double_quant=True,
            )
            base = AutoModelForCausalLM.from_pretrained(
                base_model,
                quantization_config=bnb_config,
                device_map={"": 0},
                trust_remote_code=True,
                torch_dtype=torch.float16,
            )
        else:
            base = AutoModelForCausalLM.from_pretrained(
                base_model,
                trust_remote_code=True,
                torch_dtype=torch.float32,
            )
        model = PeftModel.from_pretrained(base, c3b_dir, is_trainable=False)
        model.eval()
        loaded_internally = True

    if model is not None:
        if getattr(model, "config", None) is not None and hasattr(model.config, "use_cache"):
            model.config.use_cache = True
        if hasattr(model, "get_base_model"):
            try:
                base_m = model.get_base_model()
                if getattr(base_m, "config", None) is not None and hasattr(base_m.config, "use_cache"):
                    base_m.config.use_cache = True
            except Exception:
                pass

    if smoke_steps > 0:
        target_rows = rows[: max(1, int(smoke_steps))]
    else:
        target_rows = rows

    budget = SafeTimeBudgetCallback(max_hours)
    train_out: List[Dict[str, Any]] = []
    val_out: List[Dict[str, Any]] = []

    counts: Dict[str, int] = {
        "total_prompts": len(target_rows),
        "processed": 0,
        "on_policy_c3b": 0,
        "off_policy_hard_negative": 0,
        "dropped": 0,
        "all_rollouts_passed": 0,
        "all_rollouts_failed": 0,
        "gate7_rejected_on_policy_pairs": 0,
    }

    try:
        for idx, row in enumerate(target_rows):
            if budget.should_halt():
                print(
                    f"[WARN] Harvest halted at {idx}/{len(target_rows)} due to time budget.",
                    flush=True,
                )
                break

            if generate_fn is not None:
                rollouts = list(generate_fn(row, n_rollouts))
            else:
                rollouts = generate_rollouts_hf(
                    model,
                    tokenizer,
                    row["prompt"],
                    n_rollouts=n_rollouts,
                    temperature=temperature,
                    top_p=top_p,
                    max_new_tokens=max_new_tokens,
                    max_prompt_tokens=max_prompt_tokens,
                )

            paired, source_tag, diag = select_on_policy_pair(
                row,
                rollouts,
                store=store,
                tokenizer=tokenizer,
                adapter_sha256=adapter_sha,
                n_rollouts=n_rollouts,
                temperature=temperature,
            )
            counts["processed"] += 1
            counts[source_tag] = counts.get(source_tag, 0) + 1
            if "tie_reason" in diag:
                tr = str(diag["tie_reason"])
                counts[tr] = counts.get(tr, 0) + 1

            if paired is not None:
                split = str(row.get("split", "train")).lower()
                if split == "val":
                    val_out.append(paired)
                else:
                    train_out.append(paired)

            if (idx + 1) % 5 == 0 or (idx + 1) == len(target_rows):
                print(
                    f"[HARVEST {idx + 1}/{len(target_rows)}] "
                    f"on_policy={counts['on_policy_c3b']} fallback={counts['off_policy_hard_negative']} "
                    f"dropped={counts['dropped']} elapsed={budget.elapsed_sec():.1f}s",
                    flush=True,
                )
    finally:
        if store is not None:
            store.close()
        if loaded_internally:
            del model
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
            gc.collect()

    train_jsonl = work_dir / "train_dpo_v2.jsonl"
    val_jsonl = work_dir / "val_dpo_v2.jsonl"
    _write_jsonl(train_jsonl, train_out)
    _write_jsonl(val_jsonl, val_out)

    telemetry = {
        "stage": "STAGE_1B_ON_POLICY_HARVEST_C3B_V22",
        "adapter_dir": c3b_dir,
        "adapter_sha256": adapter_sha,
        "n_rollouts": int(n_rollouts),
        "temperature": float(temperature),
        "top_p": float(top_p),
        "max_new_tokens": int(max_new_tokens),
        "prompts_info": info,
        "counts": counts,
        "output_counts": {"train": len(train_out), "val": len(val_out)},
        "halted_by_budget": budget.halted,
        "elapsed_sec": round(budget.elapsed_sec(), 2),
    }
    telem_path = work_dir / "harvest_telemetry.json"
    telem_path.write_text(json.dumps(telemetry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    zip_path = work_dir / DEFAULT_OUTPUT_ZIP_NAME
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(train_jsonl, arcname="train_dpo_v2.jsonl")
        zf.write(val_jsonl, arcname="val_dpo_v2.jsonl")
        zf.write(telem_path, arcname="harvest_telemetry.json")
    zip_sha = _write_sha256_sidecar(zip_path)
    telemetry["zip_path"] = str(zip_path)
    telemetry["zip_sha256"] = zip_sha
    telem_path.write_text(json.dumps(telemetry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"[OK] Exported On-Policy DPO archive: {zip_path} (sha256={zip_sha[:12]})", flush=True)
    return telemetry


def sync_notebook(notebook_path: Path = DEFAULT_NOTEBOOK_PATH) -> Dict[str, Any]:
    """Generate clean 2-cell Turnkey Kaggle Notebook embedding SHA-256-verified harvest_on_policy_c3b.py."""
    src_bytes = _SCRIPT_PATH.read_bytes()
    src_sha = hashlib.sha256(src_bytes).hexdigest()
    b64_str = base64.b64encode(zlib.compress(src_bytes, level=9)).decode("ascii")
    b64_chunks = [b64_str[i : i + 96] for i in range(0, len(b64_str), 96)]

    cell1_lines = [
        "# CELL 1: PREFLIGHT, FAIL-FAST PINNED DEPS & EMBEDDED-FIRST STAGING (0 MB VRAM)\n",
        "import base64, glob, hashlib, importlib, os, shutil, subprocess, sys, zlib\n",
        "from pathlib import Path\n\n",
        f'EMBEDDED_SHA256 = "{src_sha}"\n',
        "EMBEDDED_ZLIB_B64 = (\n",
        *[f'    "{c}"\n' for c in b64_chunks],
        ")\n\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        "WORK_DIR.mkdir(parents=True, exist_ok=True)\n",
        'STAGED = WORK_DIR / "harvest_on_policy_c3b.py"\n\n',
        'if shutil.which("nvidia-smi"):\n',
        '    print(subprocess.check_output(["nvidia-smi", "--query-gpu=index,name,memory.total", "--format=csv,noheader"], text=True).strip(), flush=True)\n\n',
        'if os.environ.get("VIETLAW_SKIP_PIP", "0") != "1":\n',
        "    subprocess.run([\n",
        '        sys.executable, "-m", "pip", "install", "-q", "--no-warn-conflicts",\n',
        '        "transformers>=4.46.0,<4.52.0", "peft>=0.13.0,<0.16.0",\n',
        '        "bitsandbytes>=0.44.0", "accelerate>=0.34.0,<1.6.0", "pydantic>=2.7.0"\n',
        "    ], check=True)\n\n",
        'for pkg in ("torch", "transformers", "peft", "bitsandbytes", "accelerate", "pydantic"):\n',
        "    mod = importlib.import_module(pkg)\n",
        '    print(f"[DEP] {pkg}=={getattr(mod, \'__version__\', \'unknown\')}", flush=True)\n\n',
        'raw = zlib.decompress(base64.b64decode(EMBEDDED_ZLIB_B64.encode("ascii")))\n',
        "if hashlib.sha256(raw).hexdigest() != EMBEDDED_SHA256:\n",
        '    raise RuntimeError("[FAIL] Embedded SHA-256 mismatch!")\n',
        "STAGED.write_bytes(raw)\n",
        'if os.environ.get("VIETLAW_PREFER_INPUT_SCRIPT", "0") == "1":\n',
        '    found = glob.glob("/kaggle/input/**/harvest_on_policy_c3b.py", recursive=True)\n',
        "    if found:\n",
        "        shutil.copy2(found[0], STAGED)\n",
        '        print(f"[INFO] Overrode staged script from input: {found[0]}", flush=True)\n',
        'print(f"[OK] Staged {STAGED} sha256={hashlib.sha256(STAGED.read_bytes()).hexdigest()[:12]}", flush=True)\n',
        'subprocess.run([sys.executable, "-u", str(STAGED), "--preflight-check"], check=True)\n',
    ]
    cell2_lines = [
        "# CELL 2: CHẠY CÔ LẬP GPU 0 THU HOẠCH ON-POLICY C3b ROLLOUTS (n=4, T=0.75) + STREAM LOG LIVE\n",
        "import os, subprocess, sys\n",
        "from pathlib import Path\n\n",
        'WORK_DIR = Path(os.environ.get("VIETLAW_WORKING_DIR", "/kaggle/working")).resolve()\n',
        'STAGED = WORK_DIR / "harvest_on_policy_c3b.py"\n',
        'smoke_steps = int(os.environ.get("VIETLAW_SMOKE_STEPS", "0"))\n',
        "env = os.environ.copy()\n",
        'env["PYTHONUNBUFFERED"] = "1"\n',
        'env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"\n',
        'env["CUDA_VISIBLE_DEVICES"] = env.get("CUDA_VISIBLE_DEVICES", "0")\n',
        'env["TOKENIZERS_PARALLELISM"] = "false"\n',
        'env["OMP_NUM_THREADS"] = "1"\n',
        'env["MKL_NUM_THREADS"] = "1"\n',
        'env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"\n\n',
        'cmd = [sys.executable, "-u", str(STAGED), "--n-rollouts", "4", "--temperature", "0.75", "--top-p", "0.90", "--max-new-tokens", "1280"]\n',
        "if smoke_steps > 0:\n",
        '    cmd.extend(["--smoke-steps", str(smoke_steps)])\n',
        'print("[RUN]", " ".join(cmd), flush=True)\n',
        "proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)\n",
        "assert proc.stdout is not None\n",
        "for line in proc.stdout:\n",
        '    print(line, end="", flush=True)\n',
        "rc = proc.wait()\n",
        "if rc != 0:\n",
        '    raise RuntimeError(f"[FAIL] Stage 1b On-Policy C3b harvest failed with exit code {rc}")\n',
        'print("[OK] Stage 1b On-Policy C3b harvest completed cleanly.", flush=True)\n',
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": [
            {
                "cell_type": "markdown",
                "id": "phase4-s1b-hdr",
                "metadata": {},
                "source": [
                    "# VietLawAssist Cloud V2.2 — Stage 1b: On-Policy `C3b` Rollout Harvester\n\n",
                    "- **Accelerator:** `GPU T4 x2` | **Internet:** `ON` | **Inputs:** Phase 4 v2.2 Dataset (`dpo_prompts_v22.jsonl`) + Stage 1 Output (`vietlaw_c3b_sft_lora.zip`)\n",
                    "- **Rollout & Verifiers:** Sinh `n=4` rollouts (`temperature=0.75`, `top_p=0.90`, `max_new_tokens=1280`), chấm điểm tất định Task A (`SLOT_EXTRACT`) & Task B (Toán/100% trích dẫn trong ngữ cảnh/Barem/Vệ sinh), ghép cặp chuẩn Gate 7 (`<think>` đối xứng + tỷ lệ `0.75..1.30`).\n",
                    "- **Output:** `/kaggle/working/vietlaw_v22_on_policy_dpo.zip` (+ `.sha256`, `train_dpo_v2.jsonl`, `val_dpo_v2.jsonl`, `harvest_telemetry.json`).\n",
                    "- **Tùy chọn test nhanh:** Đặt `os.environ['VIETLAW_SMOKE_STEPS'] = '2'` trước Cell 2.\n",
                ],
            },
            {"cell_type": "code", "execution_count": None, "id": "phase4-s1b-c1", "metadata": {}, "outputs": [], "source": cell1_lines},
            {"cell_type": "code", "execution_count": None, "id": "phase4-s1b-c2", "metadata": {}, "outputs": [], "source": cell2_lines},
        ],
    }
    notebook_path.parent.mkdir(parents=True, exist_ok=True)
    notebook_path.write_text(json.dumps(nb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"notebook": str(notebook_path), "script_sha256": src_sha}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 1b On-Policy C3b Rollout Harvester.")
    parser.add_argument("--preflight-check", action="store_true")
    parser.add_argument("--sync-notebook", action="store_true")
    parser.add_argument("--prompts-file", type=str, default=None)
    parser.add_argument("--train-file", type=str, default=None)
    parser.add_argument("--val-file", type=str, default=None)
    parser.add_argument("--init-adapter", type=str, default=None)
    parser.add_argument("--base-model", type=str, default=DEFAULT_BASE_MODEL)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--n-rollouts", type=int, default=DEFAULT_N_ROLLOUTS)
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--top-p", type=float, default=DEFAULT_TOP_P)
    parser.add_argument("--max-new-tokens", type=int, default=DEFAULT_MAX_NEW_TOKENS)
    parser.add_argument("--max-prompt-tokens", type=int, default=DEFAULT_MAX_PROMPT_TOKENS)
    parser.add_argument("--max-hours", type=float, default=4.0)
    parser.add_argument("--smoke-steps", type=int, default=0)
    args = parser.parse_args(argv)

    if args.sync_notebook:
        print(json.dumps(sync_notebook(), ensure_ascii=False, indent=2))
        return 0
    if args.preflight_check:
        res = run_preflight_check(
            prompts_file=args.prompts_file,
            train_file=args.train_file,
            val_file=args.val_file,
            init_adapter=args.init_adapter,
            base_model=args.base_model,
            db_path=args.db_path,
            n_rollouts=args.n_rollouts,
            temperature=args.temperature,
            top_p=args.top_p,
            max_new_tokens=args.max_new_tokens,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    res = harvest(
        prompts_file=args.prompts_file,
        train_file=args.train_file,
        val_file=args.val_file,
        init_adapter=args.init_adapter,
        base_model=args.base_model,
        db_path=args.db_path,
        n_rollouts=args.n_rollouts,
        temperature=args.temperature,
        top_p=args.top_p,
        max_new_tokens=args.max_new_tokens,
        max_prompt_tokens=args.max_prompt_tokens,
        max_hours=args.max_hours,
        smoke_steps=args.smoke_steps,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
