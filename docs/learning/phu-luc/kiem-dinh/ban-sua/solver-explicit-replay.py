"""Replay the frozen inheritance slot cases through the production text bridge."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    extract_inheritance_state_from_query,
    resolve_symbolic_reply,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    HeirRelation,
    InheritanceCaseState,
)
from VietLawAssist_Cloud_V2.eval.benchmark_slot_json_mode import _check_inheritance_expected
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance


_RELATION_PREFIXES = {
    HeirRelation.CHILD: r"con(?: trai| gái| đẻ| nuôi)?",
    HeirRelation.MOTHER: r"mẹ(?: đẻ| nuôi)?",
    HeirRelation.FATHER: r"(?:bố|cha)(?: đẻ| nuôi)?",
    HeirRelation.SPOUSE: r"vợ|chồng",
}


def adjudicate_reference_names(reference: InheritanceCaseState) -> dict[str, str]:
    """Remove a leading role only when the structured reference confirms that role."""
    aliases = {}
    for node in reference.heirs:
        prefix = _RELATION_PREFIXES.get(node.relation)
        if prefix:
            name = re.sub(rf"^(?:{prefix})\s+", "", node.name, flags=re.IGNORECASE)
            if name != node.name:
                aliases[node.name] = name
                node.name = name
    return aliases


def main() -> None:
    root = Path("VietLawAssist_Cloud_V2")
    benchmark = root / "eval/slot_json_benchmark_33.json"
    inputs = [
        benchmark, root / "backend/symbolic_bridge.py", root / "symbolic/inheritance_v2.py",
        root / "eval/benchmark_slot_json_mode.py", Path("engine/tests/test_cloud_v2_inheritance_coverage.py"),
    ]
    rows = []
    for case in json.loads(benchmark.read_text(encoding="utf-8"))["cases"]:
        if case["mode"] != "CIVIL_INHERIT":
            continue
        reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, case["query"])
        row = {"case_id": case["id"], "source": reply.source}
        if reply.source == "symbolic":
            reference = InheritanceCaseState.model_validate(case["reference_slots"])
            state = extract_inheritance_state_from_query(case["query"])
            strict_match, raw_reasons, _ = _check_inheritance_expected(
                state, case["expected"], reference_state=reference
            )
            aliases = adjudicate_reference_names(reference)
            correct, reasons, result = _check_inheritance_expected(
                state, case["expected"], reference_state=reference
            )
            row.update(
                correct=correct, reasons=reasons, reference_name_aliases=aliases,
                strict_match=strict_match, strict_reasons=raw_reasons,
                allocations=result["allocations"], citations=result["citations"],
                expected_allocations=[
                    a.model_dump(mode="json") for a in solve_inheritance(reference).allocations
                ],
            )
        else:
            row.update(correct=False, missing_facts=list(reply.missing_fields))
        rows.append(row)
    counts = Counter("correct" if row["correct"] else row["source"] for row in rows)
    report = {
        "scope": (
            "Production text bridge, resolved people, legal relations, exact fractions, rounded "
            "allocation and requested citations. The frozen reference is read-only. This replay does "
            "not call HTTP or assess corpus availability or human legal review."
        ),
        "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "sha256": {p.as_posix(): sha256(p.read_bytes()).hexdigest() for p in inputs},
        "n": len(rows),
        "strict_match": sum(row.get("strict_match", False) for row in rows),
        "correct_after_reference_name_adjudication": counts["correct"],
        "clarification": counts["clarification"],
        "accepted_mismatch_after_adjudication": counts["symbolic"],
        "rows": rows,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
