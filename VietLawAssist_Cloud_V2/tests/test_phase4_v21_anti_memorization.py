"""Comprehensive tests for Phase 4 v2.1 Anti-Memorization Pipeline (Steps 1, 2, 3)."""

from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
from typing import Any, Dict, List

import pytest

from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH, DEFAULT_SHA_PATH, verify_freeze
from VietLawAssist_Cloud_V2.training.audit_training_data import (
    DEFAULT_ARTIFACTS_V21_DIR,
    _doc_id_mentioned_in_text,
    audit_datasets_v21,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.training.compile_human_llm_seeds import compile_seeds_to_v21_datasets
from VietLawAssist_Cloud_V2.training.export_corpus_catalog import (
    DEFAULT_CATALOG_PATH,
    export_corpus_catalog,
)
from VietLawAssist_Cloud_V2.training.generate_dpo_pairs import DPO_ERROR_CATEGORIES, generate_dpo_datasets
from VietLawAssist_Cloud_V2.training.generate_raft_sft import generate_raft_sft_datasets
from VietLawAssist_Cloud_V2.training import train_dpo_v2, train_raft_sft_v2


_TRAINING_DIR = DEFAULT_CATALOG_PATH.parent.parent
_SAMPLE_SEEDS_PATH = _TRAINING_DIR / "raw_seeds" / "sample_raw_seeds.jsonl"
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_P605_SNAPSHOT = _TRAINING_DIR.parent / "data" / "canonical_2026" / "p605_snapshot_2026-12-11.json"
# Hash of the sorted (clause_id, clause_number, content) rows for each reviewed article.
_P605_REVIEWED_CLAUSE_SHA = {
    "BLHS2015_D134": "4281c88208e92b03f52483860a3b5fad6693c90bc9a0c56e4bcf8063b22484d9",
    "BLHS2015_D138": "1c9672ff6827263cbed0833866890a22bed7671e8d4b7d7d39c20640a527fc61",
    "BLDS2015_D630": "92273b31b77df07def1fe45e738fa7e8d8adf781afdd5871e9323adbcd853467",
}


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _load_clean_sample_seeds() -> List[Dict[str, Any]]:
    """Load sample_raw_seeds.jsonl with Wave 1 textbook ID normalization (TH_TH_ -> TH_)."""
    rows = _load_jsonl(_SAMPLE_SEEDS_PATH)
    for row in rows:
        for key in ("oracle_doc_ids", "hard_distractor_ids"):
            if isinstance(row.get(key), list):
                row[key] = [
                    did.replace("TH_TH_", "TH_", 1) if isinstance(did, str) and did.startswith("TH_TH_") else did
                    for did in row[key]
                ]
    return rows


def _write_clean_sample_seeds(path: Path) -> Path:
    _write_jsonl(path, _load_clean_sample_seeds())
    return path


def _write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
        newline="\n",
    )


def _clone_dataset_dir(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for name in ("train_sft_v2.jsonl", "val_sft_v2.jsonl", "train_dpo_v2.jsonl", "val_dpo_v2.jsonl"):
        shutil.copy2(src_dir / name, dst_dir / name)


def _run_v21_audit(ds_dir: Path, **overrides: Any) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {
        "sft_train_path": ds_dir / "train_sft_v2.jsonl",
        "sft_val_path": ds_dir / "val_sft_v2.jsonl",
        "dpo_train_path": ds_dir / "train_dpo_v2.jsonl",
        "dpo_val_path": ds_dir / "val_dpo_v2.jsonl",
        "db_path": DEFAULT_DB_PATH,
        "holdout_path": DEFAULT_HOLDOUT_PATH,
        "sha_path": DEFAULT_SHA_PATH,
    }
    kwargs.update(overrides)
    return audit_datasets_v21(**kwargs)


class _DummyTokenCounterTokenizer:
    """Deterministic whitespace tokenizer mimicking Qwen2.5 apply_chat_template behavior."""

    def apply_chat_template(
        self,
        messages: List[Dict[str, str]],
        tokenize: bool = False,
        add_generation_prompt: bool = False,
    ) -> str:
        parts = [f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>" for m in messages]
        if add_generation_prompt:
            parts.append("<|im_start|>assistant\n")
        rendered = "\n".join(parts)
        if tokenize:
            return self(rendered, add_special_tokens=False)["input_ids"]
        return rendered

    def __call__(self, text: str, add_special_tokens: bool = False) -> Dict[str, List[int]]:
        toks = [idx for idx, _ in enumerate(text.split())]
        return {"input_ids": toks}

    def encode(self, text: str, add_special_tokens: bool = False) -> List[int]:
        return self(text, add_special_tokens=add_special_tokens)["input_ids"]


# ---------------------------------------------------------------------------
# STEP 1: Reviewed P6-05 Corpus Catalog + Holdout Guard
# ---------------------------------------------------------------------------


def _assert_p605_reviewed_clauses(conn: sqlite3.Connection) -> None:
    for article_id, expected in _P605_REVIEWED_CLAUSE_SHA.items():
        rows = conn.execute(
            "SELECT clause_id, clause_number, content FROM article_clauses WHERE article_id = ? ORDER BY clause_id",
            (article_id,),
        ).fetchall()
        payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        assert sha256(payload).hexdigest() == expected, f"Reviewed clauses changed: {article_id}"


def test_export_corpus_catalog_matches_p605_snapshot_without_holdout_leaks(
    tmp_path: Path, built_dbs: dict[str, Path],
) -> None:
    snapshot = json.loads(_P605_SNAPSHOT.read_text(encoding="utf-8"))
    db_path = built_dbs["vietlaw_db"]
    freeze = verify_freeze(DEFAULT_HOLDOUT_PATH, DEFAULT_SHA_PATH)
    assert freeze["matched"], freeze
    out_md = tmp_path / "CORPUS_CATALOG_263_FOR_CURATION.md"
    summary = export_corpus_catalog(output_path=out_md, db_path=db_path)
    assert summary["corpus_sha256"] == snapshot["corpus_sha256"]
    assert summary["articles_count"] == snapshot["articles"]
    assert summary["clauses_count"] == snapshot["clause_rows"]
    assert summary["textbook_count"] == snapshot["textbook_chunks"]
    assert summary["holdout_count"] == 100
    assert out_md.exists()

    md_text = out_md.read_text(encoding="utf-8")
    assert not _EMOJI_RE.search(md_text), "Catalog must contain zero decorative emojis"

    # The historical catalog and fresh export must both cover all document IDs.
    assert DEFAULT_CATALOG_PATH.exists()
    committed_md = DEFAULT_CATALOG_PATH.read_text(encoding="utf-8")
    assert not _EMOJI_RE.search(committed_md)

    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        _assert_p605_reviewed_clauses(conn)
        db_doc_ids = {row[0] for row in conn.execute("SELECT id FROM articles").fetchall()} | {
            row[0] for row in conn.execute("SELECT chunk_id FROM textbook_chunks").fetchall()
        }
    assert len(db_doc_ids) == 334
    for did in db_doc_ids:
        assert f"`{did}`" in committed_md, f"Catalog missing doc_id {did}"
        assert f"`{did}`" in md_text, f"Fresh export missing doc_id {did}"

    # Verify zero verbatim holdout questions or ground-truth answers appear in catalog
    holdout_data = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))
    for item in holdout_data["items"]:
        q = str(item.get("question", "")).strip()
        if len(q) > 40:
            assert q not in committed_md, f"Holdout question leaked verbatim: {item.get('id')}"
            assert q not in md_text, f"Holdout question leaked in export: {item.get('id')}"
        for kp in item.get("expected_key_points", []) or []:
            kp_s = str(kp).strip()
            if len(kp_s) >= 24:
                assert kp_s not in committed_md, f"Holdout expected_key_points leaked: {item.get('id')}"
                assert kp_s not in md_text, f"Holdout expected_key_points leaked in export: {item.get('id')}"


def test_p605_clause_guard_rejects_content_change_with_same_row_count(
    tmp_path: Path, built_dbs: dict[str, Path],
) -> None:
    broken = tmp_path / "corpus.db"
    shutil.copy2(built_dbs["vietlaw_db"], broken)
    with closing(sqlite3.connect(broken)) as conn:
        before = conn.execute("SELECT COUNT(*) FROM article_clauses").fetchone()
        updated = conn.execute(
            "UPDATE article_clauses SET content = ? WHERE clause_id = ?",
            ("Nội dung sai dùng để kiểm thử.", "BLDS2015_D630_K5"),
        )
        assert updated.rowcount == 1
        assert conn.execute("SELECT COUNT(*) FROM article_clauses").fetchone() == before
        with pytest.raises(AssertionError, match="Reviewed clauses changed: BLDS2015_D630"):
            _assert_p605_reviewed_clauses(conn)


# ---------------------------------------------------------------------------
# STEP 2: Seed Compiler + 8-Gate Anti-Memorization Audit + Sample Seeds
# ---------------------------------------------------------------------------


