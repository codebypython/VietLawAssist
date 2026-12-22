"""Replay the existing review fixtures and the disclosed Cloud v4 QPPL_02 answer."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

REVIEW_SHA = "1e261dbcbf192252ddb76ad10caf4e326f74e207775db53190ecd45dec1e77a9"
CORPUS = "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("capture", "review", "v4-replay", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--extra-site", type=Path)
    args = parser.parse_args()
    root = Path.cwd()
    sys.path.insert(0, str(root))
    if args.extra_site:
        sys.path.append(str(args.extra_site))
    from engine.tests.test_cloud_v2_qppl_final_audit import exchange
    from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db

    old = (args.review / "replay.json").read_bytes()
    assert sha(old) == REVIEW_SHA
    review = runpy.run_path(str(args.review / "replay.py"))
    v4 = runpy.run_path(str(args.v4_replay))
    row, = [r for r in v4["capture"](args.capture) if r["id"] == "BLIND_QPPL_02"]
    repaired = (
        "**Giả định:** Người thực hiện hành vi và đủ dấu hiệu, ngưỡng hoặc trường hợp "
        "được mô tả ở khoản đang xét, ngoài trường hợp thuộc Điều 286 hoặc Điều 289. "
        "**Quy định:** Cấm hành vi cản trở hoặc gây rối loạn hoạt động của mạng máy tính, "
        "mạng viễn thông hoặc phương tiện điện tử khi đủ các điều kiện nêu trên. "
        "**Chế tài:** Phạt tiền từ 30.000.000 đồng đến 200.000.000 đồng hoặc "
        "phạt tù từ 06 tháng đến 03 năm. Căn cứ khoản 1 Điều 287 BLHS 2015."
    )
    with tempfile.TemporaryDirectory(prefix="qppl-scope-replay-") as temp:
        work = Path(temp)
        model_free = io.StringIO()
        with redirect_stdout(model_free):
            review["perform"](None, root, work)
        rerun = json.loads(model_free.getvalue())
        posts = {item["fixture"]: item["posts"] for item in rerun}
        assert posts == {
            "plain_control_money": 2, "inline_em_dash": 2, "ordered_penalties": 2,
            "compact_amount_unit": 1, "range_en_dash": 2, "substantive_rule_with_penalty": 1,
            "normative_role_and_same_penalty": 1, "shared_schedule_distinct_extra": 1,
            "sanction_quoted_as_not_applicable": 1, "passive_penalty_phrase": 2,
        }, posts

        corpus = work / "actual-corpus.db"
        assert build_vietlaw_db(corpus)["corpus_sha256"] == CORPUS
        live = []
        for fmt in ("json", "sse"):
            visible, stored, calls = exchange(corpus, work / f"actual-{fmt}.db", query=row["query"],
                                              stream=fmt == "sse", mode="AUTO", replies=(row["answer"], repaired))
            assert visible["answer"] == stored["content"] == repaired and calls == 2
            assert visible["telemetry"]["answer_source"] == "llm_repaired"
            assert visible["provenance"]["mode"] == "QPPL_STRUCTURE"
            assert json.loads(stored["telemetry_json"])["guardrail"] == visible["telemetry"]["guardrail"]
            rejection, = visible["telemetry"]["rejected_draft_audits"]
            assert "Quy định" in rejection["grounding_issue"] and "Chế tài" in rejection["grounding_issue"]
            live.append({"transport": fmt, "posts": calls, "outcome": "llm_repaired", "readback_equal": True,
                         "final_sha256": sha(visible["answer"].encode()), "draft_guard": rejection["status"]})
    report = {
        "method": "CPU ASGI MockTransport, final readback after session reopen",
        "parent_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "rules_sha256": sha((root / "VietLawAssist_Cloud_V2/backend/qppl_rules.py").read_bytes()),
        "old_review_receipt_sha256": REVIEW_SHA, "corpus_sha256": CORPUS, "rerun_fixtures": rerun,
        "captured_case": {"id": row["id"], "draft_sha256": sha(row["answer"].encode()),
                          "questions_sha256": row["input_sha256"], "historical_posts": len(row["prompts"]),
                          "fixture_reply_method": "one prewritten replacement", "replay": live},
    }
    with args.out.open("x", encoding="utf8", newline="\n") as out:
        out.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print("PASS", len(rerun), len(live), sha(args.out.read_bytes()))


if __name__ == "__main__":
    main()
