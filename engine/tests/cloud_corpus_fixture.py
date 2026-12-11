"""Build the corpus used by the current Cloud V2 behavioral regression tests."""
import json
from pathlib import Path

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


def build_pinned_corpus(path: Path) -> Path:
    root = Path(__file__).resolve().parents[2]
    manifest = root / "VietLawAssist_Cloud_V2/data/canonical_2026/seed_manifest.json"
    expected = json.loads(manifest.read_bytes())["corpus_logical_sha256"]
    observed = build_vietlaw_db(path)["corpus_sha256"]
    assert observed == expected, f"Unexpected test corpus digest: {observed} (expected {expected})"
    return path