def test_compile_sample_seeds_passes_all_8_anti_memorization_gates(tmp_path: Path) -> None:
    out_dir = tmp_path / "compiled_v21"
    clean_seeds = _write_clean_sample_seeds(tmp_path / "clean_sample_seeds.jsonl")
    res = compile_seeds_to_v21_datasets(
        seed_files=[clean_seeds],
        out_dir=out_dir,
        include_samples=True,
        run_audit=True,
        package_zip=False,
    )
    audit = res["audit"]
    assert audit["passed"] is True, json.dumps(audit["error_samples"], ensure_ascii=False, indent=2)
    assert audit["audit_profile"] == "v2.1-8gates"

    gates = audit["gates"]
    assert gates["holdout_freeze_matched"] is True
    for k, v in gates.items():
        if k != "holdout_freeze_matched":
            assert v == 0, f"Gate failure in {k}: {audit['error_samples']}"

    counts = audit["counts"]
    assert counts["vppl_non_vppl_ratio"] >= 0.25
    assert counts["unique_think_opening_ratio"] >= 0.80
    assert counts["unique_answer_opening_ratio"] >= 0.80
    assert counts["max_sft_cross_split_jaccard"] < 0.45
    assert counts["max_dpo_cross_split_jaccard"] < 0.45
    assert counts["length_stats"]["sft_chatml_tokens"]["p50"] <= 1300
    assert counts["length_stats"]["sft_chatml_tokens"]["truncated_pct"] <= 5.0

    # Intestate CIVIL_INHERIT rows must not cite Article 644 in visible answer
    all_sft = _load_jsonl(out_dir / "train_sft_v2.jsonl") + _load_jsonl(out_dir / "val_sft_v2.jsonl")
    for row in all_sft:
        if row.get("mode") == "CIVIL_INHERIT":
            cs = (row.get("metadata") or {}).get("case_state") or {}
            if cs.get("has_valid_will") is False:
                ans = row["messages"][-1]["content"].split("</think>", 1)[-1]
                assert "Điều 644" not in ans, f"Intestate row {row['id']} cited Điều 644"

    # DPO rows must have 0% "[DPO]" prefix
    all_dpo = _load_jsonl(out_dir / "train_dpo_v2.jsonl") + _load_jsonl(out_dir / "val_dpo_v2.jsonl")
    assert len(all_dpo) >= 10
    for row in all_dpo:
        rej = row["rejected"][0]["content"]
        assert "[DPO]" not in rej

    # Verify committed artifacts_v21 also passes 8-Gate audit cleanly with 0% truncation
    assert (DEFAULT_ARTIFACTS_V21_DIR / "train_sft_v2.jsonl").exists()
    prod_audit = _run_v21_audit(DEFAULT_ARTIFACTS_V21_DIR)
    assert prod_audit["passed"] is True
    assert prod_audit["counts"]["length_stats"]["sft_chatml_tokens"]["truncated_pct"] == 0.0

    # Verify CIVIL_INHERIT intestate kept BLDS2015_D644 distractor and CRIMINAL_AGE kept BLTTHS2015_D417
    by_id = {r["id"]: r for r in all_sft}
    assert "BLDS2015_D644" in (by_id["SEED_INH_01"]["metadata"].get("distractor_doc_ids") or [])
    assert "BLTTHS2015_D417" in (by_id["SEED_AGE_01"]["metadata"].get("distractor_doc_ids") or [])
    assert "BLTTHS2015_D417" in (by_id["SEED_AGE_06"]["metadata"].get("oracle_doc_ids") or [])


def test_compile_with_on_policy_dpo_synthesized_dpo_and_full_dob_age(tmp_path: Path) -> None:
    on_policy_path = tmp_path / "on_policy_c3b_errors.jsonl"
    on_policy_seed = {
        "id": "ONPOL_VPPL_TEST_01",
        "mode": "VPPL_ELEMENTS",
        "scenario_family_id": "onpol_vppl_fam_01_minh",
        "is_vppl": False,
        "error_category": "FAULT_SELF_CONTRADICTION",
        "question": "Tại ngã tư đèn xanh, anh Hòa chạy đúng tốc độ quy định thì bất ngờ một người vượt đèn đỏ từ hẻm lao thẳng vào đầu xe dẫn tới tử vong. Anh Hòa đã phanh hết sức nhưng không thể tránh. Phân tích hành vi của anh Hòa.",
        "oracle_doc_ids": ["BLHS2015_D20", "TH_CH06_SEC02_EXCLUSIONS"],
        "hard_distractor_ids": ["BLHS2015_D128"],
        "answer": (
            "**Phần 1: Xác định hành vi có phải Vi phạm pháp luật (VPPL) không**\n"
            "- **Hành vi:** Anh Hòa điều khiển xe đúng làn và phanh tránh khẩn cấp.\n"
            "- **Tính trái pháp luật:** Không trái pháp luật.\n"
            "- **Có lỗi:** Không có lỗi (sự kiện bất ngờ theo Điều 20 BLHS 2015).\n"
            "- **Năng lực TNPL:** Bình thường nhưng thiếu lỗi.\n"
            "=> **Kết luận:** Không phải vi phạm pháp luật.\n\n"
            "**Phần 2: Phân tích Cấu thành (4 mặt)**\n"
            "1. **Mặt khách quan:** Chạy đúng luật tại ngã tư.\n"
            "2. **Mặt chủ quan:** Không có lỗi. *Về Lý trí:* Không thể thấy trước. *Về Ý chí:* Không mong muốn.\n"
            "3. **Chủ thể:** Anh Hòa.\n4. **Khách thể:** Không bị xâm phạm trái pháp luật.\n\n"
            "**Phần 3: Kết luận Loại vi phạm**\n- Không cấu thành VPPL (Điều 20 BLHS 2015)."
        ),
        "rejected": (
            "<think>\nSuy luận sai từ checkpoint C3b cho anh Hòa.\n</think>\n\n"
            "**Phần 1: Xác định VPPL**\n- Anh Hòa có lỗi vô ý gây tai nạn giao thông.\n"
            "=> Kết luận: Cấu thành vi phạm pháp luật hình sự.\n\n"
            "**Phần 2: Cấu thành**\n- Chủ quan: Lỗi vô ý do cẩu thả theo Điều 128 BLHS 2015.\n\n"
            "**Phần 3: Loại vi phạm**\n- Vi phạm hình sự (bỏ sót Điều 20 BLHS 2015)."
        ),
    }
    _write_jsonl(on_policy_path, [on_policy_seed])

    # Exercise synthesize_dpo_from_sft across ALL 10 error categories + full-DOB CRIMINAL_AGE (art_417_applied=False)
    base_seeds = _load_clean_sample_seeds()
    sft_non_abs = [s for s in base_seeds if s.get("seed_type") == "sft" and not s.get("is_abstain")]
    cat_picked_indices = set()
    for cat_idx, cat in enumerate(DPO_ERROR_CATEGORIES):
        for s_idx, s in enumerate(sft_non_abs):
            if s_idx in cat_picked_indices:
                continue
            if cat in ("ANCHOR_DEFIANCE", "INHERIT_ART644_MISAPPLICATION") and s["mode"] != "CIVIL_INHERIT":
                continue
            if cat == "FAULT_SELF_CONTRADICTION" and s["mode"] != "VPPL_ELEMENTS":
                continue
            if cat == "QHPL_STRUCTURE_DEFECT" and s["mode"] != "QHPL_STRUCTURE":
                continue
            if cat == "QPPL_NORM_CONFUSION" and s["mode"] != "QPPL_STRUCTURE":
                continue
            if cat == "ARTIFACT_AND_ENUM_LEAK" and s["mode"] != "CRIMINAL_AGE":
                continue
            s["also_dpo"] = True
            s["error_category"] = cat
            cat_picked_indices.add(s_idx)
            break

    full_dob_seed = {
        "id": "SEED_AGE_FULL_DOB_01",
        "seed_type": "sft",
        "mode": "CRIMINAL_AGE",
        "scenario_family_id": "age_fam_full_dob_binh",
        "question": "Bình sinh ngày 15/03/2010, ngày 20/06/2025 thực hiện hành vi cướp tài sản theo Khoản 2 Điều 168 BLHS 2015 (mức độ rất nghiêm trọng). Hỏi Bình có chịu TNHS không?",
        "offense_date": "2025-06-20",
        "birth_year": 2010,
        "birth_month": 3,
        "birth_day": 15,
        "art_417_applied": False,
        "age_input": {
            "subject_name": "Bình",
            "age_years": 15.26,
            "offense_name": "Tội cướp tài sản",
            "offense_article_blhs": 168,
            "severity": "VERY_SERIOUS",
            "is_intentional": True,
        },
    }
    aug_seeds_path = tmp_path / "aug_seeds.jsonl"
    _write_jsonl(aug_seeds_path, [*base_seeds, full_dob_seed])

    out_dir = tmp_path / "compiled_onpolicy"
    res = compile_seeds_to_v21_datasets(
        seed_files=[aug_seeds_path],
        on_policy_dpo_path=on_policy_path,
        out_dir=out_dir,
        synthesize_dpo_from_sft=True,
        include_samples=True,
        run_audit=True,
        package_zip=False,
    )
    assert res["audit"]["passed"] is True, res["audit"]["error_samples"]
    all_sft = _load_jsonl(out_dir / "train_sft_v2.jsonl") + _load_jsonl(out_dir / "val_sft_v2.jsonl")
    full_dob_row = next(r for r in all_sft if r["id"] == "SEED_AGE_FULL_DOB_01")
    assert "417" not in full_dob_row["messages"][-1]["content"].split("</think>", 1)[-1]

    all_dpo = _load_jsonl(out_dir / "train_dpo_v2.jsonl") + _load_jsonl(out_dir / "val_dpo_v2.jsonl")
    onpol_rows = [r for r in all_dpo if (r.get("metadata") or {}).get("rejected_source") == "on_policy_c3b"]
    dyn_rows = [r for r in all_dpo if (r.get("metadata") or {}).get("rejected_source") == "dynamic_counterfactual"]
    assert len(onpol_rows) >= 1
    assert len(dyn_rows) >= 8
    for r in all_dpo:
        rej = r["rejected"][0]["content"]
        assert "[DPO]" not in rej
        assert "780,000,000" not in rej


