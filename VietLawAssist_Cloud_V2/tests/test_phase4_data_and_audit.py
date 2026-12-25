"""Tests for Phase 4 RAFT SFT + DPO generation and 6-Gate Independent Auditor (with Negative Mutation Tests)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
from typing import Any, Dict
from zipfile import ZipFile

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.eval.freeze_holdout import (
    DEFAULT_DB_PATH,
    DEFAULT_HOLDOUT_PATH,
    DEFAULT_SHA_PATH,
    compute_file_sha256,
)
from VietLawAssist_Cloud_V2.training.audit_training_data import (
    DEFAULT_ARTIFACTS_DIR,
    DEFAULT_KAGGLE_ZIP_NAME,
    audit_datasets,
    is_holdout_leak,
    jaccard_5gram,
)
from VietLawAssist_Cloud_V2.training.generate_dpo_pairs import DPO_ERROR_CATEGORIES, generate_dpo_datasets
from VietLawAssist_Cloud_V2.training.generate_raft_sft import generate_raft_sft_datasets


_PHASE4_ARCHIVE_MEMBERS = {
    "train_sft_v2.jsonl",
    "val_sft_v2.jsonl",
    "train_dpo_v2.jsonl",
    "val_dpo_v2.jsonl",
    "audit_report.json",
    "dataset_manifest.json",
    "train_raft_sft_v2.py",
    "train_dpo_v2.py",
    "export_gguf_awq_v2.py",
}


def _assert_archive_sha(zip_path: Path, sha_path: Path) -> None:
    assert sha_path.is_file(), f"Missing frozen SHA sidecar: {sha_path}"
    record = re.fullmatch(r"([0-9a-f]{64})[ \t]+(\S+)", sha_path.read_text(encoding="utf-8").strip())
    assert record and record[2] == zip_path.name, f"Invalid SHA sidecar for {zip_path.name}"
    assert zip_path.is_file(), (
        f"Missing Phase4 archive fixture {zip_path.name}. "
        "Stage the authorized archive matching the committed SHA for clean-checkout QA."
    )
    actual = compute_file_sha256(zip_path)
    assert actual == record[1], f"Phase4 ZIP SHA-256 mismatch: expected {record[1]}, got {actual}"


def _copy_jsonl_dir(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("train_sft_v2.jsonl", "val_sft_v2.jsonl", "train_dpo_v2.jsonl", "val_dpo_v2.jsonl"):
        shutil.copy2(src / name, dst / name)


def _mutate_first_row(jsonl_path: Path, mutator) -> None:
    lines = jsonl_path.read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[0])
    mutator(row)
    lines[0] = json.dumps(row, ensure_ascii=False)
    jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_real_phase4_artifacts_audit_and_zip_sha() -> None:
    """Verify full-scale 4,200 SFT + 800 DPO artifacts, audit_report.json, and Kaggle zip SHA-256."""
    report_path = DEFAULT_ARTIFACTS_DIR / "audit_report.json"
    manifest_path = DEFAULT_ARTIFACTS_DIR / "dataset_manifest.json"
    zip_path = DEFAULT_ARTIFACTS_DIR / DEFAULT_KAGGLE_ZIP_NAME
    sha_path = DEFAULT_ARTIFACTS_DIR / f"{DEFAULT_KAGGLE_ZIP_NAME}.sha256"

    assert report_path.exists()
    assert manifest_path.exists()
    _assert_archive_sha(zip_path, sha_path)
    with ZipFile(zip_path) as archive:
        names = archive.namelist()
        assert set(names) == _PHASE4_ARCHIVE_MEMBERS and len(names) == len(_PHASE4_ARCHIVE_MEMBERS)
        assert archive.testzip() is None
        assert json.loads(archive.read("dataset_manifest.json")) == json.loads(
            manifest_path.read_text(encoding="utf-8")
        )

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["counts"]["sft_total"] == 4200
    assert report["counts"]["dpo_total"] == 800
    assert report["gates"]["holdout_freeze_matched"] is True
    assert report["gates"]["holdout_leaks_count"] == 0
    assert report["gates"]["split_overlaps_count"] == 0
    assert report["gates"]["citation_errors_count"] == 0
    assert report["gates"]["inheritance_conservation_errors_count"] == 0
    assert report["gates"]["hygiene_errors_count"] == 0
    assert report["gates"]["barem_errors_count"] == 0
    assert report["gates"]["dpo_pair_errors_count"] == 0
    assert report["gates"]["length_errors_count"] == 0
    assert report["counts"]["length_stats"]["sft_prompt_chars"]["max"] <= 5600
    assert report["counts"]["length_stats"]["dpo_prompt_chars"]["max"] <= 5600
    assert set(report["counts"]["sft_modes"].keys()) == {m.value for m in ArchetypeMode if m != ArchetypeMode.AUTO}
    assert set(report["counts"]["dpo_error_categories"].keys()) == set(DPO_ERROR_CATEGORIES)


def test_phase4_archive_guard_rejects_tampered_bytes_even_when_zip_reads(tmp_path: Path) -> None:
    zip_path = tmp_path / DEFAULT_KAGGLE_ZIP_NAME
    sha_path = zip_path.with_suffix(".zip.sha256")
    with ZipFile(zip_path, "w") as archive:
        archive.writestr("fixture.txt", "synthetic test content")
    sha_path.write_text(f"{compute_file_sha256(zip_path)}  {zip_path.name}\n", encoding="utf-8")
    _assert_archive_sha(zip_path, sha_path)

    with zip_path.open("ab") as stream:
        stream.write(b"unexpected trailing bytes")
    with ZipFile(zip_path) as archive:
        assert archive.testzip() is None
    with pytest.raises(AssertionError, match="Phase4 ZIP SHA-256 mismatch"):
        _assert_archive_sha(zip_path, sha_path)


def test_scaled_generation_and_negative_mutation_audit_gates(tmp_path: Path) -> None:
    """Test scaled generation passes all 6 gates, then verify EACH gate catches injected defects."""
    sft_manifest = generate_raft_sft_datasets(out_dir=tmp_path, scale=0.05)
    dpo_manifest = generate_dpo_datasets(out_dir=tmp_path, scale=0.05)
    assert sft_manifest["sft"]["total_count"] > 100
    assert dpo_manifest["dpo"]["total_count"] >= 20

    clean = audit_datasets(
        sft_train_path=tmp_path / "train_sft_v2.jsonl",
        sft_val_path=tmp_path / "val_sft_v2.jsonl",
        dpo_train_path=tmp_path / "train_dpo_v2.jsonl",
        dpo_val_path=tmp_path / "val_dpo_v2.jsonl",
        db_path=DEFAULT_DB_PATH,
        holdout_path=DEFAULT_HOLDOUT_PATH,
        sha_path=DEFAULT_SHA_PATH,
    )
    assert clean["passed"] is True

    holdout_items = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8"))["items"]
    sample_holdout_q = holdout_items[0]["question"]
    assert jaccard_5gram(sample_holdout_q, sample_holdout_q) == 1.0
    assert is_holdout_leak(sample_holdout_q, holdout_items)[0] is True

    # 1. Negative Mutation: Holdout Leakage
    d1 = tmp_path / "mut_leak"
    _copy_jsonl_dir(tmp_path, d1)
    _mutate_first_row(d1 / "train_sft_v2.jsonl", lambda r: r["messages"][1].update({"content": sample_holdout_q}))
    r1 = audit_datasets(
        sft_train_path=d1 / "train_sft_v2.jsonl",
        sft_val_path=d1 / "val_sft_v2.jsonl",
        dpo_train_path=d1 / "train_dpo_v2.jsonl",
        dpo_val_path=d1 / "val_dpo_v2.jsonl",
    )
    assert r1["passed"] is False
    assert r1["gates"]["holdout_leaks_count"] >= 1

    # 2. Negative Mutation: Unverified / Hallucinated Citation (Điều 999 BLDS)
    d2 = tmp_path / "mut_cit"
    _copy_jsonl_dir(tmp_path, d2)
    _mutate_first_row(
        d2 / "train_sft_v2.jsonl",
        lambda r: r["messages"][2].update(
            {"content": r["messages"][2]["content"] + "\n- Theo Điều 999 Bộ luật Dân sự 2015 về trả lương."}
        ),
    )
    r2 = audit_datasets(
        sft_train_path=d2 / "train_sft_v2.jsonl",
        sft_val_path=d2 / "val_sft_v2.jsonl",
        dpo_train_path=d2 / "train_dpo_v2.jsonl",
        dpo_val_path=d2 / "val_dpo_v2.jsonl",
    )
    assert r2["passed"] is False
    assert r2["gates"]["citation_errors_count"] >= 1

    # 3. Negative Mutation: Forbidden Leak Strings (<structured_table> + EXTREMELY_SERIOUS)
    d3 = tmp_path / "mut_hyg"
    _copy_jsonl_dir(tmp_path, d3)
    _mutate_first_row(
        d3 / "train_sft_v2.jsonl",
        lambda r: r["messages"][2].update(
            {"content": r["messages"][2]["content"] + "\n<structured_table>\nEXTREMELY_SERIOUS"}
        ),
    )
    r3 = audit_datasets(
        sft_train_path=d3 / "train_sft_v2.jsonl",
        sft_val_path=d3 / "val_sft_v2.jsonl",
        dpo_train_path=d3 / "train_dpo_v2.jsonl",
        dpo_val_path=d3 / "val_dpo_v2.jsonl",
    )
    assert r3["passed"] is False
    assert r3["gates"]["hygiene_errors_count"] >= 2

    # 4. Negative Mutation: Stub Answer Outside </think>
    d4 = tmp_path / "mut_stub"
    _copy_jsonl_dir(tmp_path, d4)
    _mutate_first_row(
        d4 / "train_sft_v2.jsonl",
        lambda r: r.update(
            {
                "mode": "VPPL_ELEMENTS",
                "metadata": {"is_abstain": False},
                "messages": [
                    r["messages"][0],
                    r["messages"][1],
                    {"role": "assistant", "content": "<think>Phân tích rất dài ở đây.</think>\n\nKết luận ngắn gọn."},
                ],
            }
        ),
    )
    r4 = audit_datasets(
        sft_train_path=d4 / "train_sft_v2.jsonl",
        sft_val_path=d4 / "val_sft_v2.jsonl",
        dpo_train_path=d4 / "train_dpo_v2.jsonl",
        dpo_val_path=d4 / "val_dpo_v2.jsonl",
    )
    assert r4["passed"] is False
    assert r4["gates"]["hygiene_errors_count"] >= 1
    assert r4["gates"]["barem_errors_count"] >= 1

    # 5. Negative Mutation: CIVIL_INHERIT Arithmetic Conservation Violation
    d5 = tmp_path / "mut_inherit"
    _copy_jsonl_dir(tmp_path, d5)
    inherit_lines = (d5 / "train_sft_v2.jsonl").read_text(encoding="utf-8").splitlines()
    for idx, ln in enumerate(inherit_lines):
        obj = json.loads(ln)
        if obj["mode"] == "CIVIL_INHERIT":
            obj["messages"][2]["content"] = obj["messages"][2]["content"].replace("000", "999")
            inherit_lines[idx] = json.dumps(obj, ensure_ascii=False)
            break
    (d5 / "train_sft_v2.jsonl").write_text("\n".join(inherit_lines) + "\n", encoding="utf-8")
    r5 = audit_datasets(
        sft_train_path=d5 / "train_sft_v2.jsonl",
        sft_val_path=d5 / "val_sft_v2.jsonl",
        dpo_train_path=d5 / "train_dpo_v2.jsonl",
        dpo_val_path=d5 / "val_dpo_v2.jsonl",
    )
    assert r5["passed"] is False
    assert r5["gates"]["inheritance_conservation_errors_count"] >= 1

    # 6. Negative Mutation: Swapped QHPL_STRUCTURE order (Khách thể before Nội dung)
    d6 = tmp_path / "mut_qhpl"
    _copy_jsonl_dir(tmp_path, d6)
    _mutate_first_row(
        d6 / "train_sft_v2.jsonl",
        lambda r: r.update(
            {
                "mode": "QHPL_STRUCTURE",
                "metadata": {"is_abstain": False},
                "messages": [
                    r["messages"][0],
                    r["messages"][1],
                    {
                        "role": "assistant",
                        "content": (
                            "<think>\n- Kiểm tra cấu trúc.\n</think>\n\n"
                            "### Cơ cấu Quan hệ pháp luật\n\n"
                            "**1. Chủ thể:** Anh A và chị B có năng lực pháp luật, năng lực hành vi và năng lực chủ thể đầy đủ.\n\n"
                            "**2. Khách thể:** Chiếc xe máy.\n\n"
                            "**3. Nội dung:** Quyền và nghĩa vụ giao xe và trả tiền của các bên theo Điều 385 Bộ luật Dân sự 2015."
                        ),
                    },
                ],
            }
        ),
    )
    r6 = audit_datasets(
        sft_train_path=d6 / "train_sft_v2.jsonl",
        sft_val_path=d6 / "val_sft_v2.jsonl",
        dpo_train_path=d6 / "train_dpo_v2.jsonl",
        dpo_val_path=d6 / "val_dpo_v2.jsonl",
    )
    assert r6["passed"] is False
    assert r6["gates"]["barem_errors_count"] >= 1

    # 7. Negative Mutation: Gate 7 Bloated Prompt Length (> 5600 chars)
    d7 = tmp_path / "mut_len"
    _copy_jsonl_dir(tmp_path, d7)
    _mutate_first_row(
        d7 / "train_sft_v2.jsonl",
        lambda r: r["messages"][0].update({"content": r["messages"][0]["content"] + (" Nội dung dài " * 800)}),
    )
    r7 = audit_datasets(
        sft_train_path=d7 / "train_sft_v2.jsonl",
        sft_val_path=d7 / "val_sft_v2.jsonl",
        dpo_train_path=d7 / "train_dpo_v2.jsonl",
        dpo_val_path=d7 / "val_dpo_v2.jsonl",
    )
    assert r7["passed"] is False
    assert r7["gates"]["length_errors_count"] >= 1

    # 6. Negative Mutation: QHPL_STRUCTURE wrong order (Khách thể before Nội dung)
    d6 = tmp_path / "mut_qhpl"
    _copy_jsonl_dir(tmp_path, d6)
    _mutate_first_row(
        d6 / "train_sft_v2.jsonl",
        lambda r: r.update(
            {
                "mode": "QHPL_STRUCTURE",
                "metadata": {"is_abstain": False},
                "messages": [
                    r["messages"][0],
                    r["messages"][1],
                    {
                        "role": "assistant",
                        "content": (
                            "1. Chủ thể: có năng lực pháp luật và năng lực hành vi nên có năng lực chủ thể đầy đủ.\n"
                            "2. Khách thể: chiếc xe máy.\n"
                            "3. Nội dung: quyền và nghĩa vụ giao xe và trả tiền giữa hai bên theo Điều 385 Bộ luật Dân sự 2015."
                        ),
                    },
                ],
            }
        ),
    )
    r6 = audit_datasets(
        sft_train_path=d6 / "train_sft_v2.jsonl",
        sft_val_path=d6 / "val_sft_v2.jsonl",
        dpo_train_path=d6 / "train_dpo_v2.jsonl",
        dpo_val_path=d6 / "val_dpo_v2.jsonl",
    )
    assert r6["passed"] is False
    assert r6["gates"]["barem_errors_count"] >= 1

    # 7. Negative Mutation: Gate 7 Bloated Prompt Length (> 5600 chars)
    d7 = tmp_path / "mut_len"
    _copy_jsonl_dir(tmp_path, d7)
    _mutate_first_row(
        d7 / "train_sft_v2.jsonl",
        lambda r: r["messages"][0].update({"content": r["messages"][0]["content"] + (" Nội dung dài " * 800)}),
    )
    r7 = audit_datasets(
        sft_train_path=d7 / "train_sft_v2.jsonl",
        sft_val_path=d7 / "val_sft_v2.jsonl",
        dpo_train_path=d7 / "train_dpo_v2.jsonl",
        dpo_val_path=d7 / "val_dpo_v2.jsonl",
    )
    assert r7["passed"] is False
    assert r7["gates"]["length_errors_count"] >= 1
