import json,os
from collections import defaultdict
from pathlib import Path

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import extract_criminal_age_from_query, extract_inheritance_state_from_query
from VietLawAssist_Cloud_V2.contracts.solver_models import CriminalAgeInput, InheritanceCaseState
from VietLawAssist_Cloud_V2.eval.benchmark_slot_json_mode import _check_criminal_age_expected, _check_inheritance_expected

root = Path("VietLawAssist_Cloud_V2")
cases = json.loads((root/"eval/slot_json_benchmark_33.json").read_text(encoding="utf-8"))["cases"]
runs = {row["id"]:row for row in map(json.loads, (root/"eval/runs/C2_v22_slot_json33/outputs.jsonl").read_text(encoding="utf-8").splitlines())}
report = []
summary = defaultdict(lambda: {"total": 0, "reference": 0, "production_bridge": 0, "stored_llm_slots": 0})
for case in cases:
    case_id = case["id"]
    mode = case["mode"]
    inheritance = mode == "CIVIL_INHERIT"
    model = InheritanceCaseState if inheritance else CriminalAgeInput

    def check(state):
        if inheritance:
            return _check_inheritance_expected(state, case["expected"])
        return _check_criminal_age_expected(state, case["expected"], db_path=root/"runtime_data/vietlaw_v2.db")

    def safe_check(get_state):
        try:
            state = get_state()
            match, reasons, result = check(state)
            return {"match": match, "reasons": reasons}
        except (TypeError, ValueError, ArithmeticError, KeyError) as exc:
            return {"match": False, "reasons": [str(exc)]}

    def extract():
        if inheritance:
            return extract_inheritance_state_from_query(case["query"])
        return extract_criminal_age_from_query(case["query"])[0]

    metrics = {
        "reference": safe_check(lambda: model.model_validate(case["reference_slots"])),
        "production_bridge": safe_check(extract),
        "stored_llm_slots": safe_check(lambda: model.model_validate(runs[case_id]["extracted_slots"])),
    }
    report.append({"id":case_id, "mode":mode, **metrics})
    summary[mode]["total"] += 1
    for name, stat in metrics.items():
        summary[mode][name] += stat["match"]
out = Path(os.environ["VIETLAW_AUDIT_DIR"])
(out/"slot-replay-33.json").write_text(json.dumps({"summary":dict(summary), "rows":report},ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
print(json.dumps(summary, indent=2))
