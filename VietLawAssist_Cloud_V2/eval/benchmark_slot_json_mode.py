"""Task A Structured Slot Extraction (`json_mode`) Benchmark Runner (33 Canonical Cases).

Evaluates `build_slot_extraction_messages` with OpenAI/llama-server `response_format={"type": "json_object"}`
over the 33 canonical Inheritance + Criminal Age natural-language cases, validating:
  1. `json_valid_rate`        (raw response parses cleanly as a JSON object)
  2. `schema_valid_rate`      (validates cleanly against `InheritanceCaseState` / `CriminalAgeInput`)
  3. `solver_exact_match_rate`(passes deterministic `solve_inheritance` / `solve_criminal_age` parity)

Supports `--dry-run` (offline mock using reference slot payloads, explicitly marking `is_mock=True`)
and live `--endpoint` (e.g. local `llama-server.exe` or vLLM OpenAI-compatible server).
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
from fractions import Fraction
import json
import os
from pathlib import Path
import re
from statistics import median
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
from pydantic import ValidationError

from VietLawAssist_Cloud_V2.backend.prompts import build_slot_extraction_messages
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    CriminalAgeInput,
    HeirRelation,
    HeirShareAllocation,
    InheritanceCaseState,
    InheritanceSolverResult,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_nfc
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATASET_PATH = _CLOUD_V2_ROOT / "eval" / "slot_json_benchmark_33.json"
DEFAULT_RUNS_DIR = _CLOUD_V2_ROOT / "eval" / "runs"


class MockSlotJSONClient:
    """Offline mock client returning deterministic reference JSON slots for `--dry-run` unit tests."""

    def __init__(self, reference_map: Dict[str, Dict[str, Any]], model: str = "mock/slot-json") -> None:
        self.base_url = "mock://offline-slot-json"
        self.model = model
        self._reference_map = reference_map

    async def check_ready(self) -> Dict[str, Any]:
        return {
            "ready": False,
            "endpoint": self.base_url,
            "model": self.model,
            "served_models": [],
            "detail": "Offline mock client (--dry-run)",
        }

    async def complete_json(
        self,
        *,
        case_id: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 1400,
    ) -> Dict[str, Any]:
        del messages, temperature, max_tokens
        payload = self._reference_map[case_id]
        return {
            "content": json.dumps(payload, ensure_ascii=False),
            "prompt_tokens": 220,
            "completion_tokens": 90,
            "response_format": {"type": "json_object"},
            "error": None,
        }


class LiveSlotJSONClient:
    """Async OpenAI/llama-server client enforcing `response_format={"type": "json_object"}`."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str = "",
        timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def check_ready(self) -> Dict[str, Any]:
        url = f"{self.base_url}/models"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(url, headers=self._headers())
            if resp.status_code == 200:
                payload = resp.json()
                ids = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict)]
                return {
                    "ready": True,
                    "endpoint": self.base_url,
                    "model": self.model,
                    "served_models": ids,
                    "detail": "Slot JSON inference server online",
                }
            return {
                "ready": False,
                "endpoint": self.base_url,
                "model": self.model,
                "served_models": [],
                "detail": f"HTTP {resp.status_code} from {url}",
            }
        except Exception as exc:
            return {
                "ready": False,
                "endpoint": self.base_url,
                "model": self.model,
                "served_models": [],
                "detail": f"Unreachable: {exc}",
            }

    async def complete_json(
        self,
        *,
        case_id: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 1400,
    ) -> Dict[str, Any]:
        del case_id
        url = f"{self.base_url}/chat/completions"
        req_format = {"type": "json_object"}
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
            "response_format": req_format,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
            if resp.status_code >= 400:
                return {
                    "content": "",
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "response_format": req_format,
                    "error": f"HTTP {resp.status_code}: {resp.text[:300]}",
                }
            data = resp.json()
            choices = data.get("choices") or []
            content = ""
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                content = str(msg.get("content") or "")
            usage = data.get("usage") or {}
            return {
                "content": content,
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
                "response_format": req_format,
                "error": None,
            }
        except Exception as exc:
            return {
                "content": "",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "response_format": req_format,
                "error": str(exc),
            }