def test_split_one_family_per_mode_keeps_non_empty_val_splits(tmp_path: Path) -> None:
    base_seeds = _load_clean_sample_seeds()
    one_per_mode: List[Dict[str, Any]] = []
    seen_modes = set()
    for s in base_seeds:
        if s.get("seed_type") == "sft" and not s.get("is_abstain") and s["mode"] not in seen_modes:
            s_copy = dict(s)
            s_copy["also_dpo"] = True
            seen_modes.add(s["mode"])
            one_per_mode.append(s_copy)
    f_one = tmp_path / "one_per_mode.jsonl"
    _write_jsonl(f_one, one_per_mode)
    res = compile_seeds_to_v21_datasets(
        seed_files=[f_one],
        out_dir=tmp_path / "out_one",
        synthesize_dpo_from_sft=True,
        run_audit=False,
    )
    assert res["manifest"]["sft"]["train_count"] > 0
    assert res["manifest"]["sft"]["val_count"] > 0
    assert res["manifest"]["dpo"]["train_count"] > 0
    assert res["manifest"]["dpo"]["val_count"] > 0


def test_prefix_collision_in_seed_think_and_early_dpo_prefix_rejection(tmp_path: Path) -> None:
    """Regression: Điều 129 / Chương 10 in seed.think must NOT falsely satisfy BLHS2015_D12 / CH01,
    and '[DPO]' in answer/chosen/think must fail early even when run_audit=False.
    """
    # Unit-level check: BLHS2015_D12 / TB_CH01_1.1.1 must not match BLHS2015_D129 / Điều 129 / Chương 10
    t_129 = "Áp dụng BLHS2015_D129 và Điều 129 BLHS 2015."
    assert _doc_id_mentioned_in_text("BLHS2015_D12", normalize_for_search(t_129), t_129.lower(), is_distractor=True) is False
    t_12 = "Loại trừ BLHS2015_D12 (Điều 12)."
    assert _doc_id_mentioned_in_text("BLHS2015_D12", normalize_for_search(t_12), t_12.lower(), is_distractor=True) is True
    t_ch10 = "Loại trừ Giáo trình Chương 10 và Ch.10."
    assert _doc_id_mentioned_in_text("TB_CH01_1.1.1", normalize_for_search(t_ch10), t_ch10.lower(), is_distractor=True) is False
    # Cross-law same article number: Điều 20 BLHS 2015 must NOT satisfy BLDS2015_D20
    t_cross_20 = "Áp dụng Điều 20 BLHS 2015; loại trừ Điều 128 BLHS 2015."
    assert _doc_id_mentioned_in_text("BLDS2015_D20", normalize_for_search(t_cross_20), t_cross_20.lower(), is_distractor=True) is False
    assert _doc_id_mentioned_in_text("BLHS2015_D20", normalize_for_search(t_cross_20), t_cross_20.lower(), is_distractor=False) is True

    base_seeds = _load_clean_sample_seeds()
    # 1) Distractor is BLHS2015_D12 while seed.think mentions Điều 129 + "loại trừ" (must still inject Điều 12 exclusion)
    seed_dist_collision = {
        "id": "SEED_PREFIX_DIST_12",
        "seed_type": "sft",
        "mode": "VPPL_ELEMENTS",
        "scenario_family_id": "prefix_fam_dist_12_vs_129",
        "is_vppl": True,
        "question": "Tại bệnh viện tư nhân, bác sĩ Mạnh (38 tuổi, bình thường) kê sai liều thuốc gây mê khiến bệnh nhân tử vong. Phân tích trách nhiệm pháp lý của bác sĩ Mạnh.",
        "oracle_doc_ids": ["BLHS2015_D129", "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS"],
        "hard_distractor_ids": ["BLHS2015_D12"],
        "think": (
            "Áp dụng Điều 129 BLHS 2015 về tội vô ý làm chết người do vi phạm quy tắc nghề nghiệp; "
            "loại trừ hành vi cố ý vì bác sĩ Mạnh không mong muốn hậu quả xảy ra."
        ),
        "answer": (
            "**Phần 1: Xác định hành vi có phải Vi phạm pháp luật (VPPL) không**\n"
            "- **Hành vi:** Bác sĩ Mạnh thực hiện hành vi **hành động** kê sai liều thuốc gây mê.\n"
            "- **Tính trái pháp luật:** Vi phạm pháp luật **Hình sự**.\n"
            "- **Có lỗi:** Lỗi **vô ý do cẩu thả**.\n"
            "- **Năng lực TNPL:** Đủ 38 tuổi, nhận thức bình thường.\n"
            "=> **Kết luận:** Là **vi phạm pháp luật**.\n\n"
            "**Phần 2: Phân tích Cấu thành (4 mặt)**\n"
            "1. **Mặt khách quan:** Tại bệnh viện tư nhân, kê sai liều thuốc gây mê làm bệnh nhân tử vong.\n"
            "2. **Mặt chủ quan:** Lỗi **vô ý do cẩu thả**. *Về Lý trí:* Không thấy trước hậu quả chết người dù phải thấy trước theo quy tắc nghề y. *Về Ý chí:* Sơ suất chuyên môn.\n"
            "3. **Chủ thể:** Bác sĩ Mạnh (38 tuổi, có năng lực đầy đủ).\n"
            "4. **Khách thể:** Tính mạng của người bệnh.\n\n"
            "**Phần 3: Kết luận Loại vi phạm**\n- Vi phạm pháp luật Hình sự theo Điều 129 Bộ luật Hình sự 2015."
        ),
    }

    # 2) Oracle is BLHS2015_D12 while seed.think only mentions Điều 129 (and excludes Điều 128)
    seed_ora_collision = {
        "id": "SEED_PREFIX_ORA_12",
        "seed_type": "sft",
        "mode": "TRUE_FALSE",
        "scenario_family_id": "prefix_fam_ora_12_vs_129",
        "question": "Xác định tính đúng sai: Công dân đủ 17 tuổi thực hiện hành vi cố ý phá hủy đèn chiếu sáng công cộng thuộc khung ít nghiêm trọng thì được miễn truy cứu theo Khoản 1 Điều 12 BLHS 2015.",
        "oracle_doc_ids": ["BLHS2015_D12"],
        "hard_distractor_ids": ["BLHS2015_D128"],
        "think": (
            "Đối chiếu quy định hình sự hiện hành liên quan Điều 129 BLHS 2015 và loại trừ Điều 128 BLHS 2015 "
            "vì câu hỏi không xét tội vô ý làm chết người."
        ),
        "answer": (
            "**SAI.**\n\n"
            "**Căn cứ pháp lý:** Khoản 1 Điều 12 Bộ luật Hình sự 2015.\n\n"
            "**Giải thích bản chất:** Khoản 1 Điều 12 Bộ luật Hình sự 2015 quy định người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm, trừ những tội phạm mà Bộ luật này có quy định khác.\n\n"
            "**Phản ví dụ cụ thể:** Công dân đủ 17 tuổi đã vượt mốc 16 tuổi nên vẫn phải chịu trách nhiệm hình sự kể cả đối với tội phạm ít nghiêm trọng nếu đủ yếu tố cấu thành."
        ),
    }

    # 3) Chapter distractor TB_CH01_1.1.1 (Ch.1) while seed.think only mentions "Chương 10"
    seed_ch_collision = {
        "id": "SEED_PREFIX_CH01",
        "seed_type": "sft",
        "mode": "GENERAL_THEORY",
        "scenario_family_id": "prefix_fam_ch01_vs_ch10",
        "question": "Giải thích ngắn gọn khái niệm năng lực pháp luật và năng lực hành vi của cá nhân trong quan hệ pháp luật theo Giáo trình Pháp luật Đại cương?",
        "oracle_doc_ids": ["TH_CH04_SEC03_QHPL_ELEMENTS"],
        "hard_distractor_ids": ["TB_CH01_1.1.1"],
        "think": (
            "Chọn Giáo trình Chương 4 về năng lực chủ thể trong quan hệ pháp luật; "
            "loại trừ Chương 10 vì không bàn về chuyên đề phòng chống tham nhũng."
        ),
        "answer": (
            "### Năng lực Chủ thể trong Quan hệ Pháp luật (Giáo trình Chương 4)\n\n"
            "1. **Năng lực pháp luật:** Khả năng của chủ thể được pháp luật quy định có các quyền và nghĩa vụ pháp lý nhất định (phát sinh từ khi cá nhân sinh ra).\n"
            "2. **Năng lực hành vi:** Khả năng bằng hành vi của chính mình xác lập, thực hiện quyền và nghĩa vụ pháp lý, phụ thuộc vào độ tuổi và khả năng nhận thức.\n"
            "3. **Mối liên hệ:** Chỉ khi hội đủ cả hai năng lực thì chủ thể mới có năng lực chủ thể đầy đủ để tự tham gia quan hệ pháp luật."
        ),
    }

    seeds_path = tmp_path / "prefix_collision_seeds.jsonl"
    _write_jsonl(seeds_path, [*base_seeds, seed_dist_collision, seed_ora_collision, seed_ch_collision])
    out_dir = tmp_path / "compiled_prefix"
    res = compile_seeds_to_v21_datasets(
        seed_files=[seeds_path],
        out_dir=out_dir,
        include_samples=True,
        run_audit=True,
        package_zip=False,
    )
    assert res["audit"]["passed"] is True, json.dumps(res["audit"]["error_samples"], ensure_ascii=False, indent=2)
    assert res["audit"]["gates"]["think_raft_errors_count"] == 0

    all_sft = _load_jsonl(out_dir / "train_sft_v2.jsonl") + _load_jsonl(out_dir / "val_sft_v2.jsonl")
    by_id = {r["id"]: r for r in all_sft}

    # Verify each collision seed was enriched with the true Oracle/Distractor citation rather than trusting prefix match
    row_dist = by_id["SEED_PREFIX_DIST_12"]
    assert "BLHS2015_D12" in row_dist["metadata"]["distractor_doc_ids"]
    think_dist = row_dist["messages"][-1]["content"].split("</think>", 1)[0]
    assert re.search(r"\bĐiều\s+12\b", think_dist)

    row_ora = by_id["SEED_PREFIX_ORA_12"]
    assert "BLHS2015_D12" in row_ora["metadata"]["oracle_doc_ids"]
    think_ora = row_ora["messages"][-1]["content"].split("</think>", 1)[0]
    assert re.search(r"\bĐiều\s+12\b", think_ora)

    row_ch = by_id["SEED_PREFIX_CH01"]
    assert "TB_CH01_1.1.1" in row_ch["metadata"]["distractor_doc_ids"]
    think_ch = row_ch["messages"][-1]["content"].split("</think>", 1)[0]
    assert "TB_CH01_1.1.1" in think_ch

    # Negative Gate 4 proof: raw unenriched Điều 129 mention when distractor is BLHS2015_D12 must fail audit_datasets_v21
    ds_mut_prefix = tmp_path / "mut_prefix_gate4"
    _clone_dataset_dir(out_dir, ds_mut_prefix)
    mut_train = _load_jsonl(ds_mut_prefix / "train_sft_v2.jsonl")
    mut_target_hit = False
    for r in mut_train:
        if r["id"] == "SEED_PREFIX_DIST_12":
            vis = r["messages"][-1]["content"].split("</think>", 1)[-1].lstrip()
            r["messages"][-1]["content"] = (
                "<think>\nÁp dụng BLHS2015_D129 (Điều 129 BLHS 2015) và loại trừ Điều 128 BLHS 2015.\n</think>\n\n"
                + vis
            )
            mut_target_hit = True
            break
    if not mut_target_hit:
        mut_val = _load_jsonl(ds_mut_prefix / "val_sft_v2.jsonl")
        for r in mut_val:
            if r["id"] == "SEED_PREFIX_DIST_12":
                vis = r["messages"][-1]["content"].split("</think>", 1)[-1].lstrip()
                r["messages"][-1]["content"] = (
                    "<think>\nÁp dụng BLHS2015_D129 (Điều 129 BLHS 2015) và loại trừ Điều 128 BLHS 2015.\n</think>\n\n"
                    + vis
                )
                mut_target_hit = True
                break
        _write_jsonl(ds_mut_prefix / "val_sft_v2.jsonl", mut_val)
    else:
        _write_jsonl(ds_mut_prefix / "train_sft_v2.jsonl", mut_train)
    assert mut_target_hit
    rep_mut_prefix = _run_v21_audit(ds_mut_prefix)
    assert rep_mut_prefix["passed"] is False
    assert rep_mut_prefix["gates"]["think_raft_errors_count"] > 0

    # Early '[DPO]' rejection in answer / chosen / think even when run_audit=False (--skip-audit)
    for field_name in ("think", "answer", "chosen"):
        bad_seed = dict(seed_ora_collision)
        bad_seed["id"] = f"SEED_BAD_DPO_{field_name.upper()}"
        bad_seed["scenario_family_id"] = f"bad_dpo_fam_{field_name}"
        if field_name == "chosen":
            bad_seed.pop("answer", None)
        bad_seed[field_name] = f"[DPO] Nội dung bẩn trong trường {field_name} cần bị chặn ngay."
        bad_file = tmp_path / f"bad_dpo_{field_name}.jsonl"
        _write_jsonl(bad_file, [bad_seed])
        with pytest.raises(ValueError, match=r"\[DPO\]"):
            compile_seeds_to_v21_datasets(
                seed_files=[bad_file],
                out_dir=tmp_path / f"out_bad_{field_name}",
                run_audit=False,
            )

    # Also verify SFT '[DPO]' leak is caught by audit_datasets_v21 hygiene gate
    ds_sft_dpo = tmp_path / "mut_sft_dpo_prefix"
    _clone_dataset_dir(out_dir, ds_sft_dpo)
    sft_tr = _load_jsonl(ds_sft_dpo / "train_sft_v2.jsonl")
    sft_tr[0]["messages"][-1]["content"] = "[DPO] " + sft_tr[0]["messages"][-1]["content"]
    _write_jsonl(ds_sft_dpo / "train_sft_v2.jsonl", sft_tr)
    rep_sft_dpo = _run_v21_audit(ds_sft_dpo)
    assert rep_sft_dpo["passed"] is False
    assert rep_sft_dpo["gates"]["hygiene_errors_count"] > 0

    # 'nhiều' ('many') must NOT falsely satisfy 'nhiễu' exclusion cue in Gate 4
    ds_nhieu = tmp_path / "mut_nhieu_not_noise"
    _clone_dataset_dir(out_dir, ds_nhieu)
    sft_nhieu = _load_jsonl(ds_nhieu / "train_sft_v2.jsonl")
    mutated_nhieu = False
    for r in sft_nhieu:
        if r["id"] == "SEED_PREFIX_DIST_12":
            vis = r["messages"][-1]["content"].split("</think>", 1)[-1].lstrip()
            r["messages"][-1]["content"] = (
                "<think>\nTrong vụ án có nhiều tình tiết liên quan Điều 129 BLHS 2015 và Điều 12 BLHS 2015.\n</think>\n\n"
                + vis
            )
            mutated_nhieu = True
            break
    if mutated_nhieu:
        _write_jsonl(ds_nhieu / "train_sft_v2.jsonl", sft_nhieu)
        rep_nhieu = _run_v21_audit(ds_nhieu)
        assert rep_nhieu["passed"] is False
        assert rep_nhieu["gates"]["think_raft_errors_count"] > 0

    # Dynamic counterfactual DPO on estates whose naive math hits 300M / 780M static shortcut literals must avoid them
    shortcut_risk_seeds = [
        {
            "id": "SEED_RISK_300M",
            "seed_type": "both",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "risk_fam_300m_anchor",
            "error_category": "ANCHOR_DEFIANCE",
            "question": "Ông Lâm và bà Chi có tài sản chung 800,000,000 đồng, không nợ. Ông Lâm chết không để lại di chúc; người thừa kế gồm bà Chi và hai con là anh Huy và chị Vy. Chia di sản của ông Lâm.",
            "case_state": {
                "deceased_name": "Ông Lâm",
                "spouse_name": "Bà Chi (Vợ)",
                "tai_san_chung_vnd": 800_000_000,
                "tai_san_rieng_vnd": 0,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"id": "sp", "name": "Bà Chi (Vợ)", "relation": "SPOUSE"},
                    {"id": "c1", "name": "Anh Huy", "relation": "CHILD", "age": 27},
                    {"id": "c2", "name": "Chị Vy", "relation": "CHILD", "age": 24},
                ],
            },
        },
        {
            "id": "SEED_RISK_780M",
            "seed_type": "both",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "risk_fam_780m_art644",
            "error_category": "INHERIT_ART644_MISAPPLICATION",
            "question": "Ông Khải (độc thân) có tài sản riêng 1,170,000,000 đồng, không nợ. Ông Khải mất không lập di chúc; hàng thừa kế gồm mẹ đẻ là bà Thúy và con trai là anh Đạt. Hãy chia thừa kế của ông Khải.",
            "case_state": {
                "deceased_name": "Ông Khải",
                "spouse_name": None,
                "tai_san_chung_vnd": 0,
                "tai_san_rieng_vnd": 1_170_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"id": "m", "name": "Bà Thúy (Mẹ)", "relation": "MOTHER"},
                    {"id": "c", "name": "Anh Đạt", "relation": "CHILD", "age": 30},
                ],
            },
        },
    ]
    # Shared long exam stem (>= 60 chars before colon) must still preserve >= 80% unique <think> openings
    shared_stem_seeds = [
        {
            "id": f"SEED_STEM_{i}",
            "seed_type": "sft",
            "mode": "TRUE_FALSE",
            "scenario_family_id": f"stem_fam_{i}",
            "question": f"Nhận định sau đây đúng hay sai theo quy định của pháp luật Việt Nam hiện hành: {prop}",
            "oracle_doc_ids": ora,
            "hard_distractor_ids": dist,
            "answer": ans,
        }
        for i, (prop, ora, dist, ans) in enumerate(
            [
                (
                    "Mọi giao dịch do người 16 tuổi thực hiện đều bị vô hiệu toàn bộ.",
                    ["BLDS2015_D21"],
                    ["BLDS2015_D20"],
                    "**SAI.**\n\n**Căn cứ pháp lý:** Khoản 4 Điều 21 Bộ luật Dân sự 2015.\n\n**Giải thích bản chất:** Người từ đủ 15 đến chưa đủ 18 tuổi được tự mình xác lập giao dịch dân sự thông thường, trừ giao dịch bất động sản hoặc động sản phải đăng ký.",
                ),
                (
                    "Vợ chồng ly thân theo thỏa thuận miệng làm chấm dứt quan hệ hôn nhân.",
                    ["HNGD2014_D51"],
                    ["HNGD2014_D8"],
                    "**SAI.**\n\n**Căn cứ pháp lý:** Khoản 1 Điều 51 và Luật Hôn nhân và Gia đình 2014.\n\n**Giải thích bản chất:** Quan hệ hôn nhân chỉ chấm dứt khi có bản án hoặc quyết định ly hôn đã có hiệu lực pháp luật của Tòa án, không chấm dứt bằng việc ly thân.",
                ),
                (
                    "Người sử dụng lao động có quyền giữ bản chính căn cước của nhân viên khi thử việc.",
                    ["BLLD2019_D17"],
                    ["BLLD2019_D25"],
                    "**SAI.**\n\n**Căn cứ pháp lý:** Khoản 1 Điều 17 Bộ luật Lao động 2019.\n\n**Giải thích bản chất:** Bộ luật Lao động 2019 nghiêm cấm người sử dụng lao động giữ bản chính giấy tờ tùy thân, văn bằng, chứng chỉ của người lao động trong mọi giai đoạn.",
                ),
                (
                    "Tội phạm có khung hình phạt cao nhất 15 năm tù thuộc loại rất nghiêm trọng.",
                    ["BLHS2015_D9"],
                    ["BLHS2015_D12"],
                    "**ĐÚNG.**\n\n**Căn cứ pháp lý:** Điểm c Khoản 1 Điều 9 Bộ luật Hình sự 2015.\n\n**Giải thích bản chất:** Tội phạm rất nghiêm trọng có mức cao nhất của khung hình phạt từ trên 07 năm tù đến 15 năm tù theo phân loại tại Điều 9 BLHS 2015.",
                ),
            ]
        )
    ]
    risk_file = tmp_path / "risk_and_stem_seeds.jsonl"
    _write_jsonl(risk_file, [*base_seeds, *shortcut_risk_seeds, *shared_stem_seeds])
    res_risk = compile_seeds_to_v21_datasets(
        seed_files=[risk_file],
        out_dir=tmp_path / "out_risk",
        include_samples=True,
        run_audit=True,
        package_zip=False,
    )
    assert res_risk["audit"]["passed"] is True, res_risk["audit"]["error_samples"]
    assert res_risk["audit"]["gates"]["dpo_pair_errors_count"] == 0
    assert res_risk["audit"]["gates"]["diversity_errors_count"] == 0


