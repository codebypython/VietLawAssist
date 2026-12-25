"""Shared imports for symbolic_bridge package."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import calendar
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.backend.age_penalty_classification import (
    dated_offence_bracket, render_penalty_classification,
    supporting_penalty_sources, verified_penalty_brackets,
)
from VietLawAssist_Cloud_V2.backend.citation_points import cited_instrument_numbers, cited_points
from VietLawAssist_Cloud_V2.backend.inheritance_death_order import (
    DeathOrder,
    DeathOrderUnclear,
    age_at_opening,
    declares_death,
    first_estate_only,
    joint_death_pairs,
    read_death_orders,
)
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.qppl_rules import repeats_penalty_as_qppl_disposition
from VietLawAssist_Cloud_V2.backend.tf_civil_basics import basic_source, indexed_passages_match
from VietLawAssist_Cloud_V2.backend.tf_verifier import (
    civil_test_source_requirements, tf_verdict_issue, verified_civil_test,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    InheritanceSolverResult,
    PatchOperation,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.qhpl_roles import role_conflict, sale_roles
from VietLawAssist_Cloud_V2.rag.administrative import (
    ORDER_LAW, extract_points, order_at_event, point_in_scope, relevant_excerpt,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.legal_topics import injury_articles, is_oral_will_question
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query
from VietLawAssist_Cloud_V2.rag.unified_topics import asks_penalty_classification
from VietLawAssist_Cloud_V2.symbolic.age_tf import Verdict, assess_age_tf
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    StatutoryPenaltyBracket,
    completed_penalty_brackets,
    match_art_12_clause_2,
    resolve_age_art_417_bltths,
    resolve_crime_severity,
    resolve_penalty_from_corpus,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import (
    apply_patches, estate_money_text, settlement_explanation, solve_inheritance,
)

from .types import IncompleteLegalFacts, SymbolicReply, _UnconfirmedWorkAbility
from .preprocess import _expand_legal_text
from .inheritance_parser import _money_vnd, extract_inheritance_state_from_query, run_inheritance_verification
from .criminal_age import run_criminal_age_verification
from .renderers import _attach_inheritance_rendered_5step, _build_inheritance_reply, _render_conditional_work_reply, _render_criminal_age, _render_criminal_norm, _solve_two_scenario_inheritance

def resolve_symbolic_reply(
    mode: ArchetypeMode,
    query: str,
    *,
    db_path: Optional[Path] = None,
    evidence: Sequence[RetrievedDoc] = (),
    as_of: Optional[date] = None,
) -> Optional[SymbolicReply]:
    """Return a deterministic solution or request the missing facts for solver modes."""
    try:
        if mode == ArchetypeMode.CIVIL_INHERIT:
            from VietLawAssist_Cloud_V2.backend.concurrent_estates import concurrent_reply
            from VietLawAssist_Cloud_V2.backend.estate_facts import settlement_reply
            from VietLawAssist_Cloud_V2.backend.estate_in_kind import in_kind_reply
            from VietLawAssist_Cloud_V2.backend.estate_new_heir import new_heir_reply
            from VietLawAssist_Cloud_V2.backend.estate_organization import organization_reply

            expanded = _expand_legal_text(query)
            for handler in (new_heir_reply, concurrent_reply, in_kind_reply, organization_reply, settlement_reply):
                settlement = handler(expanded, _money_vnd, IncompleteLegalFacts)
                if settlement is not None:
                    answer, anchor = settlement
                    return SymbolicReply(source="symbolic", answer=answer, anchor=anchor)
            two_scen = _solve_two_scenario_inheritance(query)
            if two_scen is not None:
                return two_scen
            try:
                state = extract_inheritance_state_from_query(query)
            except _UnconfirmedWorkAbility as issue:
                return _render_conditional_work_reply(issue, query)
            reply = _build_inheritance_reply(run_inheritance_verification(query=query, case_state=state))
            return replace(reply, inheritance_state=state)
        elif mode == ArchetypeMode.CRIMINAL_AGE:
            answer, anchor = _render_criminal_age(
                run_criminal_age_verification(query=query, db_path=db_path, evidence=evidence, as_of=as_of)
            )
        elif mode == ArchetypeMode.QPPL_STRUCTURE:
            return _render_criminal_norm(query, evidence)
        elif mode == ArchetypeMode.TRUE_FALSE:
            result = assess_age_tf(query)
            if result is None:
                parsed = parse_legal_query(query, mode=mode)
                civil = verified_civil_test(parsed, evidence)
                required = civil.required_sources if civil else civil_test_source_requirements(parsed)
                if required and basic_source(*required[0]):
                    consistent = False
                    before_effective = (
                        (125, 2) in required and as_of is not None and as_of < date(2017, 1, 1)
                    )
                    if civil and db_path is not None and not before_effective:
                        with CorpusStore(db_path) as store:
                            consistent = indexed_passages_match(store, civil)
                    if not consistent:
                        articles = " và ".join(dict.fromkeys(f"Điều {n}" for n, _ in required))
                        return SymbolicReply(
                            source="clarification",
                            answer=(
                                f"CHƯA ĐỦ CĂN CỨ. Chưa đối chiếu đủ các trích dẫn với toàn văn "
                                f"{articles} BLDS 2015 để kết luận. Hãy kiểm tra văn bản chính thức."
                            ),
                        )
                if civil is None:
                    return None
                return SymbolicReply(
                    source="symbolic",
                    answer=civil.render(counterexample=basic_source(civil.article, civil.clause)),
                    anchor={
                        "mode": mode.value,
                        "status": "VERIFIED",
                        "verdict": "ĐÚNG" if civil.conclusion else "SAI",
                        "citations": list(civil.citations),
                        "source_ids": list(dict.fromkeys(f"BLDS2015_D{n}" for n, _ in civil.required_sources)),
                    },
                )
            if not result.cite_penal_code:
                return SymbolicReply(source="clarification",
                    answer=result.verdict.value + ". " + result.explanation)
            verified = False
            if db_path is not None:
                with CorpusStore(db_path) as store:
                    docs = store.exact_article_lookup("BLHS2015", 12)
                    verified = bool(docs and docs[0].verification_status == "verified_official")
            if not verified:
                return SymbolicReply(source="clarification",
                    answer="CHƯA ĐỦ CĂN CỨ. Cần xác minh văn bản Điều 12 BLHS trong corpus trước khi kết luận.")
            citations = ["Điều 12 Bộ luật Hình sự 2015", "Điều 9 Bộ luật Hình sự 2015"]
            anchor = {"mode": mode.value, "status": "VERIFIED" if result.verdict != Verdict.UNKNOWN else "PARTIAL_EXTRACTION",
                      "verdict": result.verdict.value, "citations": citations,
                      "condition_sources": {"age": "Điều 12 khoản 1–2 BLHS",
                                            "severity": "Điều 9 BLHS",
                                            "catalog": "Điều 12 khoản 2 BLHS",
                                            "exception": "Điều 12 khoản 1 BLHS"}}
            answer = result.verdict.value + ". " + result.explanation
            if result.verdict == Verdict.UNKNOWN:
                return SymbolicReply(source="clarification", answer=answer, anchor=anchor)

        else:
            return None
        return SymbolicReply(source="symbolic", answer=answer, anchor=anchor)
    except IncompleteLegalFacts as exc:
        return SymbolicReply(source="clarification", answer=str(exc), missing_fields=exc.fields)
    except ValueError:
        missing = IncompleteLegalFacts("dữ kiện về người, thời điểm và căn cứ trong biểu mẫu kiểm chứng")
        return SymbolicReply(source="clarification", answer=str(missing), missing_fields=missing.fields)


def build_symbolic_anchor(
    mode: ArchetypeMode,
    query: str,
    *,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Return a verified arithmetic anchor for callers that only need the prompt payload."""
    reply = resolve_symbolic_reply(mode, query, db_path=db_path)
    return reply.anchor if reply else None