def _percentile(values: Sequence[float], q: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if q == 50:
        return round(float(median(ordered)), 2)
    idx = min(len(ordered) - 1, max(0, int(round((q / 100.0) * (len(ordered) - 1)))))
    return round(float(ordered[idx]), 2)


def _check_inheritance_expected(
    state: InheritanceCaseState,
    exp: Dict[str, Any],
    *,
    reference_state: Optional[InheritanceCaseState] = None,
) -> Tuple[bool, List[str], Dict[str, Any]]:
    res = solve_inheritance(state)
    reasons: List[str] = []

    got_amounts = sorted(a.amount_vnd for a in res.allocations)
    got_fracs = sorted((a.exact_fraction for a in res.allocations), key=lambda s: Fraction(s))

    if res.net_estate_vnd != exp["net_estate_vnd"]:
        reasons.append(f"net_estate_vnd={res.net_estate_vnd} != {exp['net_estate_vnd']}")
    if "art_644_applied" in exp and res.art_644_applied != exp["art_644_applied"]:
        reasons.append(f"art_644_applied={res.art_644_applied} != {exp['art_644_applied']}")
    if "intestate_order_used" in exp and res.intestate_order_used != exp["intestate_order_used"]:
        reasons.append(f"intestate_order_used={res.intestate_order_used} != {exp['intestate_order_used']}")
    if "state_escheat_622_vnd" in exp and res.state_escheat_622_vnd != exp["state_escheat_622_vnd"]:
        reasons.append(f"state_escheat_622_vnd={res.state_escheat_622_vnd} != {exp['state_escheat_622_vnd']}")
    if "conservation_verified" in exp and res.conservation_verified != exp["conservation_verified"]:
        reasons.append(f"conservation_verified={res.conservation_verified} != {exp['conservation_verified']}")

    fracs_matched = True
    if "fractions_sorted" in exp:
        exp_fracs = sorted(exp["fractions_sorted"], key=lambda s: Fraction(s))
        if got_fracs != exp_fracs:
            fracs_matched = False
            reasons.append(f"fractions_sorted={got_fracs} != {exp_fracs}")

    if "amounts_sorted" in exp:
        exp_amounts = list(exp["amounts_sorted"])
        if got_amounts != exp_amounts:
            tiebreak_ok = (
                fracs_matched
                and res.conservation_verified
                and len(got_amounts) == len(exp_amounts)
                and sum(got_amounts) == sum(exp_amounts)
                and all(abs(g - e) <= 1 for g, e in zip(got_amounts, exp_amounts))
            )
            if not tiebreak_ok:
                reasons.append(f"amounts_sorted={got_amounts} != {exp_amounts}")

    if "fractions_by_role" in exp:
        state_heirs = {h.id: h for h in state.heirs}
        got_roles: Dict[str, str] = {}
        for alloc in res.allocations:
            h_meta = state_heirs.get(alloc.heir_id)
            if alloc.relation == HeirRelation.CHILD:
                is_minor = bool(h_meta and (h_meta.is_minor or (h_meta.age is not None and h_meta.age < 18)))
                key = "CHILD_MINOR" if is_minor else "CHILD_ADULT"
            else:
                key = alloc.relation.value
            got_roles[key] = alloc.exact_fraction
        if got_roles != exp["fractions_by_role"]:
            reasons.append(f"fractions_by_role={got_roles} != {exp['fractions_by_role']}")

    for req_cit in exp.get("required_citations_any", []):
        if req_cit not in res.citations:
            reasons.append(f"Missing citation '{req_cit}' in {res.citations}")
    for forb_cit in exp.get("forbidden_citations", []):
        if forb_cit in res.citations:
            reasons.append(f"Forbidden citation '{forb_cit}' leaked")

    if reference_state is not None:
        reference = solve_inheritance(reference_state)
        reasons.extend(_compare_named_allocations(res, reference))

    return len(reasons) == 0, reasons, res.model_dump(mode="json")


def _compare_named_allocations(
    result: InheritanceSolverResult, reference: InheritanceSolverResult
) -> List[str]:
    """Compare actual people, ignoring model-selected slot IDs and honorifics."""
    def allocations_by_name(result: InheritanceSolverResult) -> Dict[str, List[HeirShareAllocation]]:
        by_name: Dict[str, List[HeirShareAllocation]] = {}
        for allocation in result.allocations:
            name = " ".join(normalize_nfc(allocation.heir_name).casefold().split())
            name = re.sub(r"^(?:ông|bà|anh|chị|cháu|em|cô|chú)\s+", "", name)
            by_name.setdefault(name, []).append(allocation)
        return by_name

    actual = allocations_by_name(result)
    expected = allocations_by_name(reference)
    reasons = []
    if actual.keys() != expected.keys():
        reasons.append(f"Allocation names missing={sorted(expected.keys() - actual.keys())} "
                       f"unexpected={sorted(actual.keys() - expected.keys())}")
    # Integer amounts may differ by one VND when stable names match but Hamilton
    # resolves equal remainders using model-specific heir IDs.
    allow_rounding_tie = (
        result.conservation_verified
        and reference.conservation_verified
        and result.net_estate_vnd == reference.net_estate_vnd
    )
    for name in sorted(expected.keys() & actual.keys()):
        if len(actual[name]) != 1 or len(expected[name]) != 1:
            reasons.append(f"Ambiguous allocation identity for {name!r}")
            continue
        got = actual[name][0]
        wanted = expected[name][0]
        if got.relation != wanted.relation:
            reasons.append(f"{name}: relation={got.relation.value} != {wanted.relation.value}")
        if Fraction(got.exact_fraction) != Fraction(wanted.exact_fraction):
            reasons.append(f"{name}: allocation={got.exact_fraction} != {wanted.exact_fraction}")
        elif abs(got.amount_vnd - wanted.amount_vnd) > int(allow_rounding_tie):
            reasons.append(f"{name}: amount_vnd={got.amount_vnd} != {wanted.amount_vnd}")
    return reasons


def _check_criminal_age_expected(
    inp: CriminalAgeInput,
    exp: Dict[str, Any],
    *,
    db_path: Path,
) -> Tuple[bool, List[str], Dict[str, Any]]:
    res = solve_criminal_age(inp, db_path=db_path)
    reasons: List[str] = []

    if res.liable_for_criminal_responsibility != exp["liable_for_criminal_responsibility"]:
        reasons.append(
            f"liable={res.liable_for_criminal_responsibility} != {exp['liable_for_criminal_responsibility']}"
        )
    if "art_417_applied" in exp and res.art_417_applied != exp["art_417_applied"]:
        reasons.append(f"art_417_applied={res.art_417_applied} != {exp['art_417_applied']}")
    if (
        "in_art_12_clause_2_catalog" in exp
        and res.in_art_12_clause_2_catalog != exp["in_art_12_clause_2_catalog"]
    ):
        reasons.append(
            f"in_art_12_clause_2_catalog={res.in_art_12_clause_2_catalog} != {exp['in_art_12_clause_2_catalog']}"
        )
    if "matched_article_blhs" in exp and res.matched_article_blhs != exp["matched_article_blhs"]:
        reasons.append(
            f"matched_article_blhs={res.matched_article_blhs} != {exp['matched_article_blhs']}"
        )
    if "severity_resolved" in exp and res.severity_resolved.value != exp["severity_resolved"]:
        reasons.append(
            f"severity_resolved={res.severity_resolved.value} != {exp['severity_resolved']}"
        )
    if "age_min" in exp and res.age_years < float(exp["age_min"]):
        reasons.append(f"age_years={res.age_years} < {exp['age_min']}")
    if "age_max" in exp and res.age_years >= float(exp["age_max"]):
        reasons.append(f"age_years={res.age_years} >= {exp['age_max']}")
    if "art_417_rule_contains" in exp and exp["art_417_rule_contains"] not in (res.art_417_rule or ""):
        reasons.append(f"art_417_rule '{res.art_417_rule}' missing '{exp['art_417_rule_contains']}'")

    return len(reasons) == 0, reasons, res.model_dump(mode="json")


async def run_slot_json_benchmark(
    *,
    config: str = "C2",
    output_dir: Path,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    endpoint: str = "http://127.0.0.1:8088/v1",
    model: str = "qwen2.5-7b-instruct-q4_k_m",
    api_key: str = "",
    dry_run: bool = False,
    max_tokens: int = 1400,
    timeout: float = 120.0,
    llm_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """Run Task A json_mode slot extraction benchmark over 33 canonical cases."""
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases: List[Dict[str, Any]] = list(dataset["cases"])

    if llm_client is not None:
        client = llm_client
    elif dry_run:
        ref_map = {c["id"]: c["reference_slots"] for c in cases}
        client = MockSlotJSONClient(ref_map, model=model)
    else:
        client = LiveSlotJSONClient(endpoint, model, api_key=api_key, timeout=timeout)

    ready_info = await client.check_ready()
    server_online = bool(ready_info.get("ready", False))
    is_mock = isinstance(client, MockSlotJSONClient) or dry_run

    output_dir.mkdir(parents=True, exist_ok=True)
    outputs_path = output_dir / "outputs.jsonl"
    summary_path = output_dir / "summary.json"
    report_path = output_dir / "report.md"

    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows: List[Dict[str, Any]] = []

    with outputs_path.open("x", encoding="utf-8", newline="\n") as fh:
        for case in cases:
            cid = case["id"]
            mode = case["mode"]
            target_schema = case["target_schema"]
            query = case["query"]
            exp = case["expected"]

            messages = build_slot_extraction_messages(query, target_schema)
            t0 = time.perf_counter()
            resp = await client.complete_json(
                case_id=cid,
                messages=messages,
                temperature=0.0,
                max_tokens=max_tokens,
            )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            raw_content = str(resp.get("content") or "")
            call_error = resp.get("error")
            json_valid = False
            schema_valid = False
            solver_ok = False
            exact_match = False
            reasons: List[str] = []
            extracted_slots: Optional[Dict[str, Any]] = None
            solver_result: Optional[Dict[str, Any]] = None

            if call_error:
                reasons.append(f"LLM call error: {call_error}")
            else:
                try:
                    parsed_obj = json.loads(raw_content.strip())
                    if isinstance(parsed_obj, dict):
                        json_valid = True
                        extracted_slots = parsed_obj
                    else:
                        reasons.append(f"JSON root is {type(parsed_obj).__name__}, expected object")
                except json.JSONDecodeError as exc:
                    reasons.append(f"JSONDecodeError: {exc}")

            if json_valid and extracted_slots is not None:
                try:
                    if target_schema == "InheritanceCaseState":
                        model_obj = InheritanceCaseState.model_validate(extracted_slots)
                        schema_valid = True
                        reference = InheritanceCaseState.model_validate(case["reference_slots"])
                        exact_match, match_reasons, solver_result = _check_inheritance_expected(
                            model_obj, exp, reference_state=reference,
                        )
                        solver_ok = True
                        reasons.extend(match_reasons)
                    else:
                        model_obj = CriminalAgeInput.model_validate(extracted_slots)
                        schema_valid = True
                        exact_match, match_reasons, solver_result = _check_criminal_age_expected(
                            model_obj, exp, db_path=db_path
                        )
                        solver_ok = True
                        reasons.extend(match_reasons)
                except ValidationError as exc:
                    reasons.append(f"Schema ValidationError: {exc.errors()[:3]}")
                except Exception as exc:
                    reasons.append(f"Solver Error: {exc}")

            rec = {
                "id": cid,
                "source": case.get("source", ""),
                "mode": mode,
                "target_schema": target_schema,
                "config": config,
                "query": query,
                "response_format": resp.get("response_format"),
                "raw_content": raw_content,
                "json_valid": json_valid,
                "schema_valid": schema_valid,
                "solver_ok": solver_ok,
                "solver_exact_match": exact_match,
                "mismatch_reasons": reasons,
                "extracted_slots": extracted_slots,
                "solver_result": solver_result,
                "latency_ms": latency_ms,
                "prompt_tokens": int(resp.get("prompt_tokens") or 0),
                "completion_tokens": int(resp.get("completion_tokens") or 0),
                "error": call_error,
            }
            rows.append(rec)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()

    finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    n_total = len(rows)
    json_cnt = sum(1 for r in rows if r["json_valid"])
    schema_cnt = sum(1 for r in rows if r["schema_valid"])
    match_cnt = sum(1 for r in rows if r["solver_exact_match"])
    latencies = [float(r["latency_ms"]) for r in rows if r["error"] is None]

    by_mode: Dict[str, Dict[str, Any]] = {}
    for m_name in ("CIVIL_INHERIT", "CRIMINAL_AGE"):
        sub = [r for r in rows if r["mode"] == m_name]
        cnt = len(sub)
        m_json = sum(1 for r in sub if r["json_valid"])
        m_schema = sum(1 for r in sub if r["schema_valid"])
        m_match = sum(1 for r in sub if r["solver_exact_match"])
        by_mode[m_name] = {
            "total": cnt,
            "json_valid_count": m_json,
            "json_valid_rate": round(m_json / max(1, cnt), 4),
            "schema_valid_count": m_schema,
            "schema_valid_rate": round(m_schema / max(1, cnt), 4),
            "solver_exact_match_count": m_match,
            "solver_exact_match_rate": round(m_match / max(1, cnt), 4),
        }

    failures = [
        {
            "id": r["id"],
            "mode": r["mode"],
            "json_valid": r["json_valid"],
            "schema_valid": r["schema_valid"],
            "reasons": r["mismatch_reasons"],
        }
        for r in rows
        if not r["solver_exact_match"]
    ]

    summary = {
        "benchmark_id": dataset.get("benchmark_id", "vietlaw_cloud_v22_slot_json_33"),
        "config": config,
        "model": getattr(client, "model", model),
        "endpoint": getattr(client, "base_url", endpoint),
        "is_mock": is_mock,
        "server_online": server_online,
        "response_format": {"type": "json_object"},
        "inheritance_comparator": "exact-share-by-normalized-name-and-relation-v2",
        "total_cases": n_total,
        "json_valid_count": json_cnt,
        "json_valid_rate": round(json_cnt / max(1, n_total), 4),
        "schema_valid_count": schema_cnt,
        "schema_valid_rate": round(schema_cnt / max(1, n_total), 4),
        "solver_exact_match_count": match_cnt,
        "solver_exact_match_rate": round(match_cnt / max(1, n_total), 4),
        "by_mode": by_mode,
        "latency_p50_ms": _percentile(latencies, 50),
        "latency_p95_ms": _percentile(latencies, 95),
        "failure_count": len(failures),
        "failures": failures,
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
    }
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    md_lines = [
        f"# Task A Structured Slot Extraction Benchmark ({summary['config']})",
        "",
        f"- **Model:** `{summary['model']}`",
        f"- **Endpoint:** `{summary['endpoint']}` (`server_online={summary['server_online']}`, `is_mock={summary['is_mock']}`)",
        f"- **Total Cases:** `{n_total}` (`CIVIL_INHERIT={by_mode['CIVIL_INHERIT']['total']}`, `CRIMINAL_AGE={by_mode['CRIMINAL_AGE']['total']}`)",
        f"- **json_valid_rate:** `{summary['json_valid_rate']:.4f}` (`{json_cnt}/{n_total}`)",
        f"- **schema_valid_rate:** `{summary['schema_valid_rate']:.4f}` (`{schema_cnt}/{n_total}`)",
        f"- **solver_exact_match_rate:** `{summary['solver_exact_match_rate']:.4f}` (`{match_cnt}/{n_total}`)",
        f"- **Latency p50 / p95 (ms):** `{summary['latency_p50_ms']}` / `{summary['latency_p95_ms']}`",
        "",
        "## Per-Mode Breakdown",
        "",
        "| Mode | Cases | json_valid_rate | schema_valid_rate | solver_exact_match_rate |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for m_name, st in by_mode.items():
        md_lines.append(
            f"| `{m_name}` | {st['total']} | {st['json_valid_rate']:.4f} ({st['json_valid_count']}/{st['total']}) | "
            f"{st['schema_valid_rate']:.4f} ({st['schema_valid_count']}/{st['total']}) | "
            f"{st['solver_exact_match_rate']:.4f} ({st['solver_exact_match_count']}/{st['total']}) |"
        )
    if failures:
        md_lines.extend(["", "## Failures", ""])
        for f in failures:
            md_lines.append(f"- `{f['id']}` ({f['mode']}): {'; '.join(f['reasons'])}")
    report_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8", newline="\n")
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark Task A structured JSON-mode slot extraction over 33 canonical cases."
    )
    parser.add_argument("--config", default="C2")
    parser.add_argument("--endpoint", default=os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8088/v1"))
    parser.add_argument("--model", default=os.getenv("VLLM_MODEL", "qwen2.5-7b-instruct-q4_k_m"))
    parser.add_argument("--api-key", default=os.getenv("VLLM_API_KEY", ""))
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--out-dir", "--output-dir", dest="out_dir", type=Path, default=None)
    parser.add_argument("--dry-run", "--mock", dest="dry_run", action="store_true")
    parser.add_argument("--max-tokens", type=int, default=1400)
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)

    run_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    out_dir = args.out_dir or (DEFAULT_RUNS_DIR / f"{args.config}_v22_slot_json33_{run_stamp}")
    summary = asyncio.run(
        run_slot_json_benchmark(
            config=args.config,
            output_dir=out_dir,
            dataset_path=args.dataset,
            db_path=args.db,
            endpoint=args.endpoint,
            model=args.model,
            api_key=args.api_key,
            dry_run=args.dry_run,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
        )
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