def test_audit_v21_rejects_v20_memorization_datasets(tmp_path: Path) -> None:
    v20_dir = tmp_path / "v20_leakage"
    generate_raft_sft_datasets(
        out_dir=v20_dir,
        db_path=DEFAULT_DB_PATH,
        holdout_path=DEFAULT_HOLDOUT_PATH,
        seed=20260418,
        scale=0.05,
    )
    generate_dpo_datasets(
        out_dir=v20_dir,
        db_path=DEFAULT_DB_PATH,
        holdout_path=DEFAULT_HOLDOUT_PATH,
        seed=20260418,
        scale=0.05,
    )
    rep = _run_v21_audit(v20_dir)
    assert rep["passed"] is False
    gates = rep["gates"]
    assert gates["split_overlaps_count"] > 0
    assert gates["think_raft_errors_count"] > 0
    assert gates["dpo_pair_errors_count"] > 0


# ---------------------------------------------------------------------------
# 8 Explicit Negative Mutation Tests (1 per Anti-Memorization Gate)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def compiled_baseline_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base_dir = tmp_path_factory.mktemp("v21_base")
    clean_seeds = _write_clean_sample_seeds(tmp_path_factory.mktemp("v21_seeds") / "clean_sample_seeds.jsonl")
    res = compile_seeds_to_v21_datasets(
        seed_files=[clean_seeds],
        out_dir=base_dir,
        include_samples=True,
        run_audit=True,
        package_zip=False,
    )
    assert res["audit"]["passed"] is True
    return base_dir


