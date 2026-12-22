"""Check the V2-only VPPL families, including their dated evidence."""

from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re
import unicodedata

import pytest

from research.v3.unified.judge_checks import deterministic_check
from research.v3.unified.judge_schema import Case, Citation, Prediction
from research.v3.unified.judge_sources import SourceCatalog
from research.v3.unified.pilot_export import _authored_cases, bind_cases
from research.v3.unified.splits import check_cross_split, family_id
from research.v3.unified.v2_vppl import AS_OF, CASE_ROWS, VIOLATIONS


def _bound():
    return [
        {**row, "family_id": family_id(row["mode"], row["id"])}
        for row in CASE_ROWS
    ]


def test_cases_have_three_parts_and_distinct_reserved_splits():
    assert Counter(row["split"] for row in CASE_ROWS) == {"train": 36, "validation": 4}
    assert len({row["id"] for row in CASE_ROWS}) == len(CASE_ROWS) == 40
    assert all("family_id" not in row and row["id"].startswith("v2-vppl-") for row in CASE_ROWS)
    for row in _bound():
        case = Case.model_validate(row)
        assert case.mode == "VPPL_ELEMENTS"
        assert case.as_of == date.fromisoformat(AS_OF)
        assert case.gold.count(VIOLATIONS) == 1
        assert case.required_sources[0] == VIOLATIONS and len(case.required_sources) >= 2
        assert len(case.rubric) == len(set(case.rubric)) == 6
        assert unicodedata.is_normalized("NFC", case.question)
        assert unicodedata.is_normalized("NFC", case.gold)
        assert re.findall(r"(?m)^[123]\.", case.gold) == ["1.", "2.", "3."]
        assert all(
            name in case.gold
            for name in (
                "Hành vi cụ thể và dạng thức", "Dấu hiệu trái pháp luật", "Dấu hiệu lỗi",
                "Năng lực trách nhiệm pháp lý", "Mặt khách quan", "Mặt chủ quan",
                "Lý trí.", "Ý chí.", "Chủ thể", "Khách thể",
            )
        ), case.id


@pytest.fixture(scope="module")
def release_artifacts():
    home = os.environ.get("VLA_V3_DATA_HOME")
    if home is None:
        pytest.skip("Set VLA_V3_DATA_HOME to the coordinated V3 data workspace.")
    return Path(home) / "unified"


def test_cases_do_not_reuse_d80_or_v1_families(release_artifacts):
    dev = release_artifacts / "dev"
    d80 = [json.loads(line) for line in (dev / "d80.jsonl").read_text(encoding="utf8").splitlines()]
    lock = json.loads((dev / "split.lock.json").read_text(encoding="utf8"))
    v1 = bind_cases(_authored_cases(), lock, require_all=True)
    issues = check_cross_split([*d80, *v1, *_bound()], include_same_split=True)
    assert not [
        issue for issue in issues
        if any(issue[key].startswith("v2-vppl-") for key in ("left", "right"))
    ]


def test_each_answer_passes_authored_checks_with_dated_sources(release_artifacts):
    legal_db = Path(os.environ.get(
        "VLA_VPPL_LEGAL_DB", release_artifacts / "legal-next-2/vietlaw_legal.db"
    ))
    catalog = SourceCatalog.load([legal_db, release_artifacts / "academic/academic.sqlite"])
    failures = []
    for row in _bound():
        case = Case.model_validate(row)
        citations = [Citation(source_id=ref) for ref in case.required_sources]
        prediction = Prediction(id=case.id, answer=case.gold, citations=citations)
        result = deterministic_check(case, prediction, catalog, authored=True)
        if result.failures or result.unresolved or result.recalled != len(citations):
            citations = [(item.source_id, item.status) for item in result.citations]
            failures.append((case.id, result.failures, result.unresolved, citations))
    assert not failures

def test_qwen_budget_and_raft_pairs(release_artifacts):
    from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs
    from research.v3.unified.pilot_export import context_preview
    from research.v3.unified.pilot_export_distractors import candidates
    from research.v3.unified.splits import SEED

    transformers = pytest.importorskip("transformers")
    assets = release_artifacts.parent / "03-knowledge/locks/tokenizer-cpu/assets"
    tok = transformers.AutoTokenizer.from_pretrained(str(assets), local_files_only=True, trust_remote_code=False)
    legal_db = Path(os.environ.get(
        "VLA_VPPL_LEGAL_DB", release_artifacts / "legal-next-2/vietlaw_legal.db"
    ))
    catalog = SourceCatalog.load([legal_db, release_artifacts / "academic/academic.sqlite"])
    rows = [dict(r, source_group=r["family_id"], distractor_sources=candidates(r)) for r in _bound()]
    training, spans, audit = context_preview(rows, catalog)
    assert all(row["preview_ready"] for row in audit)
    lookup = {(span["source_id"], span["span"]): span["text"] for span in spans}
    # The production gate supplies verified labels. This value is confined to
    # the in-memory probe so it can exercise the real training encoder.
    encoded = paired_inputs(
        (dict(row, label_method="auto_verified") for values in training.values() for row in values),
        lookup.__getitem__, tok, seed=SEED,
        system="Bạn là trợ giảng Pháp luật đại cương. Đối chiếu ngày áp dụng và nguồn. Nêu rõ căn cứ, ngoại lệ, giả định và phép tính khi cần.",
    )
    assert not encoded.rejected
    assert Counter(r.split for r in encoded.rows) == {"train": 36, "validation": 4}
    assert any(set(row.c3_selected) != set(row.c4_selected) for row in encoded.rows)
    assert all(row.c3.target_ids == row.c4.target_ids for row in encoded.rows)
    print(
        "C3 max prompt", max(row.c3.prompt_tokens for row in encoded.rows),
        "C4 max prompt", max(row.c4.prompt_tokens for row in encoded.rows),
        "max target", max(row.c4.supervised_tokens for row in encoded.rows),
        "RAFT contrasts", sum(set(row.c3_selected) != set(row.c4_selected) for row in encoded.rows),
    )
