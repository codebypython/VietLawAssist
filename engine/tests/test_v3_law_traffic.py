from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import which

import pytest

from research.v3.unified import law_special, law_traffic, legal_corpus, legal_final


HOME_VAR = "VLA_V3_DATA_HOME"
ROOT = Path(__file__).resolve().parents[2]
CUTOFF = date(2026, 12, 14)
BASELINE_SHA = "0f395cb7c200b144c40ee7f6f884d17dd56eff49ebe85f8331e7732754765460"
QUERIES = (
    "Tín hiệu đèn màu vàng đang nhấp nháy đi qua ngã tư",
    "Khi đèn chuyển vàng mà xe đã đi qua vạch dừng",
    "Ô tô đang đi trên vạch lúc đèn bật sang vàng",
    "Đèn vàng chớp thì có cần giảm tốc độ nhường người đi bộ",
    "Đèn báo xanh nhưng có người đang sang đường",
    "Có được chạy qua ngã tư khi đèn chuyển màu đỏ",
    "Đèn xanh ở nút giao nhưng cảnh sát giao thông ra hiệu dừng",
    "Tin hieu den giao thong mau vang dung truoc vach dung",
)


@pytest.fixture(scope="module")
def traffic_receipt(tmp_path_factory):
    home = os.environ.get(HOME_VAR)
    if not home or which("pdftotext") is None:
        pytest.skip("Set VLA_V3_DATA_HOME and install Poppler to replay the public Gazette")
    home = Path(home)
    location = home / "unified/legal-special"
    path = tmp_path_factory.mktemp("official-traffic") / "verified-traffic.json"
    path.write_bytes(law_traffic.receipt_bytes(law_traffic.build_receipt(location)))
    return home, path


def test_traffic_receipt_is_pinned_and_versioned(traffic_receipt, tmp_path):
    home, path = traffic_receipt
    assert sha256(path.read_bytes()).hexdigest() == law_traffic.RECEIPT_SHA256
    row, = law_traffic.load_editions(path)[law_traffic.ARTICLE]
    assert row["evidence_journal"] == law_traffic.EVIDENCE_JOURNAL
    assert row["locator"]["signed_or_gazette"]["pdf_pages"] == [10, 12]
    assert row["start"] == "2025-01-01"
    assert law_traffic.ARTICLE not in law_special.load_editions(home / "unified/legal-special/verified-v4.json")
    tampered = tmp_path / "tampered.json"
    tampered.write_bytes(path.read_bytes().replace(b"2025-01-01", b"2025-01-02"))
    with pytest.raises(ValueError, match="receipt digest"):
        law_traffic.load_editions(tampered)


@pytest.fixture(scope="module")
def traffic_builds(traffic_receipt, tmp_path_factory):
    home, traffic = traffic_receipt
    receipts = {
        "law_public": home / "unified/legal-public/verified.json",
        "law_family": home / "unified/legal-family/verified.json",
        "law_procedure": home / "unified/legal-procedure/verified.json",
        "law_special": home / "unified/legal-special/verified-v4.json",
    }
    workspace = Path(os.environ.get("VLA_TRAFFIC_WORKSPACE", ROOT))
    output = tmp_path_factory.mktemp("traffic-builds")
    baseline, candidate = output / "default", output / "opt-in"
    base_result = legal_final.build_candidate(workspace, home, baseline, receipts)
    result = legal_final.build_candidate(workspace, home, candidate, {**receipts, "law_traffic": traffic})
    return baseline, candidate, base_result, result


def test_traffic_opt_in_preserves_prior_catalogue(traffic_builds):
    baseline, candidate, base_result, result = traffic_builds
    assert base_result["sqlite_sha256"] == BASELINE_SHA
    assert result["sqlite_sha256"] != BASELINE_SHA
    audit = json.loads((candidate / legal_corpus.AUDIT_NAME).read_bytes())
    assert (audit["p18_articles"], audit["candidate_articles"], audit["added_articles"]) == (714, 883, 169)
    assert sum(audit["added_by_status"].values()) == 169
    assert audit["official_expansion"]["new_articles"] == 1
    assert audit["input_sha256"]["law_traffic/verified.json"] == law_traffic.RECEIPT_SHA256
    extension = json.loads((candidate / "extension-review.json").read_bytes())
    assert extension["approved_new_articles"] == [law_traffic.MASTER_ID]
    assert result["d80_verified"] == result["d80_required"] == 200
    old = legal_final._indexed_editions(baseline / legal_corpus.PRODUCTION_DB)
    new = legal_final._indexed_editions(candidate / legal_corpus.PRODUCTION_DB)
    assert len(new - old) == 33
    assert {row[1] for row in new - old} == {law_traffic.MASTER_ID}
    assert old <= new


def test_traffic_effective_points_and_general_retrieval(traffic_builds):
    _, candidate, _, result = traffic_builds
    corpus = legal_corpus.LegalCorpus(candidate / legal_corpus.PRODUCTION_DB, expected_sha256=result["sqlite_sha256"])
    master = law_traffic.MASTER_ID
    assert corpus.lookup(master, date(2024, 12, 31)) is None
    assert corpus.lookup(master, date(2025, 1, 1), clause="4", point="b")
    main = corpus.lookup(master, CUTOFF)
    assert main["evidence_ref"] == law_traffic.EVIDENCE_JOURNAL
    snippets = {
        ("2", "a"): ("Hiệu lệnh của người điều khiển giao thông",),
        ("4", "a"): ("màu xanh là được đi", "xe lăn của người khuyết tật", "dừng lại nhường đường"),
        ("4", "b"): ("dừng lại trước vạch", "đang đi trên vạch dừng hoặc đã đi qua vạch dừng",
                     "màu vàng nhấp nháy", "giảm tốc độ hoặc dừng lại nhường đường"),
        ("4", "c"): ("màu đỏ là cấm đi",),
    }
    for (clause, point), phrases in snippets.items():
        unit = corpus.lookup(master, CUTOFF, clause=clause, point=point)
        assert all(phrase in unit["unit_content"] for phrase in phrases)
        assert sha256(unit["unit_content"].encode()).hexdigest() == unit["unit_sha256"]
    for query in QUERIES:
        assert master in {row["master_id"] for row in corpus.search(query, CUTOFF)}