def test_gate1_rejects_scenario_family_overlap_and_high_ngram_jaccard(
    compiled_baseline_dir: Path, tmp_path: Path
) -> None:
    # 1a: Shared scenario_family_id across Train/Val
    ds_fam = tmp_path / "mut_gate1_fam"
    _clone_dataset_dir(compiled_baseline_dir, ds_fam)
    sft_train = _load_jsonl(ds_fam / "train_sft_v2.jsonl")
    sft_val = _load_jsonl(ds_fam / "val_sft_v2.jsonl")
    sft_val[0]["scenario_family_id"] = sft_train[0]["scenario_family_id"]
    _write_jsonl(ds_fam / "val_sft_v2.jsonl", sft_val)
    rep_fam = _run_v21_audit(ds_fam)
    assert rep_fam["passed"] is False
    assert rep_fam["gates"]["split_overlaps_count"] > 0

    # 1b: Distinct scenario_family_id but identical/near-identical question text (5-gram Jaccard >= 0.45)
    ds_jacc = tmp_path / "mut_gate1_jacc"
    _clone_dataset_dir(compiled_baseline_dir, ds_jacc)
    sft_val2 = _load_jsonl(ds_jacc / "val_sft_v2.jsonl")
    sft_val2[0]["scenario_family_id"] = "distinct_val_fam_999"
    sft_val2[0]["messages"][-2]["content"] = sft_train[0]["messages"][-2]["content"]
    _write_jsonl(ds_jacc / "val_sft_v2.jsonl", sft_val2)
    rep_jacc = _run_v21_audit(ds_jacc)
    assert rep_jacc["passed"] is False
    assert rep_jacc["gates"]["split_overlaps_count"] > 0


    # 1c: Empty val split must fail Gate 1
    ds_empty = tmp_path / "mut_gate1_empty"
    _clone_dataset_dir(compiled_baseline_dir, ds_empty)
    _write_jsonl(ds_empty / "val_sft_v2.jsonl", [])
    rep_empty = _run_v21_audit(ds_empty)
    assert rep_empty["passed"] is False
    assert rep_empty["gates"]["split_overlaps_count"] > 0


def test_gate2_rejects_excess_clones_per_family_and_low_opening_diversity(
    compiled_baseline_dir: Path, tmp_path: Path
) -> None:
    # 2a: > 3 samples under same scenario_family_id
    ds_clone = tmp_path / "mut_gate2_clone"
    _clone_dataset_dir(compiled_baseline_dir, ds_clone)
    sft_train = _load_jsonl(ds_clone / "train_sft_v2.jsonl")
    shared_fam = sft_train[0]["scenario_family_id"]
    for i in range(4):
        sft_train[i]["scenario_family_id"] = shared_fam
    _write_jsonl(ds_clone / "train_sft_v2.jsonl", sft_train)
    rep_clone = _run_v21_audit(ds_clone)
    assert rep_clone["passed"] is False
    assert rep_clone["gates"]["diversity_errors_count"] > 0

    # 2b: Low unique <think> opening ratio (< 0.80 across 120-char signature)
    ds_open = tmp_path / "mut_gate2_open"
    _clone_dataset_dir(compiled_baseline_dir, ds_open)
    sft_train2 = _load_jsonl(ds_open / "train_sft_v2.jsonl")
    repeated_head = (
        "Khuôn mẫu phân tích giống hệt nhau hoàn toàn cho mọi bài tập pháp luật đại cương cần tuân thủ đúng cấu trúc và loại trừ nhiễu"
    )
    assert len(repeated_head) >= 120
    changed = 0
    for r in sft_train2:
        if (r.get("metadata") or {}).get("is_abstain"):
            continue
        ans = r["messages"][-1]["content"]
        if "<think>\n" in ans:
            _, rest = ans.split("<think>\n", 1)
            r["messages"][-1]["content"] = f"<think>\n{repeated_head}. " + rest
            changed += 1
        if changed >= 15:
            break
    _write_jsonl(ds_open / "train_sft_v2.jsonl", sft_train2)
    rep_open = _run_v21_audit(ds_open)
    assert rep_open["passed"] is False
    assert rep_open["gates"]["diversity_errors_count"] > 0


def test_gate3_rejects_holdout_leak(compiled_baseline_dir: Path, tmp_path: Path) -> None:
    ds_leak = tmp_path / "mut_gate3_leak"
    _clone_dataset_dir(compiled_baseline_dir, ds_leak)
    holdout_data = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))
    leaked_q = holdout_data["items"][0]["question"]
    sft_train = _load_jsonl(ds_leak / "train_sft_v2.jsonl")
    sft_train[0]["messages"][-2]["content"] = leaked_q
    _write_jsonl(ds_leak / "train_sft_v2.jsonl", sft_train)
    rep = _run_v21_audit(ds_leak)
    assert rep["passed"] is False
    assert rep["gates"]["holdout_leaks_count"] > 0


def test_gate4_rejects_empty_slogan_think_and_missing_distractor_exclusion(
    compiled_baseline_dir: Path, tmp_path: Path
) -> None:
    ds_think = tmp_path / "mut_gate4_think"
    _clone_dataset_dir(compiled_baseline_dir, ds_think)
    sft_train = _load_jsonl(ds_think / "train_sft_v2.jsonl")
    mutated = False
    for r in sft_train:
        if not (r.get("metadata") or {}).get("is_abstain"):
            vis = r["messages"][-1]["content"].split("</think>", 1)[-1].lstrip()
            r["messages"][-1]["content"] = (
                "<think>\nÁp dụng khung chuẩn bài thi để phân tích thật cẩn thận và trình bày đầy đủ các ý.\n</think>\n\n"
                + vis
            )
            mutated = True
            break
    assert mutated
    _write_jsonl(ds_think / "train_sft_v2.jsonl", sft_train)
    rep = _run_v21_audit(ds_think)
    assert rep["passed"] is False
    assert rep["gates"]["think_raft_errors_count"] > 0

    # 4b: Textbook distractor cannot be passed by generic "giao trinh" wildcard alone
    ds_tb_dist = tmp_path / "mut_gate4_tb_dist"
    _clone_dataset_dir(compiled_baseline_dir, ds_tb_dist)
    sft_train_tb = _load_jsonl(ds_tb_dist / "train_sft_v2.jsonl")
    mutated_tb = False
    for r in sft_train_tb:
        if r.get("mode") == "GENERAL_THEORY" and not (r.get("metadata") or {}).get("is_abstain"):
            r["metadata"]["oracle_doc_ids"] = ["TH_CH01_SEC02_STATE_NATURE"]
            r["metadata"]["distractor_doc_ids"] = ["TB_CH08_8.1_8.3"]
            vis = r["messages"][-1]["content"].split("</think>", 1)[-1].lstrip()
            r["messages"][-1]["content"] = (
                "<think>\n- Chọn Oracle Giáo trình Chương 1 về bản chất Nhà nước. Loại trừ tài liệu nhiễu khác.\n</think>\n\n"
                + vis
            )
            mutated_tb = True
            break
    assert mutated_tb
    _write_jsonl(ds_tb_dist / "train_sft_v2.jsonl", sft_train_tb)
    rep_tb = _run_v21_audit(ds_tb_dist)
    assert rep_tb["passed"] is False
    assert rep_tb["gates"]["think_raft_errors_count"] > 0