def run_hybrid_symbolic_analysis(
    mode: ArchetypeMode,
    query: str,
    *,
    db_path: Path,
    llm_client: Any = None,
    allow_llm_extractor: bool = True,
) -> Dict[str, Any]:
    """Hybrid Layer A: Regex solver -> LLM JSON extractor fallback -> ConditionalGuidance."""
    from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import (
        build_conditional_guidance,
        extract_criminal_age_slots_via_llm,
        extract_inheritance_slots_via_llm,
    )

    if mode == ArchetypeMode.CIVIL_INHERIT:
        missing: List[str] = []
        try:
            res = run_inheritance_verification(query=query)
            v2 = res.get("v2_result") or {}
            if v2.get("conservation_verified"):
                v2 = _attach_inheritance_rendered_5step(v2, query=query)
                return {"status": "VERIFIED", "v2_result": v2, "missing_fields": [], "conditional_guidance": None}
        except IncompleteLegalFacts as exc:
            missing = list(exc.fields)
        except Exception:
            missing = []

        if allow_llm_extractor and llm_client is not None:
            extracted = extract_inheritance_slots_via_llm(query, llm_client)
            if extracted and extracted.get("state") is not None:
                try:
                    solved = solve_inheritance(extracted["state"])
                    v2_dict = solved.model_dump(mode="json")
                    v2_dict["status"] = "VERIFIED"
                    v2_dict["case_state"] = extracted["state"].model_dump(mode="json")
                    v2_dict["structured_table"] = v2_dict.get("allocations", [])
                    alloc_lines = "; ".join(
                        f"{a.heir_name}: {a.amount_vnd:,} đồng ({a.exact_fraction})".replace(",", ".")
                        for a in solved.allocations
                    )
                    v2_dict["verdict"] = (
                        f"Di sản ròng: {solved.net_estate_vnd:,} đồng. Phân chia: {alloc_lines}".replace(",", ".")
                        if alloc_lines
                        else f"Di sản ròng: {solved.net_estate_vnd:,} đồng.".replace(",", ".")
                    )
                    v2_dict = _attach_inheritance_rendered_5step(
                        v2_dict,
                        query=query,
                        has_unborn_child=bool(extracted.get("has_unborn_child")),
                    )
                    return {"status": "VERIFIED", "v2_result": v2_dict, "missing_fields": [], "conditional_guidance": None}
                except Exception:
                    pass
            elif extracted and extracted.get("missing_facts"):
                missing = list(extracted["missing_facts"])

        guidance = build_conditional_guidance("CIVIL_INHERIT", query, missing_fields=missing)
        return {
            "status": "CONDITIONAL",
            "v2_result": None,
            "missing_fields": guidance["missing_fields"],
            "conditional_guidance": guidance,
        }

    if mode == ArchetypeMode.CRIMINAL_AGE:
        missing: List[str] = []
        try:
            res = run_criminal_age_verification(query=query, db_path=db_path)
            v2 = res.get("v2_result") or {}
            if v2.get("liable_for_criminal_responsibility") is not None:
                if not v2.get("verdict"):
                    subj = v2.get("subject_name") or "Chủ thể"
                    verdict_str = "PHẢI chịu trách nhiệm hình sự" if v2.get("liable_for_criminal_responsibility") else "KHÔNG phải chịu trách nhiệm hình sự"
                    v2["verdict"] = f"{subj} {verdict_str}."
                return {"status": "VERIFIED", "v2_result": v2, "missing_fields": [], "conditional_guidance": None}
        except IncompleteLegalFacts as exc:
            missing = list(exc.fields)
        except Exception:
            missing = []

        if allow_llm_extractor and llm_client is not None:
            extracted = extract_criminal_age_slots_via_llm(query, llm_client)
            if extracted and extracted.get("input") is not None:
                try:
                    solved = solve_criminal_age(extracted["input"], db_path=db_path)
                    v2_dict = solved.model_dump(mode="json")
                    v2_dict["status"] = "VERIFIED"
                    if not v2_dict.get("verdict"):
                        subj = extracted["input"].subject_name
                        verdict_str = "PHẢI chịu trách nhiệm hình sự" if v2_dict.get("liable_for_criminal_responsibility") else "KHÔNG phải chịu trách nhiệm hình sự"
                        v2_dict["verdict"] = f"{subj} {verdict_str}."
                    return {"status": "VERIFIED", "v2_result": v2_dict, "missing_fields": [], "conditional_guidance": None}
                except Exception:
                    pass
            elif extracted and extracted.get("missing_facts"):
                missing = list(extracted["missing_facts"])

        guidance = build_conditional_guidance("CRIMINAL_AGE", query, missing_fields=missing)
        return {
            "status": "CONDITIONAL",
            "v2_result": None,
            "missing_fields": guidance["missing_fields"],
            "conditional_guidance": guidance,
        }

    return {"status": "NOT_APPLICABLE", "v2_result": None, "missing_fields": [], "conditional_guidance": None}
