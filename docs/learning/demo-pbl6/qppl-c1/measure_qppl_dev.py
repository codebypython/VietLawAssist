"""Measure the frozen QPPL development set against staged code via ASGI and MockTransport."""
import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

WORKSPACE = Path(__file__).resolve().parents[4]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--code-root", type=Path, default=WORKSPACE)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    sys.path[:0] = [str(args.code_root.resolve()), str(WORKSPACE)]
    import VietLawAssist_Cloud_V2.backend.app as app
    from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from engine.tests.test_cloud_v2_qppl_c1_development import components, load_cases, probe

    assert Path(app.__file__).resolve().is_relative_to(args.code_root.resolve())
    orig = app.audit_citations_against_corpus
    audits = []

    def observe(*args, **kwargs):
        checked = orig(*args, **kwargs)
        if kwargs.get("allow_corpus_expansion"):
            guard = checked["guardrail"]
            audits.append({
                "status": guard["status"], "total": guard["total_citations"],
                "verified": guard["verified_count"],
            })
        return checked

    rows = []
    with TemporaryDirectory(prefix="qppl-metrics-") as scratch, patch.object(app, "audit_citations_against_corpus", observe):
        root = Path(scratch)
        db = root / "corpus.db"
        sha = build_vietlaw_db(db)["corpus_sha256"]
        assert sha == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
        with CorpusStore(db) as store:
            for case in load_cases():
                audits.clear()
                answer, calls = probe(db, root / (case["id"] + ".db"), case)
                text, telemetry = answer["answer"], answer["telemetry"]
                anchored = None
                if case.get("ref"):
                    guard = orig(text, store)["guardrail"]
                    anchored = (
                        bool(guard["total_citations"])
                        and guard["verified_count"] == guard["total_citations"]
                        and case["ref"].casefold() in text.casefold()
                    )
                final_guard = telemetry.get("guardrail") or {}
                rows.append({
                    "final_audit": {
                        key: final_guard.get(key)
                        for key in ("audit_target", "citation_scope", "claim_entailment", "status",
                                    "total_citations", "verified_count", "citations")
                    },
                    "id": case["id"], "fixture_reply": case["reply"],
                    "answer_source": telemetry["answer_source"], "outcome": telemetry["outcome"],
                    "upstream_calls": len(calls), "llm_audits": list(audits),
                    "components": components(text, case), "grounding": anchored,
                    "expected_outcome": case["outcome"],
                    "missing_section_reported": all(s.casefold() in text.casefold()
                                                    for s in case.get("answer_contains", [])),
                })
    evaluable = [r for r in rows if r["components"] is not None]
    has_ref = [r for r in rows if r["grounding"] is not None]
    summary = {
        "cases": len(rows), "components_denominator_each": len(evaluable),
        "assumption_correct": sum(r["components"][0] for r in evaluable),
        "disposition_correct": sum(r["components"][1] for r in evaluable),
        "sanction_correct": sum(r["components"][2] for r in evaluable),
        "grounding_correct": sum(r["grounding"] for r in has_ref), "grounding_denominator": len(has_ref),
        "clarification": sum(r["outcome"] == "clarification" for r in rows),
        "unnecessary_clarification": sum(r["outcome"] == "clarification" and r["expected_outcome"] == "answer" for r in rows),
        "evidence_only": sum(r["answer_source"] == "evidence_only" for r in rows),
        "rule_fallback": sum(r["answer_source"] == "evidence_rule" for r in rows),
    }
    report = {"method": "ASGI with deterministic CPU transport fixture", "corpus_sha256": sha,
              "summary": summary, "rows": rows}
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