def test_gate5_rejects_imbalanced_vppl_wrong_art644_and_missing_abstain(
    compiled_baseline_dir: Path, tmp_path: Path
) -> None:
    # 5a: < 25% non-VPPL in VPPL_ELEMENTS
    ds_vppl = tmp_path / "mut_gate5_vppl"
    _clone_dataset_dir(compiled_baseline_dir, ds_vppl)
    sft_train = _load_jsonl(ds_vppl / "train_sft_v2.jsonl")
    sft_val = _load_jsonl(ds_vppl / "val_sft_v2.jsonl")
    for rows in (sft_train, sft_val):
        for r in rows:
            if r.get("mode") == "VPPL_ELEMENTS":
                r.setdefault("metadata", {})["is_vppl"] = True
    _write_jsonl(ds_vppl / "train_sft_v2.jsonl", sft_train)
    _write_jsonl(ds_vppl / "val_sft_v2.jsonl", sft_val)
    rep_vppl = _run_v21_audit(ds_vppl)
    assert rep_vppl["passed"] is False
    assert rep_vppl["gates"]["balance_errors_count"] > 0

    # 5b: Intestate CIVIL_INHERIT citing Điều 644 (accented or unaccented) in visible answer
    ds_644 = tmp_path / "mut_gate5_644"
    _clone_dataset_dir(compiled_baseline_dir, ds_644)
    sft_train2 = _load_jsonl(ds_644 / "train_sft_v2.jsonl")
    for r in sft_train2:
        cs = (r.get("metadata") or {}).get("case_state") or {}
        if r.get("mode") == "CIVIL_INHERIT" and cs.get("has_valid_will") is False:
            r["messages"][-1]["content"] += "\n- Trich them dieu 644 BLDS 2015."
            break
    _write_jsonl(ds_644 / "train_sft_v2.jsonl", sft_train2)
    rep_644 = _run_v21_audit(ds_644)
    assert rep_644["passed"] is False
    assert rep_644["gates"]["inheritance_conservation_errors_count"] > 0
    assert any("644" in msg for msg in rep_644["error_samples"]["conservation_errors"])

    # 5c: Zero honest ABSTAIN samples
    ds_abs = tmp_path / "mut_gate5_abstain"
    _clone_dataset_dir(compiled_baseline_dir, ds_abs)
    sft_train3 = [r for r in _load_jsonl(ds_abs / "train_sft_v2.jsonl") if not (r.get("metadata") or {}).get("is_abstain")]
    sft_val3 = [r for r in _load_jsonl(ds_abs / "val_sft_v2.jsonl") if not (r.get("metadata") or {}).get("is_abstain")]
    _write_jsonl(ds_abs / "train_sft_v2.jsonl", sft_train3)
    _write_jsonl(ds_abs / "val_sft_v2.jsonl", sft_val3)
    rep_abs = _run_v21_audit(ds_abs)
    assert rep_abs["passed"] is False
    assert rep_abs["gates"]["balance_errors_count"] > 0


def test_gate6_rejects_ungrounded_citation_and_inheritance_math_mismatch(
    compiled_baseline_dir: Path, tmp_path: Path
) -> None:
    # 6a: Ungrounded non-corpus citation in non-abstain SFT answer
    ds_cit = tmp_path / "mut_gate6_cit"
    _clone_dataset_dir(compiled_baseline_dir, ds_cit)
    sft_train = _load_jsonl(ds_cit / "train_sft_v2.jsonl")
    for r in sft_train:
        if not (r.get("metadata") or {}).get("is_abstain"):
            r["messages"][-1]["content"] += "\nCăn cứ Điều 999 Bộ luật Hình sự 2015."
            break
    _write_jsonl(ds_cit / "train_sft_v2.jsonl", sft_train)
    rep_cit = _run_v21_audit(ds_cit)
    assert rep_cit["passed"] is False
    assert rep_cit["gates"]["citation_errors_count"] > 0

    # 6b: Corrupted net estate & allocation VND amount breaking symbolic conservation
    ds_math = tmp_path / "mut_gate6_math"
    _clone_dataset_dir(compiled_baseline_dir, ds_math)
    sft_train2 = _load_jsonl(ds_math / "train_sft_v2.jsonl")
    mutated_math = False
    for r in sft_train2:
        if r.get("mode") == "CIVIL_INHERIT":
            txt = r["messages"][-1]["content"]
            replaced, cnt = re.subn(r"\b\d{1,3}(?:,\d{3}){2,}\b", "123,456,789", txt)
            if cnt > 0:
                r["messages"][-1]["content"] = replaced
                mutated_math = True
                break
    assert mutated_math
    _write_jsonl(ds_math / "train_sft_v2.jsonl", sft_train2)
    rep_math = _run_v21_audit(ds_math)
    assert rep_math["passed"] is False
    assert rep_math["gates"]["inheritance_conservation_errors_count"] > 0


    # 6c: CRIMINAL_AGE missing age_input symbolic audit metadata
    ds_age_miss = tmp_path / "mut_gate6_age_miss"
    _clone_dataset_dir(compiled_baseline_dir, ds_age_miss)
    sft_train3 = _load_jsonl(ds_age_miss / "train_sft_v2.jsonl")
    for r in sft_train3:
        if r.get("mode") == "CRIMINAL_AGE":
            r["metadata"].pop("age_input", None)
            break
    _write_jsonl(ds_age_miss / "train_sft_v2.jsonl", sft_train3)
    rep_age = _run_v21_audit(ds_age_miss)
    assert rep_age["passed"] is False
    assert rep_age["gates"]["inheritance_conservation_errors_count"] > 0

    # 6d: Corrupted exact_fraction in CIVIL_INHERIT table is caught by Gate 6
    ds_frac = tmp_path / "mut_gate6_frac"
    _clone_dataset_dir(compiled_baseline_dir, ds_frac)
    sft_train5 = _load_jsonl(ds_frac / "train_sft_v2.jsonl")
    mutated_frac = False
    for r in sft_train5:
        if r.get("mode") == "CIVIL_INHERIT":
            txt = r["messages"][-1]["content"]
            replaced, cnt = re.subn(r"`\d+/\d+`", "`1/99`", txt)
            if cnt > 0:
                r["messages"][-1]["content"] = replaced
                mutated_frac = True
                break
    assert mutated_frac
    _write_jsonl(ds_frac / "train_sft_v2.jsonl", sft_train5)
    rep_frac = _run_v21_audit(ds_frac)
    assert rep_frac["passed"] is False
    assert rep_frac["gates"]["inheritance_conservation_errors_count"] > 0


def test_gate7_rejects_dpo_prefix_and_static_shortcut_rejected(
    compiled_baseline_dir: Path, tmp_path: Path
) -> None:
    # 7a: Dirty "[DPO] " prefix
    ds_pref = tmp_path / "mut_gate7_pref"
    _clone_dataset_dir(compiled_baseline_dir, ds_pref)
    dpo_train = _load_jsonl(ds_pref / "train_dpo_v2.jsonl")
    dpo_train[0]["rejected"][0]["content"] = "[DPO] " + dpo_train[0]["rejected"][0]["content"]
    _write_jsonl(ds_pref / "train_dpo_v2.jsonl", dpo_train)
    rep_pref = _run_v21_audit(ds_pref)
    assert rep_pref["passed"] is False
    assert rep_pref["gates"]["dpo_pair_errors_count"] > 0

    # 7b: Static hardcoded "780,000,000 đồng" shortcut mismatch
    ds_short = tmp_path / "mut_gate7_shortcut"
    _clone_dataset_dir(compiled_baseline_dir, ds_short)
    dpo_train2 = _load_jsonl(ds_short / "train_dpo_v2.jsonl")
    dpo_train2[0]["rejected"][0]["content"] = (
        "<think>\nTính sai ngắn gọn.\n</think>\n\nDi sản ròng còn lại là 780,000,000 đồng chia đều."
    )
    _write_jsonl(ds_short / "train_dpo_v2.jsonl", dpo_train2)
    rep_short = _run_v21_audit(ds_short)
    assert rep_short["passed"] is False
    assert rep_short["gates"]["dpo_pair_errors_count"] > 0

    # 7c: Duplicate boilerplate rejected across two distinct DPO prompts
    ds_dup_rej = tmp_path / "mut_gate7_dup"
    _clone_dataset_dir(compiled_baseline_dir, ds_dup_rej)
    dpo_train3 = _load_jsonl(ds_dup_rej / "train_dpo_v2.jsonl")
    dpo_train3[1]["rejected"][0]["content"] = dpo_train3[0]["rejected"][0]["content"]
    _write_jsonl(ds_dup_rej / "train_dpo_v2.jsonl", dpo_train3)
    rep_dup = _run_v21_audit(ds_dup_rej)
    assert rep_dup["passed"] is False
    assert rep_dup["gates"]["dpo_pair_errors_count"] > 0

    # 7d: Generic ungrounded rejected lacking overlap with user_text entities
    ds_ungr = tmp_path / "mut_gate7_ungrounded"
    _clone_dataset_dir(compiled_baseline_dir, ds_ungr)
    dpo_train4 = _load_jsonl(ds_ungr / "train_dpo_v2.jsonl")
    dpo_train4[0]["rejected"][0]["content"] = "Kết luận tổng quát áp dụng nguyên tắc chung một cách sơ sài."
    _write_jsonl(ds_ungr / "train_dpo_v2.jsonl", dpo_train4)
    rep_ungr = _run_v21_audit(ds_ungr)
    assert rep_ungr["passed"] is False
    assert rep_ungr["gates"]["dpo_pair_errors_count"] > 0


def test_gate8_rejects_token_budget_overflow(compiled_baseline_dir: Path, tmp_path: Path) -> None:
    ds_len = tmp_path / "mut_gate8_len"
    _clone_dataset_dir(compiled_baseline_dir, ds_len)
    sft_train = _load_jsonl(ds_len / "train_sft_v2.jsonl")
    filler = " ".join(["Phân tích bổ sung dài dòng"] * 650)
    for r in sft_train:
        r["messages"][-1]["content"] = r["messages"][-1]["content"] + "\n" + filler
    _write_jsonl(ds_len / "train_sft_v2.jsonl", sft_train)
    rep = _run_v21_audit(ds_len)
    assert rep["passed"] is False
    assert rep["gates"]["length_errors_count"] > 0


# ---------------------------------------------------------------------------
# STEP 3: Trainer Upgrades (train_raft_sft_v2.py & train_dpo_v2.py + Notebooks)
# ---------------------------------------------------------------------------


def test_sft_trainer_v21_config_lora_and_comparison_report(
    compiled_baseline_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lora_kw = train_raft_sft_v2.build_sft_lora_kwargs()
    assert lora_kw["r"] == 8
    assert lora_kw["lora_alpha"] == 16
    assert lora_kw["lora_dropout"] == pytest.approx(0.10)

    ta_kw = train_raft_sft_v2.build_sft_training_kwargs(
        output_dir=tmp_path / "ckpt",
        has_eval_dataset=True,
    )
    assert ta_kw["eval_strategy"] == "steps"
    assert ta_kw["eval_steps"] == 20
    assert ta_kw["save_steps"] == 20
    assert ta_kw["load_best_model_at_end"] is True
    assert ta_kw["metric_for_best_model"] == "eval_loss"
    assert ta_kw["greater_is_better"] is False
    assert ta_kw["learning_rate"] == pytest.approx(5e-5)
    assert ta_kw["num_train_epochs"] == pytest.approx(1.5)

    # Verify TrainingArguments constructs cleanly even when eval_steps != 25 (no save_steps/eval_steps mismatch crash)
    import inspect
    from transformers import TrainingArguments

    real_sig = list(inspect.signature(TrainingArguments.__init__).parameters.keys())
    ta_kw_50 = train_raft_sft_v2.build_sft_training_kwargs(
        output_dir=tmp_path / "ckpt50",
        eval_steps=50,
        has_eval_dataset=True,
        ta_sig=real_sig,
    )
    ta_kw_50["fp16"] = False
    ta_obj = TrainingArguments(**ta_kw_50)
    assert ta_obj.eval_steps == 50
    assert ta_obj.save_steps == 50
    assert ta_obj.load_best_model_at_end is True

    # Real tiny CPU HuggingFace Trainer + LoRA + EarlyStoppingCallback + DataCollatorForSeq2Seq loop
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import DataCollatorForSeq2Seq, EarlyStoppingCallback, Qwen2Config, Qwen2ForCausalLM, Trainer

    tiny_cfg = Qwen2Config(
        vocab_size=256,
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
    )
    tiny_model = Qwen2ForCausalLM(tiny_cfg)
    lora_cfg = LoraConfig(**train_raft_sft_v2.build_sft_lora_kwargs(lora_dropout=0.1))
    tiny_peft = get_peft_model(tiny_model, lora_cfg)
    tok = _DummyTokenCounterTokenizer()
    tok.pad_token_id = 0  # type: ignore[attr-defined]
    tok.padding_side = "right"  # type: ignore[attr-defined]

    class _SeqDataset(torch.utils.data.Dataset):
        def __init__(self, n: int) -> None:
            self.items = [
                {"input_ids": [10, 11, 12, 13, 14, 15], "attention_mask": [1] * 6, "labels": [-100, -100, 12, 13, 14, 15]}
                for _ in range(n)
            ]

        def __len__(self) -> int:
            return len(self.items)

        def __getitem__(self, idx: int) -> Dict[str, List[int]]:
            return self.items[idx]

    tiny_ta_kw = train_raft_sft_v2.build_sft_training_kwargs(
        output_dir=tmp_path / "tiny_run",
        epochs=1.0,
        eval_steps=1,
        has_eval_dataset=True,
        ta_sig=real_sig,
    )
    tiny_ta_kw.update(
        {
            "fp16": False,
            "use_cpu": True,
            "gradient_checkpointing": False,
            "gradient_accumulation_steps": 1,
            "per_device_train_batch_size": 2,
            "per_device_eval_batch_size": 2,
            "optim": "adamw_torch",
            "logging_steps": 1,
            "max_steps": 2,
        }
    )
    tiny_ta_kw.pop("gradient_checkpointing_kwargs", None)

    class _PadTok:
        pad_token_id = 0
        padding_side = "right"

        def save_pretrained(self, save_directory: str | Path) -> None:
            Path(save_directory).mkdir(parents=True, exist_ok=True)

        def pad(self, features, padding=True, max_length=None, pad_to_multiple_of=None, return_tensors="pt"):
            keys = list(features[0].keys())
            max_len = max(len(f[keys[0]]) for f in features)
            if pad_to_multiple_of:
                max_len = ((max_len + pad_to_multiple_of - 1) // pad_to_multiple_of) * pad_to_multiple_of
            batch: Dict[str, List[List[int]]] = {k: [] for k in keys}
            for f in features:
                for k in keys:
                    pad_val = -100 if k == "labels" else 0
                    pad_n = max_len - len(f[k])
                    batch[k].append(list(f[k]) + [pad_val] * pad_n)
            return {k: torch.tensor(v, dtype=torch.long) for k, v in batch.items()}

    tiny_trainer = Trainer(
        model=tiny_peft,
        args=TrainingArguments(**tiny_ta_kw),
        train_dataset=_SeqDataset(4),
        eval_dataset=_SeqDataset(2),
        data_collator=DataCollatorForSeq2Seq(_PadTok(), pad_to_multiple_of=8, return_tensors="pt", label_pad_token_id=-100),
        callbacks=[EarlyStoppingCallback(early_stopping_patience=3)],
    )
    tiny_trainer.train()
    assert tiny_trainer.state.best_model_checkpoint is not None
    assert any("eval_loss" in entry for entry in tiny_trainer.state.log_history)
    tiny_comp = train_raft_sft_v2.generate_sft_comparison_report(
        {
            "train_samples": 4,
            "val_samples": 2,
            "eval_steps": 1,
            "early_stopping_patience": 3,
            "log_history": list(tiny_trainer.state.log_history),
        },
        tmp_path / "tiny_reports",
    )
    assert tiny_comp["best_eval"] is not None

    loss_payload = {
        "train_samples": 1200,
        "val_samples": 150,
        "eval_steps": 25,
        "early_stopping_patience": 3,
        "length_telemetry": {"p50": 1196, "truncated_pct": 1.2},
        "log_history": [
            {"step": 25, "epoch": 0.33, "loss": 0.912, "grad_norm": 0.42, "learning_rate": 9.5e-5},
            {"step": 25, "epoch": 0.33, "eval_loss": 0.885},
            {"step": 50, "epoch": 0.67, "loss": 0.614, "grad_norm": 0.31, "learning_rate": 7.1e-5},
            {"step": 50, "epoch": 0.67, "eval_loss": 0.692},
        ],
    }
    comp = train_raft_sft_v2.generate_sft_comparison_report(loss_payload, tmp_path / "reports")
    md_path = Path(comp["comparison_md"])
    assert md_path.exists()
    md_txt = md_path.read_text(encoding="utf-8")
    assert "0.01386" in md_txt
    assert "0.69200" in md_txt
    assert comp["best_eval"]["step"] == 50
    if comp["comparison_png"]:
        assert Path(comp["comparison_png"]).stat().st_size > 0

    work_dir = tmp_path / "sft_work"
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(work_dir))
    preflight = train_raft_sft_v2.run_preflight_check(
        train_file=str(compiled_baseline_dir / "train_sft_v2.jsonl"),
        val_file=str(compiled_baseline_dir / "val_sft_v2.jsonl"),
    )
    assert preflight["status"] == "READY"
    assert preflight["eval_steps"] == 20
    assert preflight["early_stopping_patience"] == 3


def test_dpo_trainer_v21_prefix_block_middle_trim_and_config(
    compiled_baseline_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dpo_rows = _load_jsonl(compiled_baseline_dir / "train_dpo_v2.jsonl")
    clean_res = train_dpo_v2.validate_dpo_rows_clean(dpo_rows, split_name="train_dpo", enforce_v22=False)
    assert clean_res["checked"] == len(dpo_rows)

    dirty_rows = [json.loads(json.dumps(dpo_rows[0]))]
    dirty_rows[0]["rejected"][0]["content"] = "[DPO] câu trả lời giả tạo"
    with pytest.raises(ValueError, match=r"\[DPO\]"):
        train_dpo_v2.validate_dpo_rows_clean(dirty_rows, split_name="dirty")

    # Middle-trimming: oversized RAG context (using exact prompts.py marker) + multi-turn history
    tok = _DummyTokenCounterTokenizer()
    tail_question = "Hỏi chị Lan và cháu Minh mỗi người được chia chính xác bao nhiêu đồng theo BLDS 2015?"
    anchor_block = '[SYMBOLIC_ANCHOR — BẮT BUỘC TUÂN THỦ 100%]\n{"net_estate_vnd": 900000000}'
    huge_rag = " ".join(f"[DOC_{i:03d}] Nội dung điều luật trích dẫn dài {i}." for i in range(420))
    prompt_msgs = [
        {
            "role": "system",
            "content": (
                "Rubric chuẩn chấm thi Bách Khoa.\n\n"
                f"{anchor_block}\n\n"
                "[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]\n"
                f"{huge_rag}"
            ),
        },
        {"role": "user", "content": "Lượt hỏi cũ thứ nhất không cần giữ lại khi thiếu token."},
        {"role": "assistant", "content": "Trả lời lượt cũ ngắn gọn."},
        {"role": "user", "content": tail_question},
    ]
    trimmed_msgs, was_trimmed = train_dpo_v2.trim_dpo_prompt_messages(
        prompt_msgs, tok, max_prompt_length=180
    )
    assert was_trimmed is True
    assert trimmed_msgs[-1]["role"] == "user"
    assert trimmed_msgs[-1]["content"] == tail_question
    assert "[SYMBOLIC_ANCHOR" in trimmed_msgs[0]["content"]
    # Multi-turn alternation: never leave an orphan assistant message
    assert [m["role"] for m in trimmed_msgs] == ["system", "user"]
    rendered_ids = tok.apply_chat_template(trimmed_msgs, tokenize=True, add_generation_prompt=True)
    assert len(rendered_ids) <= 180

    # If local cached Qwen2.5 tokenizer exists, verify middle-trimming with REAL Qwen2Tokenizer too
    qwen3b_snaps = Path.home() / ".cache/huggingface/hub/models--Qwen--Qwen2.5-3B-Instruct/snapshots"
    if qwen3b_snaps.is_dir() and any(qwen3b_snaps.iterdir()):
        from transformers import AutoTokenizer

        real_tok = AutoTokenizer.from_pretrained(str(next(qwen3b_snaps.iterdir())), local_files_only=True)
        real_trim, real_was = train_dpo_v2.trim_dpo_prompt_messages(prompt_msgs, real_tok, max_prompt_length=300)
        assert real_was is True
        assert real_trim[-1]["content"] == tail_question
        assert "[SYMBOLIC_ANCHOR" in real_trim[0]["content"]
        real_len = len(real_tok.encode(train_dpo_v2._render_dpo_prompt_str(real_trim, real_tok), add_special_tokens=False))
        assert real_len <= 300

    # Compact compiled rows pass preprocess_dpo_rows with max_prompt_length=1280 without losing tail user question
    proc_rows, trim_tel = train_dpo_v2.preprocess_dpo_rows(
        dpo_rows, tok, max_prompt_length=1280, enforce_v22=False
    )
    assert len(proc_rows) == len(dpo_rows)
    for orig, proc in zip(dpo_rows, proc_rows):
        assert proc["prompt"][-1] == orig["prompt"][-1]
    assert trim_tel["total_rows"] == len(dpo_rows)
    assert trim_tel["user_question_preserved_pct"] == 100.0

    # Multi-turn huge prompt passed through preprocess_dpo_rows still keeps 100% of tail user question
    multi_row = {
        "prompt": prompt_msgs,
        "chosen": [{"role": "assistant", "content": "OK"}],
        "rejected": [{"role": "assistant", "content": "Sai"}],
    }
    proc_multi, multi_tel = train_dpo_v2.preprocess_dpo_rows(
        [multi_row], tok, max_prompt_length=180, enforce_v22=False
    )
    assert multi_tel["trimmed_count"] == 1
    assert multi_tel["user_question_preserved_pct"] == 100.0
    assert proc_multi[0]["prompt"][-1]["content"] == tail_question

    dpo_cfg = train_dpo_v2.build_dpo_config_kwargs(
        output_dir=tmp_path / "dpo_ckpt",
        has_eval_dataset=True,
        dual_adapter_mode=True,
    )
    assert dpo_cfg["eval_strategy"] == "steps"
    assert dpo_cfg["eval_steps"] == 10
    assert dpo_cfg["save_steps"] == 10
    assert dpo_cfg["load_best_model_at_end"] is True
    assert dpo_cfg["metric_for_best_model"] == "eval_loss"
    assert dpo_cfg["max_prompt_length"] == 2048
    assert dpo_cfg["max_length"] == 3072
    assert dpo_cfg["rpo_alpha"] == pytest.approx(0.15)
    assert dpo_cfg["model_adapter_name"] == "policy"
    assert dpo_cfg["ref_adapter_name"] == "reference"

    # Real CPU Dual-Adapter PeftModel ('policy' + frozen 'reference') + Trainer + best_checkpoint recovery test
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model
    from safetensors.torch import load_file
    from transformers import Qwen2Config, Qwen2ForCausalLM, Trainer, TrainingArguments

    tiny_cfg = Qwen2Config(
        vocab_size=64,
        hidden_size=16,
        intermediate_size=32,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
    )
    c3b_init = tmp_path / "real_c3b_init"
    init_peft = get_peft_model(
        Qwen2ForCausalLM(tiny_cfg),
        LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj"], task_type="CAUSAL_LM"),
    )
    init_peft.save_pretrained(str(c3b_init))

    dual_base = Qwen2ForCausalLM(tiny_cfg)
    dual_model = PeftModel.from_pretrained(dual_base, str(c3b_init), adapter_name="policy", is_trainable=True)
    dual_model.load_adapter(str(c3b_init), adapter_name="reference", is_trainable=False)
    dual_model.set_adapter("policy")

    tiny_ds = [{"input_ids": torch.tensor([1, 2, 3, 4]), "labels": torch.tensor([1, 2, 3, 4])} for _ in range(4)]
    dual_ckpt_root = tmp_path / "real_dual_ckpt"
    dual_trainer = Trainer(
        model=dual_model,
        args=TrainingArguments(
            output_dir=str(dual_ckpt_root),
            per_device_train_batch_size=2,
            max_steps=2,
            learning_rate=1e-2,
            eval_strategy="steps",
            eval_steps=1,
            save_strategy="steps",
            save_steps=1,
            load_best_model_at_end=True,
            metric_for_best_model="eval_loss",
            greater_is_better=False,
            fp16=False,
            use_cpu=True,
            report_to="none",
        ),
        train_dataset=tiny_ds,
        eval_dataset=tiny_ds,
    )
    dual_trainer.train()
    best_ckpt = dual_trainer.state.best_model_checkpoint
    assert best_ckpt is not None

    exported_c4 = tmp_path / "exported_real_c4"
    train_dpo_v2._save_flat_trained_adapter(
        dual_model,
        exported_c4,
        adapter_name="policy",
        best_checkpoint=best_ckpt,
    )
    assert (exported_c4 / "adapter_config.json").is_file()
    assert (exported_c4 / "adapter_model.safetensors").is_file()
    assert not (exported_c4 / "policy").exists()
    assert not (exported_c4 / "reference").exists()
    best_src_weights = load_file(str(Path(best_ckpt) / "policy" / "adapter_model.safetensors"))
    exported_weights = load_file(str(exported_c4 / "adapter_model.safetensors"))
    assert set(best_src_weights.keys()) == set(exported_weights.keys())
    for k in best_src_weights:
        assert torch.equal(best_src_weights[k], exported_weights[k])

    # Non-zero-delta check: explicitly exporting checkpoint-1 recovers step-1 weights rather than step-2 final weights
    w_step1 = load_file(str(dual_ckpt_root / "checkpoint-1" / "policy" / "adapter_model.safetensors"))
    w_step2 = load_file(str(dual_ckpt_root / "checkpoint-2" / "policy" / "adapter_model.safetensors"))
    assert any(not torch.equal(w_step1[k], w_step2[k]) for k in w_step1)
    exported_step1 = tmp_path / "exported_real_c4_step1"
    train_dpo_v2._save_flat_trained_adapter(
        dual_model,
        exported_step1,
        adapter_name="policy",
        best_checkpoint=str(dual_ckpt_root / "checkpoint-1"),
    )
    w_exp1 = load_file(str(exported_step1 / "adapter_model.safetensors"))
    for k in w_step1:
        assert torch.equal(w_step1[k], w_exp1[k])

    # Verify adapter_name='train' indeed triggers PyTorch ModuleDict KeyError (proving why 'policy' is mandatory)
    with pytest.raises(KeyError, match="train"):
        PeftModel.from_pretrained(Qwen2ForCausalLM(tiny_cfg), str(c3b_init), adapter_name="train", is_trainable=True)

    # Zero-VRAM DPO preflight check with dummy adapter_config.json
    dummy_adapter = tmp_path / "dummy_c3b_adapter"
    dummy_adapter.mkdir(parents=True, exist_ok=True)
    (dummy_adapter / "adapter_config.json").write_text('{"peft_type": "LORA"}\n', encoding="utf-8")
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(tmp_path / "dpo_work"))
    dpo_preflight = train_dpo_v2.run_preflight_check(
        train_file=str(compiled_baseline_dir / "train_dpo_v2.jsonl"),
        val_file=str(compiled_baseline_dir / "val_dpo_v2.jsonl"),
        init_adapter=str(dummy_adapter),
        enforce_v22=False,
    )
    assert dpo_preflight["status"] == "READY"
    assert dpo_preflight["ref_model"] is None
