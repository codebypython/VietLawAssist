"""Human & External-LLM Seed Compiler -> RAFT SFT & Contrastive DPO v2.2 (with v2.1 legacy support).

Compiles `raw_seeds/*.jsonl` (+ optional On-Policy C3b error logs) into:
- `train_sft_v2.jsonl`, `val_sft_v2.jsonl`
- `train_dpo_v2.jsonl`, `val_dpo_v2.jsonl`
- `dpo_prompts_v22.jsonl` (v2.2 unique DPO prompts + reference chosen for `harvest_on_policy_c3b.py`)
- `dataset_manifest.json`, `audit_report.json`

Key v2.2 Multi-Task Post-Training Guarantees:
1. Two-Task Curriculum: Task A (`SLOT_EXTRACT` `json_mode` for `InheritanceCaseState` & `CriminalAgeInput`)
   and Task B (`LEGAL_SYNTHESIS` across 8 DUT modes with natural human/LLM prose preserved verbatim).
2. Clause-Level Full-Oracle RAFT (`max_seq_len=3072`): verbatim `article_clauses` grouped cleanly under
   parent article headers + full articles/textbooks + 1-2 intact hard distractors (0% `_compact_text`).
3. Deterministic Rejection Sampling (`--reject-invalid` to log & skip, else fail clearly): verifies
   symbolic math/verdicts, active citations in DB & RAG context, Barem headers, natural RAFT `<think>`
   (0 slogans, 0 v2.1 3-bullet wrappers), and zero holdout leakage.
4. Adversarial `SYMBOLIC_ANCHOR` Perturbations (`15-25%` `PARTIAL_EXTRACTION` / `MISSING_HEIR` /
   `OMITTED_ART417`, zero `reasoning_summary`) verifying `<think>` catches & recovers gold answers.
5. Strict SFT vs DPO Isolation (`$F_{SFT} \cap F_{DPO} = \emptyset$`), separate Train/Val splits,
   symmetric `<think>` on DPO pairs, and honest `rejected_source` provenance.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import json
import logging
import math
from pathlib import Path
import random
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator

from VietLawAssist_Cloud_V2.backend.prompts import build_messages, build_slot_extraction_messages
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirRelation,
    InheritanceCaseState,
)
from VietLawAssist_Cloud_V2.data.text_norm import (
    extract_word_tokens,
    normalize_for_search,
    normalize_nfc,
    strip_vietnamese_diacritics,
)
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH, DEFAULT_SHA_PATH
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import ArticleClause, CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import CitationRef, parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    resolve_age_art_417_bltths,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance
from VietLawAssist_Cloud_V2.training.audit_training_data import (
    DEFAULT_ARTIFACTS_V21_DIR,
    DEFAULT_ARTIFACTS_V22_DIR,
    DEFAULT_KAGGLE_V21_ZIP_NAME,
    DEFAULT_KAGGLE_V22_ZIP_NAME,
    _DPO_PREFIX_RE,
    _EMOJI_RE,
    _SLOGAN_THINK_PATTERNS,
    _STATIC_DPO_SHORTCUT_AMOUNTS,
    _check_mode_barem_structure,
    _check_output_hygiene,
    _doc_id_mentioned_in_text,
    _get_cached_qwen_tokenizer,
    _has_exclusion_cue,
    _is_non_vppl_case,
    _parse_legal_citations_v22,
    audit_datasets_v21,
    audit_datasets_v22,
    estimate_chatml_token_count,
    is_holdout_leak,
    package_kaggle_dataset,
    split_think_and_visible,
)

_LOGGER = logging.getLogger(__name__)
_TRAINING_DIR = Path(__file__).resolve().parent
DEFAULT_RAW_SEEDS_DIR = _TRAINING_DIR / "raw_seeds"

VALID_TASK_TYPES = frozenset({"SLOT_EXTRACT", "LEGAL_SYNTHESIS"})
VALID_TARGET_SCHEMAS = frozenset({"InheritanceCaseState", "CriminalAgeInput"})
VALID_WRITING_STYLES = frozenset(
    {
        "ACADEMIC_DEDUCTIVE",
        "LITIGATIVE_INDUCTIVE",
        "CONCISE_BULLET",
        "HYPOTHESIS_PROOF",
    }
)
VALID_ANCHOR_PERTURBATIONS = frozenset(
    {
        "PARTIAL_EXTRACTION",
        "MISSING_HEIR",
        "OMITTED_ART417",
    }
)

_SEVERITY_VI: Dict[CrimeSeverity, str] = {
    CrimeSeverity.LESS_SERIOUS: "tội phạm ít nghiêm trọng (khung hình phạt cao nhất đến 03 năm tù)",
    CrimeSeverity.SERIOUS: "tội phạm nghiêm trọng (khung hình phạt cao nhất từ trên 03 năm đến 07 năm tù)",
    CrimeSeverity.VERY_SERIOUS: "tội phạm rất nghiêm trọng (khung hình phạt cao nhất từ trên 07 năm đến 15 năm tù)",
    CrimeSeverity.EXTREMELY_SERIOUS: "tội phạm đặc biệt nghiêm trọng (khung hình phạt cao nhất từ trên 15 năm đến 20 năm tù, tù chung thân hoặc tử hình)",
}

_RELATION_VI: Dict[HeirRelation, str] = {
    HeirRelation.SPOUSE: "Vợ/Chồng",
    HeirRelation.CHILD: "Con",
    HeirRelation.FATHER: "Cha đẻ",
    HeirRelation.MOTHER: "Mẹ đẻ",
    HeirRelation.GRANDCHILD_REPRESENTATION: "Cháu thế vị (Điều 652)",
    HeirRelation.OTHER_WILL_BENEFICIARY: "Người hưởng theo di chúc",
}

_MODE_DEFAULT_DISTRACTORS: Dict[str, Tuple[str, ...]] = {
    "CIVIL_INHERIT": ("BLDS2015_D644", "BLDS2015_D652", "BLDS2015_D620", "BLDS2015_D621"),
    "VPPL_ELEMENTS": ("BLHS2015_D128", "BLHS2015_D129", "BLHS2015_D134", "BLHS2015_D22", "BLDS2015_D584"),
    "QHPL_STRUCTURE": ("BLDS2015_D19", "BLDS2015_D21", "BLDS2015_D463", "HNGD2014_D59"),
    "CRIMINAL_AGE": ("BLTTHS2015_D417", "BLHS2015_D14", "BLHS2015_D15", "BLHS2015_D21"),
    "TRUE_FALSE": ("BLDS2015_D19", "HP2013_D2", "BLDS2015_D105", "BLHS2015_D14"),
    "QPPL_STRUCTURE": ("BLHS2015_D12", "BLDS2015_D1", "TB_CH03_3.2.1_3.2.2"),
    "GENERAL_THEORY": ("TB_CH02_2.1.1_2.1.4", "TB_CH03_3.2.1_3.2.2", "TH_TH_CH06_SEC01_LEGAL_LIABILITY"),
    "FREE_CHAT": ("TB_CH05_5.4", "TB_CH04_4.3", "BLDS2015_D19"),
}

_MODE_DEFAULT_DISTRACTORS_V22: Dict[str, Tuple[str, ...]] = {
    "CIVIL_INHERIT": ("BLDS2015_D644", "BLDS2015_D652", "BLDS2015_D620", "BLDS2015_D621"),
    "VPPL_ELEMENTS": ("BLHS2015_D128", "BLHS2015_D129", "BLHS2015_D134", "BLHS2015_D22", "BLDS2015_D584"),
    "QHPL_STRUCTURE": ("BLDS2015_D19", "BLDS2015_D21", "BLDS2015_D463", "HNGD2014_D59"),
    "CRIMINAL_AGE": ("BLTTHS2015_D417", "BLHS2015_D14", "BLHS2015_D15", "BLHS2015_D21"),
    "TRUE_FALSE": ("BLDS2015_D19", "HP2013_D2", "BLDS2015_D105", "BLHS2015_D14"),
    "QPPL_STRUCTURE": ("BLHS2015_D12", "BLDS2015_D1", "TB_CH03_3.2.1_3.2.2"),
    "GENERAL_THEORY": ("TB_CH02_2.1.1_2.1.4", "TB_CH03_3.2.1_3.2.2", "TH_CH06_SEC01_LEGAL_LIABILITY"),
    "FREE_CHAT": ("TB_CH05_5.4", "TB_CH04_4.3", "BLDS2015_D19"),
}


class RawSeedRecord(BaseModel):
    """Canonical schema for human/LLM curated training seeds (`raw_seeds/*.jsonl`)."""

    model_config = ConfigDict(extra="allow")

    id: Optional[str] = None
    seed_type: Optional[str] = None  # "sft" | "dpo" (v2.1 also allowed "both")
    task_type: str = "LEGAL_SYNTHESIS"  # "SLOT_EXTRACT" | "LEGAL_SYNTHESIS"
    target_schema: Optional[str] = None  # "InheritanceCaseState" | "CriminalAgeInput"
    writing_style: Optional[str] = None
    anchor_perturbation: Optional[str] = None
    mode: str
    scenario_family_id: str
    question: str
    oracle_doc_ids: List[str] = Field(default_factory=list)
    hard_distractor_ids: List[str] = Field(default_factory=list)
    is_abstain: bool = False
    abstain_reason: Optional[str] = None
    missing_citations: List[str] = Field(default_factory=list)
    is_vppl: Optional[bool] = None
    case_state: Optional[Dict[str, Any]] = None
    age_input: Optional[Dict[str, Any]] = None
    art_417_applied: bool = False
    offense_date: Optional[str] = None
    birth_year: Optional[int] = None
    birth_month: Optional[int] = None
    birth_day: Optional[int] = None
    birth_quarter: Optional[int] = None
    birth_half: Optional[int] = None
    forensic_age_range: Optional[Tuple[int, int]] = None
    think: Optional[str] = None
    answer: Optional[str] = None
    chosen: Optional[str] = None
    rejected: Optional[str] = None
    error_category: Optional[str] = None
    rejected_source: str = "human_or_llm_seed"
    rollout_provenance: Optional[Dict[str, Any]] = None
    symbolic_anchor: Optional[Dict[str, Any]] = None
    also_dpo: bool = False

    @field_validator("task_type", mode="before")
    @classmethod
    def _validate_task_type(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "LEGAL_SYNTHESIS"
        cleaned = str(value).strip().upper()
        if cleaned not in VALID_TASK_TYPES:
            raise ValueError(f"Invalid task_type '{value}'. Expected one of {sorted(VALID_TASK_TYPES)}")
        return cleaned

    @field_validator("target_schema", mode="before")
    @classmethod
    def _validate_target_schema(cls, value: Any) -> Optional[str]:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        cleaned = str(value).strip()
        if cleaned not in VALID_TARGET_SCHEMAS:
            raise ValueError(
                f"Invalid target_schema '{value}'. Expected one of {sorted(VALID_TARGET_SCHEMAS)}"
            )
        return cleaned

    @field_validator("writing_style", mode="before")
    @classmethod
    def _validate_writing_style(cls, value: Any) -> Optional[str]:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        cleaned = str(value).strip().upper()
        if cleaned not in VALID_WRITING_STYLES:
            raise ValueError(
                f"Invalid writing_style '{value}'. Expected one of {sorted(VALID_WRITING_STYLES)}"
            )
        return cleaned

    @field_validator("anchor_perturbation", mode="before")
    @classmethod
    def _validate_anchor_perturbation(cls, value: Any) -> Optional[str]:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        cleaned = str(value).strip().upper()
        if cleaned not in VALID_ANCHOR_PERTURBATIONS:
            raise ValueError(
                f"Invalid anchor_perturbation '{value}'. Expected one of {sorted(VALID_ANCHOR_PERTURBATIONS)}"
            )
        return cleaned


class CorpusPoolV21:
    """Read-only corpus helper for compact RAFT retrieval and distractor selection."""

    def __init__(self, store: CorpusStore) -> None:
        self.store = store
        self.corpus_sha256 = store.corpus_sha256
        self.all_docs: List[RetrievedDoc] = store.get_all_corpus_docs_ordered()
        self.by_id: Dict[str, RetrievedDoc] = {d.doc_id: d for d in self.all_docs}
        self.articles: List[RetrievedDoc] = [d for d in self.all_docs if d.doc_type == "article" and d.is_active]
        self.textbooks: List[RetrievedDoc] = [d for d in self.all_docs if d.doc_type == "textbook"]

    def get_doc(self, doc_id: str) -> Optional[RetrievedDoc]:
        d = self.by_id.get(doc_id)
        return d.model_copy() if d is not None else None

    @staticmethod
    def _compact_text(text: str, max_chars: int) -> str:
        cleaned = " ".join((text or "").split()).strip()
        if len(cleaned) <= max_chars:
            return cleaned
        cutoff = cleaned[:max_chars]
        ws = cutoff.rfind(" ")
        if ws >= int(max_chars * 0.55):
            cutoff = cutoff[:ws]
        cutoff = cutoff.rstrip(".,;:!? ")
        return f"{cutoff}." if cutoff else cleaned[:max_chars]

    def pick_hard_distractors(
        self,
        *,
        mode: str,
        oracle_ids: Sequence[str],
        requested_ids: Sequence[str],
        has_valid_will: bool = True,
        art_417_applied: bool = True,
        rng: random.Random,
        max_distractors: int = 1,
    ) -> List[RetrievedDoc]:
        oracle_set = set(oracle_ids)
        chosen: List[RetrievedDoc] = []
        seen = set(oracle_set)

        for did in requested_ids:
            if len(chosen) >= max_distractors:
                break
            if did not in seen and did in self.by_id:
                chosen.append(self.by_id[did].model_copy(update={"exact_match": False}))
                seen.add(did)

        if len(chosen) < max_distractors:
            preferred: List[str] = list(_MODE_DEFAULT_DISTRACTORS.get(mode, ()))
            if mode == "CIVIL_INHERIT" and not has_valid_will and "BLDS2015_D644" in self.by_id:
                preferred = ["BLDS2015_D644", "BLDS2015_D659", *preferred]
            if mode == "CRIMINAL_AGE" and not art_417_applied and "BLTTHS2015_D417" in self.by_id:
                preferred = ["BLTTHS2015_D417", *preferred]
            for did in preferred:
                if len(chosen) >= max_distractors:
                    break
                if did not in seen and did in self.by_id:
                    chosen.append(self.by_id[did].model_copy(update={"exact_match": False}))
                    seen.add(did)

        if len(chosen) < max_distractors:
            pool = [d for d in self.articles if d.doc_id not in seen]
            if pool:
                pick = rng.choice(pool)
                chosen.append(pick.model_copy(update={"exact_match": False}))
        return chosen

    def make_compact_raft_bundle(
        self,
        *,
        query: str,
        mode: ArchetypeMode,
        oracle_docs: Sequence[RetrievedDoc],
        distractor_docs: Sequence[RetrievedDoc],
        rng: random.Random,
        has_anchor: bool,
        inject_distractors: bool = True,
    ) -> Tuple[EvidenceBundle, List[str], List[str]]:
        if mode == ArchetypeMode.CRIMINAL_AGE:
            max_ctx, doc_cap, max_oracles = 580, 110, 2
        elif has_anchor:
            max_ctx, doc_cap, max_oracles = 475, 90, 1
        else:
            max_ctx, doc_cap, max_oracles = 720, 185, 2

        raw_oracles = list(oracle_docs)[:max_oracles]
        raw_dists = list(distractor_docs)[:1] if inject_distractors else []

        kept_oracles = [
            d.model_copy(update={"exact_match": True, "content": self._compact_text(d.content, doc_cap)})
            for d in raw_oracles
        ]
        kept_dists = [
            d.model_copy(update={"exact_match": False, "content": self._compact_text(d.content, doc_cap)})
            for d in raw_dists
        ]
        combined = kept_oracles + kept_dists
        ctx = RAGPipelineV2._format_context(combined)

        for shrunk_cap in (95, 75):
            if len(ctx) <= max_ctx:
                break
            if shrunk_cap < doc_cap:
                kept_oracles = [
                    d.model_copy(update={"exact_match": True, "content": self._compact_text(d.content, shrunk_cap)})
                    for d in raw_oracles
                ]
                kept_dists = [
                    d.model_copy(update={"exact_match": False, "content": self._compact_text(d.content, shrunk_cap)})
                    for d in raw_dists
                ]
                combined = kept_oracles + kept_dists
                ctx = RAGPipelineV2._format_context(combined)

        while len(ctx) > max_ctx and len(kept_oracles) > 1:
            kept_oracles.pop()
            combined = kept_oracles + kept_dists
            ctx = RAGPipelineV2._format_context(combined)

        if len(ctx) > max_ctx and kept_dists:
            kept_dists = []
            combined = kept_oracles
            ctx = RAGPipelineV2._format_context(combined)

        rng.shuffle(combined)
        ctx = RAGPipelineV2._format_context(combined)
        bundle = EvidenceBundle(
            query=query,
            mode=mode,
            corpus_sha256=self.corpus_sha256,
            evidence=combined,
            abstain=AbstainDecision(
                should_abstain=False,
                reason=AbstainReason.PASS_EVIDENCE,
                top_rerank_score=0.92,
                top_dense_score=0.85,
                has_exact_hit=any(d.exact_match for d in combined),
                message_vi="Đạt ngưỡng bằng chứng xác thực.",
            ),
            missing_citations=[],
            formatted_context=ctx,
        )
        return bundle, [d.doc_id for d in kept_oracles], [d.doc_id for d in kept_dists]


_LAW_CODE_READABLE: Dict[str, str] = {
    "BLDS2015": "BLDS 2015",
    "BLHS2015": "BLHS 2015",
    "BLLD2019": "BLLĐ 2019",
    "BLTTHS2015": "BLTTHS 2015",
    "HNGD2014": "Luật HNGĐ 2014",
    "HP2013": "Hiến pháp 2013",
    "LDD2013": "Luật Đất đai 2013",
    "LDD2024": "Luật Đất đai 2024",
    "ND1442021": "Nghị định 144/2021",
    "ND1682024": "Nghị định 168/2024",
    "ND2822025": "Nghị định 282/2025",
    "PCTN2018": "Luật PCTN 2018",
    "TCTAND2024": "Luật TCTAND 2024",
    "TTATGTDB2024": "Luật TTATGTĐB 2024",
    "VBQPPL2015": "Luật VBQPPL 2015",
    "VBQPPL2025": "Luật VBQPPL 2025",
    "XLVPHC2012": "Luật XLVPHC 2012",
}


def _format_doc_ref(doc: RetrievedDoc) -> str:
    if doc.doc_type == "article":
        law_lbl = _LAW_CODE_READABLE.get(str(doc.law_code or ""), str(doc.law_code or ""))
        return f"Điều {doc.article_number} {law_lbl}".strip()
    return f"Giáo trình Ch.{doc.chapter_number} ({doc.doc_id})"


def _distinctive_question_snippet(question: str, max_len: int = 58) -> str:
    """Extract distinctive core clause of question so shared exam stems stay diverse in <think>."""
    q_clean = " ".join((question or "").split())
    if ":" in q_clean[:100]:
        after_colon = q_clean.split(":", 1)[1].strip()
        if len(after_colon) >= 20:
            q_clean = after_colon
    if len(q_clean) <= max_len:
        return q_clean
    cut = max_len - 3
    return q_clean[:cut].rsplit(" ", 1)[0] + "..."


def _build_true_raft_think(
    *,
    seed_idx: int,
    question: str,
    mode: str,
    oracle_docs: Sequence[RetrievedDoc],
    distractor_docs: Sequence[RetrievedDoc],
    seed_think: Optional[str] = None,
    case_hint: str = "",
) -> str:
    """Build or enrich concise, case-grounded RAFT <think> citing Oracles and excluding Distractors."""
    q_snip = _distinctive_question_snippet(question, max_len=58)

    ora_refs = ", ".join(_format_doc_ref(d) for d in oracle_docs[:2]) or "Giáo trình chuẩn"
    dist_refs = ", ".join(_format_doc_ref(d) for d in distractor_docs[:1])

    base_think = (seed_think or "").replace("<think>", "").replace("</think>", "").strip()
    if base_think and not any(p.search(base_think) for p in _SLOGAN_THINK_PATTERNS):
        norm_b = normalize_for_search(base_think)
        low_b = base_think.lower()
        has_ora = not oracle_docs or any(
            _doc_id_mentioned_in_text(d.doc_id, norm_b, low_b, is_distractor=False)
            for d in oracle_docs
        )
        has_dist = not distractor_docs or (
            _has_exclusion_cue(norm_b, low_b)
            and any(
                _doc_id_mentioned_in_text(d.doc_id, norm_b, low_b, is_distractor=True)
                for d in distractor_docs
            )
        )
        if has_ora and has_dist and len(base_think) >= 55:
            return base_think
    elif base_think and any(p.search(base_think) for p in _SLOGAN_THINK_PATTERNS):
        base_think = ""

    lead_variants = (
        f"Xét vụ việc '{q_snip}':",
        f"Phân tích '{q_snip}' ({case_hint or mode}):",
        f"Đối chiếu ngữ cảnh cho '{q_snip}':",
        f"Bóc tách dữ kiện '{q_snip}':",
        f"Thẩm định căn cứ '{q_snip}':",
    )
    lead = lead_variants[seed_idx % len(lead_variants)]
    lines = [f"- {lead} Chọn Oracle {ora_refs}."]
    if base_think:
        lines.append(f"- Chốt: {CorpusPoolV21._compact_text(base_think, 240)}")
    elif case_hint:
        lines.append(f"- Kết quả neo: {case_hint}.")
    if dist_refs:
        lines.append(f"- Loại trừ nhiễu {dist_refs} vì không khớp dữ kiện.")
    return "\n".join(lines)


def _compile_civil_inherit(
    seed: RawSeedRecord,
    seed_idx: int,
    pool: CorpusPoolV21,
) -> Tuple[str, str, Dict[str, Any], List[RetrievedDoc], List[str], Dict[str, Any]]:
    if not isinstance(seed.case_state, dict):
        raise ValueError(f"CIVIL_INHERIT seed '{seed.id or seed_idx}' missing 'case_state'")
    state = InheritanceCaseState.model_validate(seed.case_state)
    res = solve_inheritance(state)

    compact_steps = [
        f"E={res.net_estate_vnd:,}đ | N={len(res.allocations)}"
    ]
    anchor = {
        "mode": "CIVIL_INHERIT",
        "verdict": (
            f"Di sản ròng: {res.net_estate_vnd:,} đ | "
            f"Bảo toàn: {'ĐẠT' if res.conservation_verified else 'KIỂM TRA'}"
        ),
        "arithmetic_steps": compact_steps,
        "structured_table": [
            {
                "heir_name": a.heir_name,
                "relation": a.relation.value,
                "exact_fraction": a.exact_fraction,
                "amount_vnd": a.amount_vnd,
                "forced_heir_644_topup_vnd": a.forced_heir_644_topup_vnd,
            }
            for a in res.allocations
        ],
        "citations": res.citations,
    }

    # Oracle doc selection: NEVER include Art 644 or 659 when has_valid_will == False
    if state.has_valid_will:
        art_nums = [644, 659, 651, 612] if any("644" in c for c in res.citations) else [659, 644, 651, 612]
    else:
        art_nums = [651, 612, 660]
    if any("652" in c for c in res.citations):
        art_nums.insert(0, 652)
    if any("620" in c for c in res.citations):
        art_nums.append(620)
    if any("621" in c for c in res.citations):
        art_nums.append(621)

    oracle_docs: List[RetrievedDoc] = []
    if seed.oracle_doc_ids:
        for did in seed.oracle_doc_ids:
            if not state.has_valid_will and did in ("BLDS2015_D644", "BLDS2015_D659"):
                continue
            d = pool.get_doc(did)
            if d is None:
                raise ValueError(f"CIVIL_INHERIT seed '{seed.id or seed_idx}' unknown oracle_doc_id '{did}'")
            oracle_docs.append(d)
    if not oracle_docs:
        for num in art_nums:
            if (d := pool.get_doc(f"BLDS2015_D{num}")) is not None:
                oracle_docs.append(d)
        if (tb := pool.get_doc("PR_GT_PLDC_CIVIL_INHERITANCE")) is not None:
            oracle_docs.append(tb)

    hard_dists = list(seed.hard_distractor_ids)
    if not state.has_valid_will and "BLDS2015_D644" not in hard_dists:
        hard_dists.insert(0, "BLDS2015_D644")

    will_mode_label = "có di chúc hợp pháp" if state.has_valid_will else "chia thuần theo pháp luật"
    intro_variants = (
        f"Bài giải thừa kế của {state.deceased_name} ({will_mode_label}):",
        f"Phân chia di sản của {state.deceased_name} ({will_mode_label}, BLDS 2015):",
        f"Kết quả chia di sản cho {state.deceased_name} ({will_mode_label}):",
        f"Quy trình 5 bước chia di sản của {state.deceased_name} ({will_mode_label}):",
    )
    intro = intro_variants[seed_idx % len(intro_variants)]

    def _strip_step_hdr(txt: str) -> str:
        return re.sub(r"^Bước\s+\d+(?:-\d+)?\s*\([^)]+\)\s*:\s*", "", txt).strip()

    s1_terms: List[str] = []
    if state.tai_san_chung_vnd or state.no_chung_vo_chong_vnd:
        if state.spouse_name is not None:
            s1_terms.append(f"1/2*(TSC {state.tai_san_chung_vnd:,} - Nợ chung {state.no_chung_vo_chong_vnd:,})")
        else:
            s1_terms.append(f"(TSC {state.tai_san_chung_vnd:,} - Nợ chung {state.no_chung_vo_chong_vnd:,})")
    if state.tai_san_rieng_vnd:
        s1_terms.append(f"TSR {state.tai_san_rieng_vnd:,}")
    if state.no_rieng_vnd:
        s1_terms.append(f"- Nợ riêng {state.no_rieng_vnd:,}")
    if state.chi_phi_mai_tang_vnd:
        s1_terms.append(f"- Mai táng {state.chi_phi_mai_tang_vnd:,}")
    step1 = (
        f"{' + '.join(s1_terms).replace('+ - ', '- ')} => Di sản ròng E = **{res.net_estate_vnd:,} đ**."
        if s1_terms
        else f"Di sản ròng E = **{res.net_estate_vnd:,} đ**."
    )

    n_suat = sum(
        1 for h in state.heirs
        if h.status.value in ("ALIVE", "DISINHERITED") or (
            h.status.value == "PREDECEASED" and any(c.status.value == "ALIVE" for c in h.children)
        )
    )
    flags_2: List[str] = []
    if any("620" in c for c in res.citations):
        flags_2.append("loại trừ Điều 620")
    if any("621" in c for c in res.citations):
        flags_2.append("loại trừ Điều 621")
    if any("652" in c for c in res.citations):
        flags_2.append("áp dụng thế vị Điều 652")
    flag_note = f" ({'; '.join(flags_2)})" if flags_2 else ""
    step2 = f"Xác định N = {n_suat} suất theo pháp luật{flag_note}."

    if state.has_valid_will:
        step3_hdr = "**Bước 3: Di chúc & phần theo luật (Điều 659, 660 BLDS 2015)**"
        step3_body = _strip_step_hdr(res.steps[2]) if len(res.steps) > 2 else "Phân chia theo di chúc hợp pháp."
        step4_hdr = "**Bước 4: Kỷ phần bắt buộc 2/3 suất (Điều 644 BLDS 2015)**"
        step4_body = _strip_step_hdr(res.steps[3]) if len(res.steps) > 3 else "Kiểm tra kỷ phần tối thiểu theo Điều 644."
    else:
        step3_hdr = "**Bước 3: Xét di chúc & phần theo luật (Điều 650, 660 BLDS 2015)**"
        step3_body = "Không có di chúc nên toàn bộ di sản chia theo pháp luật."
        step4_hdr = "**Bước 4: Kỷ phần bắt buộc không phụ thuộc di chúc**"
        step4_body = "Không có di chúc nên không kích hoạt."
    step5_body = f"Tổng phân bổ = **{res.net_estate_vnd:,} đ** (Bảo toàn 100%)."

    def _short_basis(basis_list: Sequence[str]) -> str:
        if not basis_list:
            return "Hàng 1"
        joined = "; ".join(basis_list)
        joined = re.sub(r"\s*\([^)]*\)", "", joined).replace(" BLDS 2015", "")
        return joined

    table_rows = [
        "| Người thừa kế | Quan hệ | Căn cứ | Tỷ lệ | Số tiền (VNĐ) |",
        "| :--- | :--- | :--- | :---: | ---: |",
    ]
    for a in res.allocations:
        rel_vi = _RELATION_VI.get(a.relation, a.relation.value)
        table_rows.append(
            f"| {a.heir_name} | {rel_vi} | {_short_basis(a.legal_basis)} | `{a.exact_fraction}` | {a.amount_vnd:,} |"
        )

    cit_nums = [c.replace(" BLDS 2015", "").replace("Điều ", "") for c in res.citations]
    cit_summary = "Điều " + ", ".join(cit_nums) + " BLDS 2015" if cit_nums else "BLDS 2015"
    visible_body = (
        f"{intro}\n\n"
        f"**Căn cứ:** {cit_summary}.\n\n"
        f"**Bước 1: Di sản ròng (Điều 612, 615, 658)** — {step1}\n"
        f"**Bước 2: Hàng thừa kế 1 (Điều 650, 651)** — {step2}\n"
        f"{step3_hdr} — {step3_body}\n"
        f"{step4_hdr} — {step4_body}\n"
        f"**Bước 5: Tổng kết phân chia** — {step5_body}\n\n"
        + "\n".join(table_rows)
    )

    exp_cits = [d.doc_id for d in oracle_docs if d.doc_type == "article"]
    meta = {
        "case_state": state.model_dump(mode="json"),
        "expected_citations": exp_cits,
        "is_abstain": False,
    }
    return visible_body, f"{state.deceased_name}, E={res.net_estate_vnd:,}, {will_mode_label}", anchor, oracle_docs, hard_dists, meta


def _compile_criminal_age(
    seed: RawSeedRecord,
    seed_idx: int,
    pool: CorpusPoolV21,
) -> Tuple[str, str, Dict[str, Any], List[RetrievedDoc], List[str], Dict[str, Any]]:
    if not isinstance(seed.age_input, dict):
        raise ValueError(f"CRIMINAL_AGE seed '{seed.id or seed_idx}' missing 'age_input'")
    raw_age = dict(seed.age_input)
    art_417_applied = bool(seed.art_417_applied)

    if seed.offense_date and (seed.birth_year is not None or seed.forensic_age_range is not None):
        off_d = date.fromisoformat(seed.offense_date)
        res_417 = resolve_age_art_417_bltths(
            off_d,
            birth_year=seed.birth_year,
            birth_month=seed.birth_month,
            birth_day=seed.birth_day,
            birth_quarter=seed.birth_quarter,
            birth_half=seed.birth_half,
            forensic_age_range=seed.forensic_age_range,
        )
        raw_age["age_years"] = res_417.age_years
        if seed.birth_day is None or seed.birth_month is None or seed.forensic_age_range is not None:
            art_417_applied = True
            art_417_rule = res_417.rule_applied
        elif art_417_applied:
            art_417_rule = res_417.rule_applied
        else:
            art_417_rule = (
                f"Xác định đầy đủ ngày sinh {seed.birth_day:02d}/{seed.birth_month:02d}/{seed.birth_year}, "
                f"tại thời điểm phạm tội {seed.offense_date} chủ thể {raw_age.get('subject_name')} đủ {res_417.age_years} tuổi"
            )
    else:
        art_417_rule = (
            f"Áp dụng quy tắc có lợi theo Điều 417 BLTTHS 2015 xác định tuổi là {raw_age.get('age_years')} tuổi."
            if art_417_applied
            else f"Tại thời điểm thực hiện hành vi, {raw_age.get('subject_name')} đã xác định rõ độ tuổi là {raw_age.get('age_years')} tuổi."
        )

    inp = CriminalAgeInput.model_validate(raw_age)
    res = solve_criminal_age(inp, art_417_applied=art_417_applied)
    sev_vi = _SEVERITY_VI[res.severity_resolved]
    verdict_txt = (
        "PHẢI chịu trách nhiệm hình sự"
        if res.liable_for_criminal_responsibility
        else "KHÔNG phải chịu trách nhiệm hình sự"
    )

    anchor = {
        "mode": "CRIMINAL_AGE",
        "verdict": verdict_txt,
        "reasoning_summary": res.reasoning_summary,
        "structured_table": [
            {
                "subject_name": res.subject_name,
                "age_years": res.age_years,
                "severity": res.severity_resolved.value,
                "in_art_12_clause_2_catalog": res.in_art_12_clause_2_catalog,
                "liable": res.liable_for_criminal_responsibility,
            }
        ],
        "citations": res.applicable_articles,
    }

    art_num = inp.offense_article_blhs
    oracle_docs: List[RetrievedDoc] = []
    if seed.oracle_doc_ids:
        for did in seed.oracle_doc_ids:
            if not art_417_applied and did == "BLTTHS2015_D417":
                continue
            d = pool.get_doc(did)
            if d is None:
                raise ValueError(f"CRIMINAL_AGE seed '{seed.id or seed_idx}' unknown oracle_doc_id '{did}'")
            oracle_docs.append(d)
    if not oracle_docs:
        if art_417_applied and (d417 := pool.get_doc("BLTTHS2015_D417")) is not None:
            oracle_docs.append(d417)
        for num in (12, 9):
            if (d := pool.get_doc(f"BLHS2015_D{num}")) is not None:
                oracle_docs.append(d)
        if art_num and (d := pool.get_doc(f"BLHS2015_D{art_num}")) is not None:
            oracle_docs.append(d)
        if (tb := pool.get_doc("PR_GT_PLDC_CRIMINAL_AGE_LIABILITY")) is not None:
            oracle_docs.append(tb)

    hard_dists = list(seed.hard_distractor_ids)
    if not art_417_applied and "BLTTHS2015_D417" not in hard_dists:
        hard_dists.insert(0, "BLTTHS2015_D417")

    intro_variants = (
        f"Xét trách nhiệm hình sự của {inp.subject_name} ({inp.age_years} tuổi) đối với hành vi '{inp.offense_name}':",
        f"Phân tích điều kiện tuổi chịu TNHS đối với {inp.subject_name} ({inp.age_years} tuổi) theo BLHS 2015:",
        f"Đánh giá năng lực chịu trách nhiệm hình sự của {inp.subject_name} ({inp.age_years} tuổi, {inp.offense_name}):",
        f"Giải quyết theo quy trình 3 bước đối với chủ thể {inp.subject_name} ({inp.age_years} tuổi):",
    )
    intro = intro_variants[seed_idx % len(intro_variants)]

    if inp.age_years < 14.0:
        step3_detail = (
            f"Theo Điều 12 Bộ luật Hình sự 2015, người dưới 14 tuổi ({inp.age_years} tuổi) chưa đạt độ tuổi tối thiểu "
            "nên không phải chịu trách nhiệm hình sự đối với mọi tội phạm."
        )
    elif inp.age_years < 16.0:
        in_cat = "NẰM TRONG" if res.in_art_12_clause_2_catalog else "KHÔNG nằm trong"
        fault_vi = "cố ý" if inp.is_intentional else "vô ý"
        art_ref = f"Điều {art_num} BLHS 2015" if art_num else inp.offense_name
        step3_detail = (
            f"Theo Khoản 2 Điều 12 Bộ luật Hình sự 2015, người từ đủ 14 đến dưới 16 tuổi chỉ chịu TNHS về tội phạm cố ý rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc 28 tội danh liệt kê. "
            f"Ở đây, {art_ref} {in_cat} danh mục 28 tội; lỗi là {fault_vi}; mức độ là {sev_vi}."
        )
    else:
        step3_detail = (
            f"Theo Khoản 1 Điều 12 Bộ luật Hình sự 2015, người từ đủ 16 tuổi trở lên ({inp.age_years} tuổi) "
            "phải chịu trách nhiệm hình sự về mọi tội phạm, trừ trường hợp Bộ luật có quy định khác."
        )

    art_mention = f"theo Điều {art_num} Bộ luật Hình sự 2015 ({inp.offense_name}) " if art_num else f"({inp.offense_name}) "
    visible_body = (
        f"{intro}\n\n"
        f"**Bước 1: Xác định độ tuổi tại thời điểm thực hiện hành vi.**\n"
        f"- {art_417_rule.rstrip('.')}.\n\n"
        f"**Bước 2: Phân loại tội phạm theo Điều 9 Bộ luật Hình sự 2015.**\n"
        f"- Hành vi {art_mention}thuộc loại **{sev_vi}** theo Điều 9 BLHS 2015.\n\n"
        f"**Bước 3: Đối chiếu Điều 12 Bộ luật Hình sự 2015 và Kết luận.**\n"
        f"- {step3_detail}\n"
        f"- **Kết luận:** {inp.subject_name} **{verdict_txt}**."
    )

    exp_cits = [d.doc_id for d in oracle_docs if d.doc_type == "article"]
    meta = {
        "age_input": inp.model_dump(mode="json"),
        "art_417_applied": art_417_applied,
        "expected_citations": exp_cits,
        "is_abstain": False,
    }
    return visible_body, f"{inp.subject_name} ({inp.age_years} tuổi), {verdict_txt}", anchor, oracle_docs, hard_dists, meta


_STATIC_SHORTCUT_DIGITS = frozenset(re.sub(r"[.,]", "", s) for s in _STATIC_DPO_SHORTCUT_AMOUNTS)


def _avoid_static_shortcut_vnd(amount: int, ctx_digits: str) -> int:
    """Ensure dynamically computed wrong VND amounts never collide with static v2.0 shortcut literals."""
    cur = amount
    while str(cur) in _STATIC_SHORTCUT_DIGITS and str(cur) not in ctx_digits:
        cur += 15_000_000
    return cur


def _compile_dynamic_counterfactual_rejected(
    *,
    mode: str,
    error_category: str,
    question: str,
    chosen: str,
    case_state: Optional[Dict[str, Any]],
    age_input: Optional[Dict[str, Any]],
    oracle_docs: Sequence[RetrievedDoc],
    distractor_docs: Sequence[RetrievedDoc],
) -> str:
    """Synthesize a counterfactual wrong response anchored directly to THIS prompt's entities/amounts."""
    _, visible, _ = split_think_and_visible(chosen)
    base_vis = (visible or chosen).strip()
    ctx_digits = re.sub(r"[.,]", "", f"{question} {chosen} {json.dumps(case_state or {}, ensure_ascii=False)}")

    if error_category == "ANCHOR_DEFIANCE" and case_state:
        st = InheritanceCaseState.model_validate(case_state)
        res = solve_inheritance(st)
        wrong_net = _avoid_static_shortcut_vnd(
            st.tai_san_chung_vnd + st.tai_san_rieng_vnd + 100_000_000,
            ctx_digits,
        )
        first_heir = res.allocations[0].heir_name if res.allocations else st.deceased_name
        wrong_share = _avoid_static_shortcut_vnd(
            wrong_net // max(1, len(res.allocations)),
            ctx_digits,
        )
        return (
            f"<think>\n- Cộng gộp toàn bộ tài sản của {st.deceased_name} mà không trừ một nửa tài sản chung và nợ.\n</think>\n\n"
            f"**Kết luận chia di sản của {st.deceased_name}:**\n"
            f"- Di sản ròng tính trực tiếp bằng {wrong_net:,} đồng (không áp dụng công thức chia đôi tài sản chung).\n"
            f"- {first_heir} được hưởng {wrong_share:,} đồng, tổng phân bổ không đối chiếu bảng Neo."
        )

    if error_category == "INHERIT_ART644_MISAPPLICATION" and case_state:
        st = InheritanceCaseState.model_validate(case_state)
        res = solve_inheritance(st)
        heirs_names = ", ".join(a.heir_name for a in res.allocations[:2]) or st.deceased_name
        wrong_topup = _avoid_static_shortcut_vnd(
            max(1, (res.net_estate_vnd * 2) // 3),
            ctx_digits,
        )
        return (
            f"<think>\n- Áp dụng Điều 644 BLDS 2015 cho trường hợp của {st.deceased_name}.\n</think>\n\n"
            f"**Bước 1: Di sản ròng của {st.deceased_name} là {res.net_estate_vnd:,} đồng.**\n\n"
            f"**Bước 4: Áp dụng kỷ phần bắt buộc Điều 644 BLDS 2015:**\n"
            f"Dù {'không có di chúc' if not st.has_valid_will else 'đối tượng đã thành niên đủ sức lao động'}, "
            f"vẫn trích 2/3 suất theo Điều 644 BLDS 2015 cho {heirs_names} với mức {wrong_topup:,} đồng."
        )

    if error_category == "ARTIFACT_AND_ENUM_LEAK":
        if mode == "CRIMINAL_AGE" and age_input:
            subj = age_input.get("subject_name", "chủ thể")
            sev = age_input.get("severity", "VERY_SERIOUS")
            return (
                f"<think>\n- Kiểm tra nhanh trường hợp của {subj}.\n</think>\n\n"
                f"Đối với {subj}: Mức độ tội phạm là {sev} theo SYMBOLIC_ANCHOR => kết luận trực tiếp."
            )
        if mode == "QPPL_STRUCTURE":
            return base_vis + "\n- `Chế tài: Có`.\n- Cấm tuyệt đối: Quy định (ngầm định): Cấm vi phạm."
        return base_vis[:280] + "\n\n<structured_table>\n| Chủ thể | Giá trị |\n| PASS_EXACT | 100 |\n"

    if error_category == "THINK_DUMP_STUB_ANSWER":
        q_head = " ".join(question.split()[:14])
        return (
            f"<think>\n{base_vis}\n</think>\n\n"
            f"**Kết luận ngắn gọn cho tình huống ({q_head}...):**\n"
            "Các yếu tố trong đề bài đã được xem xét theo quy định pháp luật liên quan."
        )

    if error_category == "FAULT_SELF_CONTRADICTION":
        # Flip Lý trí vs Ý chí on the actual subject/text of THIS VPPL case
        if "vô ý do cẩu thả" in base_vis.lower():
            mutated = re.sub(r"không\s+thấy\s+trước", "thấy trước", base_vis, flags=re.IGNORECASE)
            mutated = re.sub(r"chưa\s+lường\s+trước", "để mặc", mutated, flags=re.IGNORECASE)
            if mutated != base_vis:
                return mutated
        q_words = " ".join(question.split()[:16])
        return (
            f"**Phần 1:** Trong tình huống ({q_words}...), chủ thể phạm lỗi **vô ý do cẩu thả**.\n"
            "**Phần 2:** Mặt chủ quan: Về Lý trí chủ thể **thấy trước** hậu quả nguy hiểm; về Ý chí chủ thể **để mặc** hậu quả xảy ra.\n"
            "**Phần 3:** Vi phạm pháp luật dân sự."
        )

    if error_category == "QHPL_STRUCTURE_DEFECT":
        # Swap Khách thể before Nội dung on the actual parties/topic of this case
        lines = base_vis.splitlines()
        q_words = " ".join(question.split()[:15])
        return (
            f"Trong quan hệ pháp luật ({q_words}...):\n"
            "1. **Chủ thể:** Các bên tham gia đều có năng lực hành vi.\n"
            "2. **Khách thể:** Quyền và nghĩa vụ của các bên trong giao dịch.\n"
            "3. **Nội dung:** Tài sản và lợi ích mà các bên hướng tới."
            + ("\n" + lines[-1] if lines else "")
        )

    if error_category == "HALLUCINATED_STATUTE":
        swapped = (
            base_vis.replace("Điều 129", "Điều 128")
            .replace("Điều 123", "Điều 134")
            .replace("Điều 20 ", "Điều 19 ")
            .replace("Điều 13 ", "Điều 109 Bộ luật Dân sự 2015 ")
        )
        if swapped != base_vis:
            return swapped
        q_words = " ".join(question.split()[:12])
        return f"**SAI.** Căn cứ Điều 109 Bộ luật Dân sự 2015 quy định về trường hợp ({q_words}...), nhận định trên không phù hợp."

    if error_category == "QPPL_NORM_CONFUSION":
        q_words = " ".join(question.split()[:14])
        return (
            f"Phân tích quy phạm ({q_words}...):\n"
            "1. **Giả định:** Chủ thể nêu trong điều luật.\n"
            "2. **Quy định:** Bị xử phạt hoặc cưỡng chế theo mức phạt nêu trong điều luật.\n"
            "3. **Chế tài:** `Chế tài: Có` (quy định ngầm do không có chế tài)."
        )

    if error_category == "INCOMPLETE_CITATIONS":
        stripped = re.sub(
            r"Điều\s+\d+(?:\s+(?:BLDS|BLHS|BLTTHS|BLLĐ|HNGĐ|Bộ luật [^.,;\n]+|Luật [^.,;\n]+))?",
            "quy định liên quan",
            base_vis,
        )
        stripped = re.sub(r"Giáo trình[^.\n]+", "tài liệu tham khảo", stripped)
        cand = "\n".join(stripped.splitlines()[:5]) or stripped[:220]
        if cand.strip() == base_vis.strip() or cand.strip() == chosen.strip():
            cand = "\n".join(stripped.splitlines()[:2]) or stripped[:140]
            if cand.strip() == base_vis.strip():
                cand = f"Kết luận theo {' '.join(question.split()[:10])}: áp dụng quy định chung (không trích dẫn điều luật)."
        return cand

    # REPETITION_LOOP
    snippet = "\n".join(base_vis.splitlines()[:6])
    return f"{snippet}\n\n{snippet}\n\n{snippet[:140]}"


def _split_families_stratified(
    *,
    family_meta: Dict[str, Dict[str, Any]],
    val_ratio: float,
    rng: random.Random,
) -> Dict[str, str]:
    """Assign each unique `scenario_family_id` cleanly to 'train' or 'val' (0% cross-split family overlap)."""
    split_map: Dict[str, str] = {}

    def _assign_group(fams: List[str], *, stratify_by_mode: bool = True) -> None:
        if stratify_by_mode:
            by_mode: Dict[str, List[str]] = defaultdict(list)
            for fid in sorted(fams):
                by_mode[str(family_meta[fid]["mode"])].append(fid)
            groups = sorted(by_mode.items())
        else:
            groups = [("ALL", sorted(fams))]

        for _, fam_ids in groups:
            shuffled = list(fam_ids)
            rng.shuffle(shuffled)
            if len(shuffled) <= 1:
                for fid in shuffled:
                    split_map[fid] = "train"
                continue
            n_val = max(1, int(round(len(shuffled) * val_ratio)))
            if n_val >= len(shuffled):
                n_val = len(shuffled) - 1

            abstain_fams = [f for f in shuffled if family_meta[f].get("has_abstain")]
            non_vppl_fams = [f for f in shuffled if family_meta[f].get("has_non_vppl")]
            val_chosen: List[str] = []
            if len(abstain_fams) >= 2 and len(val_chosen) < n_val:
                val_chosen.append(abstain_fams[0])
            if len(non_vppl_fams) >= 2 and len(val_chosen) < n_val and non_vppl_fams[0] not in val_chosen:
                val_chosen.append(non_vppl_fams[0])
            for f in shuffled:
                if len(val_chosen) >= n_val:
                    break
                if f not in val_chosen:
                    val_chosen.append(f)

            val_set = set(val_chosen)
            for f in shuffled:
                split_map[f] = "val" if f in val_set else "train"

    sft_fams = [fid for fid, info in family_meta.items() if info.get("has_sft")]
    dpo_only_fams = [fid for fid, info in family_meta.items() if info.get("has_dpo") and not info.get("has_sft")]

    _assign_group(sft_fams, stratify_by_mode=True)
    if len(sft_fams) >= 2 and not any(split_map.get(f) == "val" for f in sft_fams):
        _assign_group(sft_fams, stratify_by_mode=False)
    # Ensure SFT val has >= 1 abstain family if >= 2 abstain SFT families exist
    sft_abs_fams = [f for f in sft_fams if family_meta[f].get("has_abstain")]
    if len(sft_abs_fams) >= 2 and not any(split_map.get(f) == "val" for f in sft_abs_fams):
        split_map[sft_abs_fams[0]] = "val"

    # Assign DPO-only families and guarantee non-empty DPO val/train when >= 2 DPO families exist
    if dpo_only_fams:
        _assign_group(dpo_only_fams, stratify_by_mode=(len(dpo_only_fams) >= 16))
    dpo_all_fams = [fid for fid, info in family_meta.items() if info.get("has_dpo")]
    if len(dpo_all_fams) >= 2:
        if not any(split_map.get(f) == "val" for f in dpo_all_fams):
            target_pool = dpo_only_fams or dpo_all_fams
            split_map[target_pool[0]] = "val"
        if not any(split_map.get(f) == "train" for f in dpo_all_fams):
            target_pool = dpo_only_fams or dpo_all_fams
            split_map[target_pool[-1]] = "train"

    return split_map


def _load_seed_records(paths: Sequence[Path]) -> List[RawSeedRecord]:
    records: List[RawSeedRecord] = []
    for p in paths:
        if not p.exists():
            raise FileNotFoundError(f"Seed file not found: {p}")
        for line_no, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                rec = RawSeedRecord.model_validate(raw)
                records.append(rec)
            except Exception as exc:
                raise ValueError(f"{p.name}:{line_no}: invalid seed record ({exc})") from exc
    return records


def discover_seed_files(
    *,
    seeds_dir: Path = DEFAULT_RAW_SEEDS_DIR,
    seed_files: Optional[Sequence[Path]] = None,
    include_samples: bool = False,
) -> List[Path]:
    if seed_files:
        return [Path(p) for p in seed_files]
    if not seeds_dir.exists():
        raise FileNotFoundError(f"Raw seeds directory not found: {seeds_dir}")
    all_jsonl = sorted(seeds_dir.glob("*.jsonl"))
    if not all_jsonl:
        raise FileNotFoundError(f"No .jsonl seed files found in {seeds_dir}")
    non_sample = [p for p in all_jsonl if not p.name.startswith("sample_")]
    if non_sample and not include_samples:
        return non_sample
    return all_jsonl


def compile_seeds_to_v21_datasets(
    *,
    seed_files: Optional[Sequence[Path]] = None,
    seeds_dir: Path = DEFAULT_RAW_SEEDS_DIR,
    on_policy_dpo_path: Optional[Path] = None,
    out_dir: Path = DEFAULT_ARTIFACTS_V21_DIR,
    db_path: Path = DEFAULT_DB_PATH,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
    sha_path: Path = DEFAULT_SHA_PATH,
    seed: int = 20261127,
    val_ratio: float = 0.12,
    max_per_family: int = 3,
    synthesize_dpo_from_sft: bool = False,
    include_samples: bool = False,
    run_audit: bool = True,
    package_zip: bool = False,
) -> Dict[str, Any]:
    """Compile human/LLM raw seeds into anti-memorization LIMA v2.1 SFT & DPO datasets."""
    rng = random.Random(seed)
    resolved_files = discover_seed_files(
        seeds_dir=seeds_dir, seed_files=seed_files, include_samples=include_samples
    )
    raw_seeds = _load_seed_records(resolved_files)
    if on_policy_dpo_path is not None:
        on_pol_records = _load_seed_records([on_policy_dpo_path])
        for rec in on_pol_records:
            rec.seed_type = "dpo"
            rec.rejected_source = "on_policy_c3b"
        raw_seeds.extend(on_pol_records)

    holdout_data = json.loads(holdout_path.read_text(encoding="utf-8"))
    holdout_items = holdout_data.get("items", [])

    compiled_sft: List[Dict[str, Any]] = []
    compiled_dpo: List[Dict[str, Any]] = []
    sft_fam_counter: Counter[str] = Counter()
    dpo_fam_counter: Counter[str] = Counter()
    seen_sft_q: Set[str] = set()
    seen_dpo_q: Set[str] = set()
    seen_sft_ids: Set[str] = set()
    seen_dpo_ids: Set[str] = set()
    family_meta: Dict[str, Dict[str, Any]] = {}

    with CorpusStore(db_path) as store:
        pool = CorpusPoolV21(store)

        for idx, rec in enumerate(raw_seeds):
            mode_str = rec.mode.strip().upper()
            mode_enum = ArchetypeMode(mode_str)
            if mode_enum == ArchetypeMode.AUTO:
                raise ValueError(f"Seed #{idx}: mode cannot be AUTO")

            fam_id = rec.scenario_family_id.strip()
            if not fam_id:
                raise ValueError(f"Seed #{idx}: scenario_family_id must be non-empty")

            q_clean = rec.question.strip()
            for field_name, raw_val in (
                ("question", q_clean),
                ("think", rec.think),
                ("answer", rec.answer),
                ("chosen", rec.chosen),
                ("rejected", rec.rejected),
            ):
                if raw_val and _DPO_PREFIX_RE.search(raw_val):
                    raise ValueError(f"Seed '{rec.id or idx}': forbidden '[DPO]' prefix in {field_name}")

            leaked_q, leak_info = is_holdout_leak(q_clean, holdout_items)
            if leaked_q:
                raise ValueError(f"Seed '{rec.id or idx}' question leaks holdout_v2: {leak_info}")

            stype = (rec.seed_type or ("dpo" if rec.rejected else "sft")).strip().lower()
            if stype not in ("sft", "dpo", "both"):
                raise ValueError(f"Seed '{rec.id or idx}': invalid seed_type '{stype}' (expected sft|dpo|both)")
            do_sft = stype in ("sft", "both")
            do_dpo = stype in ("dpo", "both") or bool(rec.rejected) or (synthesize_dpo_from_sft and rec.also_dpo)

            # Build gold answer / symbolic anchor / oracle & distractor docs
            anchor: Optional[Dict[str, Any]] = rec.symbolic_anchor
            oracle_docs: List[RetrievedDoc] = []
            hard_dist_ids: List[str] = list(rec.hard_distractor_ids)
            extra_meta: Dict[str, Any] = {}
            abstain_bundle: Optional[EvidenceBundle] = None

            if rec.is_abstain:
                reason_enum = AbstainReason(rec.abstain_reason or AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW.value)
                abstain_dec = AbstainDecision(
                    should_abstain=True,
                    reason=reason_enum,
                    message_vi=f"Không đủ căn cứ xác thực trong kho dữ liệu vietlaw_v2.db ({reason_enum.value}).",
                )
                abstain_bundle = EvidenceBundle(
                    query=q_clean,
                    mode=mode_enum,
                    corpus_sha256=pool.corpus_sha256,
                    evidence=[],
                    abstain=abstain_dec,
                    missing_citations=list(rec.missing_citations),
                    formatted_context="",
                )
                visible_ans = (rec.answer or rec.chosen or "").strip()
                if not visible_ans:
                    visible_ans = (
                        "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n"
                        "- **Lý do:** Cơ sở dữ liệu pháp luật đại cương hiện tại không chứa căn cứ điều luật được yêu cầu.\n"
                        "- **Nguyên tắc trung thực:** Hệ thống chỉ trả lời dựa trên kho văn bản và giáo trình đã kiểm chứng, không tự suy đoán."
                    )
                full_assistant = visible_ans
                extra_meta = {"is_abstain": True, "abstain_reason": reason_enum.value}

            elif mode_enum == ArchetypeMode.CIVIL_INHERIT:
                visible_ans, hint, anchor, oracle_docs, hard_dist_ids, extra_meta = _compile_civil_inherit(rec, idx, pool)
                dist_docs = pool.pick_hard_distractors(
                    mode=mode_str,
                    oracle_ids=[d.doc_id for d in oracle_docs],
                    requested_ids=hard_dist_ids,
                    has_valid_will=bool(extra_meta["case_state"]["has_valid_will"]),
                    rng=rng,
                    max_distractors=1,
                )
                bundle, used_ora_ids, used_dist_ids = pool.make_compact_raft_bundle(
                    query=q_clean,
                    mode=mode_enum,
                    oracle_docs=oracle_docs,
                    distractor_docs=dist_docs,
                    rng=rng,
                    has_anchor=True,
                    inject_distractors=True,
                )
                ora_objs = [pool.by_id[did] for did in used_ora_ids if did in pool.by_id]
                dist_objs = [pool.by_id[did] for did in used_dist_ids if did in pool.by_id]
                think_txt = _build_true_raft_think(
                    seed_idx=idx,
                    question=q_clean,
                    mode=mode_str,
                    oracle_docs=ora_objs,
                    distractor_docs=dist_objs,
                    seed_think=rec.think,
                    case_hint=hint,
                )
                full_assistant = f"<think>\n{think_txt}\n</think>\n\n{visible_ans}"

            elif mode_enum == ArchetypeMode.CRIMINAL_AGE:
                visible_ans, hint, anchor, oracle_docs, hard_dist_ids, extra_meta = _compile_criminal_age(rec, idx, pool)
                dist_docs = pool.pick_hard_distractors(
                    mode=mode_str,
                    oracle_ids=[d.doc_id for d in oracle_docs],
                    requested_ids=hard_dist_ids,
                    art_417_applied=bool(extra_meta.get("art_417_applied", False)),
                    rng=rng,
                    max_distractors=1,
                )
                bundle, used_ora_ids, used_dist_ids = pool.make_compact_raft_bundle(
                    query=q_clean,
                    mode=mode_enum,
                    oracle_docs=oracle_docs,
                    distractor_docs=dist_docs,
                    rng=rng,
                    has_anchor=True,
                    inject_distractors=True,
                )
                ora_objs = [pool.by_id[did] for did in used_ora_ids if did in pool.by_id]
                dist_objs = [pool.by_id[did] for did in used_dist_ids if did in pool.by_id]
                think_txt = _build_true_raft_think(
                    seed_idx=idx,
                    question=q_clean,
                    mode=mode_str,
                    oracle_docs=ora_objs,
                    distractor_docs=dist_objs,
                    seed_think=rec.think,
                    case_hint=hint,
                )
                full_assistant = f"<think>\n{think_txt}\n</think>\n\n{visible_ans}"

            else:
                raw_ans = (rec.answer or rec.chosen or "").strip()
                if not raw_ans:
                    raise ValueError(f"Seed '{rec.id or idx}' ({mode_str}) missing 'answer'/'chosen'")
                emb_think, visible_ans, balanced = split_think_and_visible(raw_ans)
                if not balanced:
                    raise ValueError(f"Seed '{rec.id or idx}' has unbalanced <think> tags")

                for did in rec.oracle_doc_ids:
                    if (d := pool.get_doc(did)) is None:
                        raise ValueError(f"Seed '{rec.id or idx}' references unknown oracle_doc_id '{did}'")
                    oracle_docs.append(d)
                if not oracle_docs:
                    # Infer oracle docs from citations in answer when omitted
                    parsed_a = parse_legal_query(visible_ans)
                    for cit in parsed_a.citations:
                        for hit in store.exact_article_lookup(cit.law_code, cit.article_number, include_inactive=True):
                            if all(x.doc_id != hit.doc_id for x in oracle_docs):
                                oracle_docs.append(hit)
                                break
                    if not oracle_docs and rec.abstain_reason == "PASS_QUOTED_TEXT":
                        for tid in ("TB_CH03_3.1.1_3.1.2", "TH_TH_CH04_SEC01_QPPL_STRUCTURE"):
                            if (tb := pool.get_doc(tid)) is not None:
                                oracle_docs.append(tb)

                dist_docs = pool.pick_hard_distractors(
                    mode=mode_str,
                    oracle_ids=[d.doc_id for d in oracle_docs],
                    requested_ids=hard_dist_ids,
                    rng=rng,
                    max_distractors=1 if anchor is not None else 2,
                )
                inject_dist = (idx % 6) != 5  # ~83% RAFT distractor injection
                bundle, used_ora_ids, used_dist_ids = pool.make_compact_raft_bundle(
                    query=q_clean,
                    mode=mode_enum,
                    oracle_docs=oracle_docs,
                    distractor_docs=dist_docs,
                    rng=rng,
                    has_anchor=(anchor is not None),
                    inject_distractors=inject_dist,
                )
                if rec.abstain_reason == "PASS_QUOTED_TEXT":
                    bundle.abstain.reason = AbstainReason.PASS_QUOTED_TEXT

                ora_objs = [pool.by_id[did] for did in used_ora_ids if did in pool.by_id]
                dist_objs = [pool.by_id[did] for did in used_dist_ids if did in pool.by_id]
                think_txt = _build_true_raft_think(
                    seed_idx=idx,
                    question=q_clean,
                    mode=mode_str,
                    oracle_docs=ora_objs,
                    distractor_docs=dist_objs,
                    seed_think=(rec.think or emb_think),
                )
                full_assistant = f"<think>\n{think_txt}\n</think>\n\n{visible_ans}"
                extra_meta = {
                    "expected_citations": [d.doc_id for d in oracle_docs],
                    "is_abstain": False,
                }
                if rec.is_vppl is not None:
                    extra_meta["is_vppl"] = rec.is_vppl
                elif mode_str == "VPPL_ELEMENTS":
                    norm_v = normalize_for_search(visible_ans)
                    extra_meta["is_vppl"] = not any(
                        m in norm_v
                        for m in (
                            "khong phai vi pham phap luat",
                            "khong phai la vi pham phap luat",
                            "khong cau thanh vi pham",
                            "khong phai vppl",
                        )
                    )
                if rec.abstain_reason:
                    extra_meta["abstain_reason"] = rec.abstain_reason

            if abstain_bundle is not None:
                bundle = abstain_bundle
                used_ora_ids = []
                used_dist_ids = []

            leaked_a, leak_a_info = is_holdout_leak(full_assistant, holdout_items)
            if leaked_a:
                raise ValueError(f"Seed '{rec.id or idx}' answer leaks holdout_v2: {leak_a_info}")

            prompt_msgs = build_messages(
                query=q_clean,
                mode=mode_enum,
                evidence_bundle=bundle,
                symbolic_anchor=anchor,
            )

            family_entry = family_meta.setdefault(
                fam_id,
                {"mode": mode_str, "has_abstain": False, "has_non_vppl": False, "has_sft": False, "has_dpo": False},
            )
            if do_sft:
                family_entry["has_sft"] = True
            if do_dpo:
                family_entry["has_dpo"] = True
            if rec.is_abstain:
                family_entry["has_abstain"] = True
            if mode_str == "VPPL_ELEMENTS" and extra_meta.get("is_vppl") is False:
                family_entry["has_non_vppl"] = True

            norm_q = normalize_for_search(q_clean)
            base_meta = {
                "source": "compiled_seeds_v21",
                "scenario_family_id": fam_id,
                "corpus_sha256": pool.corpus_sha256,
                "has_distractors": len(used_dist_ids) > 0,
                "oracle_doc_ids": used_ora_ids,
                "distractor_doc_ids": used_dist_ids,
                **extra_meta,
            }

            if do_sft:
                if sft_fam_counter[fam_id] >= max_per_family:
                    raise ValueError(
                        f"SFT scenario_family_id '{fam_id}' exceeds max_per_family={max_per_family}"
                    )
                if norm_q in seen_sft_q:
                    raise ValueError(f"Duplicate SFT normalized question in seeds: {q_clean[:80]}")
                seen_sft_q.add(norm_q)
                sft_fam_counter[fam_id] += 1

                sft_id = rec.id or f"V21_SFT_{mode_str}_{len(compiled_sft) + 1:04d}"
                if sft_id in seen_sft_ids:
                    raise ValueError(f"Duplicate SFT seed id '{sft_id}'")
                seen_sft_ids.add(sft_id)
                sft_msgs = [*prompt_msgs, {"role": "assistant", "content": full_assistant}]
                compiled_sft.append(
                    {
                        "id": sft_id,
                        "mode": mode_str,
                        "scenario_family_id": fam_id,
                        "messages": sft_msgs,
                        "metadata": dict(base_meta),
                    }
                )

            if do_dpo:
                if dpo_fam_counter[fam_id] >= max_per_family:
                    raise ValueError(
                        f"DPO scenario_family_id '{fam_id}' exceeds max_per_family={max_per_family}"
                    )
                if norm_q in seen_dpo_q:
                    raise ValueError(f"Duplicate DPO normalized question in seeds: {q_clean[:80]}")
                seen_dpo_q.add(norm_q)
                dpo_fam_counter[fam_id] += 1

                err_cat = rec.error_category or "INCOMPLETE_CITATIONS"
                if rec.rejected and rec.rejected.strip():
                    rejected_txt = rec.rejected.strip()
                    leaked_r, leak_r_info = is_holdout_leak(rejected_txt, holdout_items)
                    if leaked_r:
                        raise ValueError(f"DPO seed '{rec.id or idx}' rejected leaks holdout_v2: {leak_r_info}")
                    rej_src = rec.rejected_source
                else:
                    rejected_txt = _compile_dynamic_counterfactual_rejected(
                        mode=mode_str,
                        error_category=err_cat,
                        question=q_clean,
                        chosen=full_assistant,
                        case_state=extra_meta.get("case_state"),
                        age_input=extra_meta.get("age_input"),
                        oracle_docs=oracle_docs,
                        distractor_docs=[pool.by_id[d] for d in used_dist_ids if d in pool.by_id],
                    )
                    rej_src = "dynamic_counterfactual"

                dpo_id = (
                    f"{rec.id}_DPO"
                    if (rec.id and do_sft)
                    else (rec.id or f"V21_DPO_{mode_str}_{len(compiled_dpo) + 1:04d}")
                )
                if dpo_id in seen_dpo_ids:
                    raise ValueError(f"Duplicate DPO seed id '{dpo_id}'")
                seen_dpo_ids.add(dpo_id)
                dpo_meta = {
                    **base_meta,
                    "source": "compiled_dpo_v21",
                    "rejected_source": rej_src,
                }
                compiled_dpo.append(
                    {
                        "id": dpo_id,
                        "mode": mode_str,
                        "scenario_family_id": fam_id,
                        "error_category": err_cat,
                        "prompt": prompt_msgs,
                        "chosen": [{"role": "assistant", "content": full_assistant}],
                        "rejected": [{"role": "assistant", "content": rejected_txt}],
                        "metadata": dpo_meta,
                    }
                )

    # Group-disjoint split by scenario_family_id (shared across SFT and DPO)
    split_map = _split_families_stratified(family_meta=family_meta, val_ratio=val_ratio, rng=rng)
    sft_train = [r for r in compiled_sft if split_map[r["scenario_family_id"]] == "train"]
    sft_val = [r for r in compiled_sft if split_map[r["scenario_family_id"]] == "val"]
    dpo_train = [r for r in compiled_dpo if split_map[r["scenario_family_id"]] == "train"]
    dpo_val = [r for r in compiled_dpo if split_map[r["scenario_family_id"]] == "val"]

    rng.shuffle(sft_train)
    rng.shuffle(sft_val)
    rng.shuffle(dpo_train)
    rng.shuffle(dpo_val)

    out_dir.mkdir(parents=True, exist_ok=True)
    for fname, rows in (
        ("train_sft_v2.jsonl", sft_train),
        ("val_sft_v2.jsonl", sft_val),
        ("train_dpo_v2.jsonl", dpo_train),
        ("val_dpo_v2.jsonl", dpo_val),
    ):
        (out_dir / fname).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
            newline="\n",
        )

    manifest = {
        "schema_version": "phase4-v2.1-anti-memorization",
        "seed": seed,
        "val_ratio": val_ratio,
        "max_per_family": max_per_family,
        "seed_files": [str(p) for p in resolved_files],
        "sft": {
            "train_count": len(sft_train),
            "val_count": len(sft_val),
            "total_count": len(compiled_sft),
            "unique_families": len({r["scenario_family_id"] for r in compiled_sft}),
            "modes": dict(Counter(r["mode"] for r in compiled_sft)),
        },
        "dpo": {
            "train_count": len(dpo_train),
            "val_count": len(dpo_val),
            "total_count": len(compiled_dpo),
            "unique_families": len({r["scenario_family_id"] for r in compiled_dpo}),
            "modes": dict(Counter(r["mode"] for r in compiled_dpo)),
            "error_categories": dict(Counter(r["error_category"] for r in compiled_dpo)),
            "rejected_sources": dict(Counter(r["metadata"].get("rejected_source", "") for r in compiled_dpo)),
        },
    }
    (out_dir / "dataset_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    result: Dict[str, Any] = {"manifest": manifest, "out_dir": str(out_dir)}
    if run_audit:
        audit_rep = audit_datasets_v21(
            sft_train_path=out_dir / "train_sft_v2.jsonl",
            sft_val_path=out_dir / "val_sft_v2.jsonl",
            dpo_train_path=out_dir / "train_dpo_v2.jsonl",
            dpo_val_path=out_dir / "val_dpo_v2.jsonl",
            db_path=db_path,
            holdout_path=holdout_path,
            sha_path=sha_path,
            max_samples_per_family=max_per_family,
        )
        (out_dir / "audit_report.json").write_text(
            json.dumps(audit_rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        result["audit"] = audit_rep

        if package_zip:
            if not audit_rep["passed"]:
                raise RuntimeError(
                    "8-Gate v2.1 audit failed; refusing to package Kaggle zip.\n"
                    + json.dumps(audit_rep["error_samples"], ensure_ascii=False, indent=2)
                )
            scripts = [
                p
                for p in (
                    _TRAINING_DIR / "train_raft_sft_v2.py",
                    _TRAINING_DIR / "train_dpo_v2.py",
                    _TRAINING_DIR / "export_gguf_awq_v2.py",
                )
                if p.exists()
            ]
            result["kaggle_package"] = package_kaggle_dataset(
                artifacts_dir=out_dir,
                output_zip_path=out_dir / DEFAULT_KAGGLE_V21_ZIP_NAME,
                training_scripts=scripts,
            )

    return result


# ---------------------------------------------------------------------------
# Phase 4 v2.2 Post-Training Compiler (Task A SLOT_EXTRACT + Task B Full-Oracle RAFT)
# ---------------------------------------------------------------------------

_V21_TEMPLATE_THINK_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"Chọn\s+Oracle\b", flags=re.IGNORECASE),
    re.compile(r"(?:^|\n)\s*-\s*Chốt\s*:", flags=re.IGNORECASE),
    re.compile(r"Loại\s+trừ\s+nhiễu\b[^\n]*vì\s+không\s+khớp\s+dữ\s+kiện", flags=re.IGNORECASE),
    re.compile(r"(?:^|\n)\s*-\s*Kết\s+quả\s+neo\s*:", flags=re.IGNORECASE),
    re.compile(
        r"(?:^|\n)\s*-\s*(?:Xét\s+vụ\s+việc|Phân\s+tích|Đối\s+chiếu\s+ngữ\s+cảnh\s+cho|"
        r"Bóc\s+tách\s+dữ\s+kiện|Thẩm\s+định\s+căn\s+cứ)\s+'[^']+'\s*(?:\([^)]+\))?\s*:",
        flags=re.IGNORECASE,
    ),
)

_ANCHOR_CORRECTION_CUES: Tuple[str, ...] = (
    "thieu",
    "bo sot",
    "chua du",
    "khong day du",
    "khong khop",
    "chua tinh",
    "chua ghi nhan",
    "chua cap nhat",
    "chua ap dung",
    "bo sung",
    "dieu chinh",
    "sua lai",
    "tinh lai",
    "khac phuc",
    "hieu chinh",
    "sai lech",
    "partial",
)

_CLAUSE_ID_RE = re.compile(r"^([A-Z0-9]+)_D(\d+)(?:_K(\d+)(?:_P([a-z0-9]+))?)?$")
_ARTICLE_ID_RE = re.compile(r"^([A-Z0-9]+)_D(\d+)$")

_EXTRA_2026_LAW_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:nghi\s+dinh|nd)\s*(?:so\s*)?282(?:\s*/\s*2025|\s+2025)?\b"), "ND2822025"),
    (re.compile(r"\b282\s*/\s*2025\s*/\s*nd\s*-?\s*cp\b"), "ND2822025"),
    (re.compile(r"\b(?:nghi\s+dinh|nd)\s*(?:so\s*)?168(?:\s*/\s*2024|\s+2024)?\b|\b168\s*/\s*2024\s*/\s*nd\s*-?\s*cp\b"), "ND1682024"),
    (re.compile(r"\b(?:vbqppl|ban\s+hanh\s+van\s+ban\s+quy\s+pham\s+phap\s+luat)\s*(?:nam\s*)?2025\b"), "VBQPPL2025"),
    (re.compile(r"\b(?:64|87)\s*/\s*2025\s*/\s*qh15\b"), "VBQPPL2025"),
    (re.compile(r"\b(?:luat\s+)?dat\s+dai\s*(?:nam\s*)?2024\b|\bldd\s*2024\b|\b31\s*/\s*2024\s*/\s*qh15\b"), "LDD2024"),
    (re.compile(r"\b(?:luat\s+trat\s+tu\s+an\s+toan\s+giao\s+thong|ttatgtdb|36\s*/\s*2024\s*/\s*qh15)\b"), "TTATGTDB2024"),
    (re.compile(r"\b(?:to\s+chuc\s+toa\s+an|tctand|34\s*/\s*2024\s*/\s*qh15|81\s*/\s*2025\s*/\s*qh15)\b"), "TCTAND2024"),
)


def _count_text_bpe_tokens(text: str) -> int:
    tok = _get_cached_qwen_tokenizer()
    if tok is not None:
        return len(tok.encode(text or "").ids)
    if not text:
        return 0
    return max(1, int(math.ceil(len(text) / 2.70)))


def _doc_id_mentioned_in_text_v22(
    doc_id: str,
    norm_text: str,
    raw_text_low: str,
    *,
    is_distractor: bool = False,
) -> bool:
    """Check doc/clause citation in `<think>` supporting clause IDs and 2026 law codes."""
    if _doc_id_mentioned_in_text(doc_id, norm_text, raw_text_low, is_distractor=is_distractor):
        return True
    m_cls = _CLAUSE_ID_RE.match(doc_id)
    if not m_cls:
        return False
    law_code, art_num = m_cls.group(1), m_cls.group(2)
    parent_id = f"{law_code}_D{art_num}"
    if parent_id != doc_id and _doc_id_mentioned_in_text(
        parent_id, norm_text, raw_text_low, is_distractor=is_distractor
    ):
        return True
    folded = strip_vietnamese_diacritics(normalize_nfc(raw_text_low or "")).lower() or norm_text
    if not re.search(rf"\b(?:dieu\s+{art_num}|d{art_num})\b", folded):
        return False
    for pat, code in _EXTRA_2026_LAW_PATTERNS:
        if code == law_code and pat.search(norm_text):
            return True
    return False


def _resolve_citation_law_code_v22(visible_text: str, cit: CitationRef) -> Optional[str]:
    """Refine `parse_legal_query` citation law code for 2024/2025 laws."""
    raw_match = (cit.raw_match or "").strip()
    folded_full = normalize_for_search(visible_text)
    if raw_match:
        idx = visible_text.lower().find(raw_match.lower())
        if idx != -1:
            win = visible_text[max(0, idx - 60) : min(len(visible_text), idx + len(raw_match) + 95)]
            win_norm = normalize_for_search(win)
            for pat, code in _EXTRA_2026_LAW_PATTERNS:
                if pat.search(win_norm):
                    if (
                        cit.law_code is None
                        or (cit.law_code == "VBQPPL2015" and code == "VBQPPL2025")
                        or (cit.law_code == "LDD2013" and code == "LDD2024")
                        or (cit.law_code == "ND1442021" and code == "ND2822025")
                    ):
                        return code
    if cit.law_code == "VBQPPL2015" and re.search(r"\b(?:vbqppl|ban\s+hanh\s+van\s+ban\s+quy\s+pham\s+phap\s+luat)\s*(?:nam\s*)?2025\b", folded_full):
        return "VBQPPL2025"
    if cit.law_code == "LDD2013" and re.search(r"\b(?:luat\s+)?dat\s+dai\s*(?:nam\s*)?2024\b|\bldd\s*2024\b", folded_full):
        return "LDD2024"
    if cit.law_code == "ND1442021" and re.search(r"\b(?:nghi\s+dinh|nd)\s*(?:so\s*)?282(?:\s*/\s*2025|\s+2025)?\b", folded_full):
        return "ND2822025"
    if cit.law_code is None:
        matched_2026 = [code for pat, code in _EXTRA_2026_LAW_PATTERNS if pat.search(folded_full)]
        unique_2026 = list(dict.fromkeys(matched_2026))
        if len(unique_2026) == 1:
            return unique_2026[0]
    return cit.law_code


class CorpusPoolV22:
    """Read-only corpus helper for v2.2 Clause-Level & Full-Article RAFT (0% `_compact_text`)."""

    def __init__(self, store: CorpusStore) -> None:
        self.store = store
        self.corpus_sha256 = store.corpus_sha256
        self.all_docs: List[RetrievedDoc] = store.get_all_corpus_docs_ordered()
        self.by_id: Dict[str, RetrievedDoc] = {d.doc_id: d for d in self.all_docs}
        self.all_clauses: List[ArticleClause] = store.get_all_clauses()
        self.clauses_by_id: Dict[str, ArticleClause] = {c.clause_id: c for c in self.all_clauses}
        self.clauses_by_article: Dict[str, List[ArticleClause]] = defaultdict(list)
        for cl in self.all_clauses:
            self.clauses_by_article[cl.article_id].append(cl)
        self.active_articles: List[RetrievedDoc] = [
            d for d in self.all_docs if d.doc_type == "article" and d.is_active
        ]

    def get_doc(self, doc_id: str) -> Optional[RetrievedDoc]:
        d = self.by_id.get(doc_id)
        if d is None:
            d = self.store.get_doc_by_id(doc_id)
        return d.model_copy() if d is not None else None

    def get_clause(self, clause_id: str) -> Optional[ArticleClause]:
        cl = self.clauses_by_id.get(clause_id)
        return cl if cl is not None else self.store.get_clause_by_id(clause_id)

    def get_clauses_for_article(self, article_id: str) -> List[ArticleClause]:
        cached = self.clauses_by_article.get(article_id)
        return list(cached) if cached is not None else self.store.get_clauses_for_article(article_id)

    def parent_article_id(self, item_id: str) -> str:
        if item_id in self.clauses_by_id:
            return self.clauses_by_id[item_id].article_id
        return item_id

    def resolve_item_docs(
        self,
        item_ids: Sequence[str],
        *,
        exact_match: bool,
        allow_inactive: bool = False,
        role_label: str = "oracle",
    ) -> Tuple[List[RetrievedDoc], List[str]]:
        """Resolve full articles, textbook chunks, and clause IDs (grouped cleanly under parent header)."""
        dedup_ids: List[str] = []
        seen_ids: Set[str] = set()
        for raw_id in item_ids:
            did = str(raw_id or "").strip()
            if did and did not in seen_ids:
                dedup_ids.append(did)
                seen_ids.add(did)

        full_article_ids: Set[str] = set()
        clauses_for_parent: Dict[str, List[ArticleClause]] = defaultdict(list)
        ordered_keys: List[Tuple[str, str]] = []  # ("doc", doc_id) | ("clause_grp", article_id)
        seen_keys: Set[Tuple[str, str]] = set()

        for did in dedup_ids:
            if did in self.by_id:
                doc = self.by_id[did]
                if doc.doc_type == "article" and not doc.is_active and not allow_inactive:
                    raise ValueError(f"Inactive {role_label} article '{did}' is disallowed")
                if doc.doc_type == "article":
                    full_article_ids.add(did)
                key = ("doc", did)
                if key not in seen_keys:
                    ordered_keys.append(key)
                    seen_keys.add(key)
            elif did in self.clauses_by_id:
                cl = self.clauses_by_id[did]
                parent = self.by_id.get(cl.article_id)
                if parent is None:
                    raise ValueError(f"{role_label} clause '{did}' missing parent article '{cl.article_id}'")
                if not parent.is_active and not allow_inactive:
                    raise ValueError(f"Inactive {role_label} clause '{did}' (parent '{cl.article_id}') is disallowed")
                clauses_for_parent[cl.article_id].append(cl)
                key = ("clause_grp", cl.article_id)
                if key not in seen_keys:
                    ordered_keys.append(key)
                    seen_keys.add(key)
            else:
                raise ValueError(f"Unknown {role_label} doc/clause id '{did}'")

        resolved_docs: List[RetrievedDoc] = []
        for kind, target_id in ordered_keys:
            if kind == "doc":
                doc = self.by_id[target_id].model_copy(update={"exact_match": exact_match})
                resolved_docs.append(doc)
            else:
                if target_id in full_article_ids:
                    continue
                parent = self.by_id[target_id]
                grp_clauses = sorted(
                    clauses_for_parent[target_id],
                    key=lambda c: (c.clause_number, c.clause_id),
                )
                combined_content = "\n".join(c.content for c in grp_clauses)
                resolved_docs.append(
                    parent.model_copy(update={"exact_match": exact_match, "content": combined_content})
                )

        return resolved_docs, dedup_ids

    def pick_hard_distractors(
        self,
        *,
        mode: str,
        oracle_ids: Sequence[str],
        cited_article_ids: Sequence[str],
        requested_ids: Sequence[str],
        has_valid_will: bool = True,
        art_417_applied: bool = True,
        rng: random.Random,
        max_distractors: int = 2,
    ) -> Tuple[List[RetrievedDoc], List[str]]:
        """Select 1-2 intact hard distractors non-overlapping with oracles/cited articles."""
        forbidden: Set[str] = set(oracle_ids) | set(cited_article_ids)
        for oid in oracle_ids:
            forbidden.add(self.parent_article_id(oid))

        picked_ids: List[str] = []
        seen_parents: Set[str] = set(forbidden)

        def _can_pick(did: str, *, allow_textbook: bool = True) -> bool:
            if did in seen_parents:
                return False
            if did in self.by_id:
                d = self.by_id[did]
                if d.doc_type == "article":
                    return d.is_active
                return allow_textbook
            if did in self.clauses_by_id:
                cl = self.clauses_by_id[did]
                if cl.article_id in seen_parents:
                    return False
                parent = self.by_id.get(cl.article_id)
                return bool(parent is not None and parent.is_active)
            return False

        for did in requested_ids:
            if len(picked_ids) >= max_distractors:
                break
            if _can_pick(did):
                picked_ids.append(did)
                seen_parents.add(did)
                seen_parents.add(self.parent_article_id(did))

        if len(picked_ids) < max_distractors:
            preferred = list(_MODE_DEFAULT_DISTRACTORS_V22.get(mode, ()))
            if mode == "CIVIL_INHERIT" and not has_valid_will and "BLDS2015_D644" in self.by_id:
                preferred = ["BLDS2015_D644", "BLDS2015_D659", *preferred]
            if mode == "CRIMINAL_AGE" and not art_417_applied and "BLTTHS2015_D417" in self.by_id:
                preferred = ["BLTTHS2015_D417", *preferred]
            for did in preferred:
                if len(picked_ids) >= max_distractors:
                    break
                if _can_pick(did):
                    picked_ids.append(did)
                    seen_parents.add(did)
                    seen_parents.add(self.parent_article_id(did))

        if len(picked_ids) < max_distractors:
            fallback_pool = [d for d in self.active_articles if d.doc_id not in seen_parents]
            if fallback_pool:
                rng.shuffle(fallback_pool)
                for d in fallback_pool:
                    if len(picked_ids) >= max_distractors:
                        break
                    if d.doc_id not in seen_parents:
                        picked_ids.append(d.doc_id)
                        seen_parents.add(d.doc_id)

        if not picked_ids:
            return [], []
        dist_docs, used_dist_ids = self.resolve_item_docs(
            picked_ids, exact_match=False, allow_inactive=False, role_label="distractor"
        )
        return dist_docs, used_dist_ids

    def make_full_raft_bundle(
        self,
        *,
        query: str,
        mode: ArchetypeMode,
        oracle_docs: Sequence[RetrievedDoc],
        distractor_docs: Sequence[RetrievedDoc],
        rng: random.Random,
        abstain_reason_override: Optional[AbstainReason] = None,
    ) -> EvidenceBundle:
        """Assemble verbatim RAFT EvidenceBundle (0% `_compact_text`, shuffled doc order)."""
        combined = [d.model_copy() for d in oracle_docs] + [d.model_copy() for d in distractor_docs]
        rng.shuffle(combined)
        ctx = RAGPipelineV2._format_context(combined)
        reason = abstain_reason_override or (
            AbstainReason.PASS_EXACT if any(d.exact_match and d.doc_type == "article" for d in combined) else AbstainReason.PASS_EVIDENCE
        )
        return EvidenceBundle(
            query=query,
            mode=mode,
            corpus_sha256=self.corpus_sha256,
            evidence=combined,
            abstain=AbstainDecision(
                should_abstain=False,
                reason=reason,
                top_rerank_score=0.92,
                top_dense_score=0.85,
                has_exact_hit=any(d.exact_match for d in combined),
                message_vi="Đạt ngưỡng bằng chứng xác thực.",
            ),
            missing_citations=[],
            formatted_context=ctx,
        )


def _merge_criminal_age_input(rec: RawSeedRecord) -> Tuple[CriminalAgeInput, bool]:
    """Validate `CriminalAgeInput` from `rec.age_input` merged with top-level birth/date hints."""
    if not isinstance(rec.age_input, dict):
        raise ValueError("CRIMINAL_AGE missing 'age_input'")
    raw = dict(rec.age_input)
    for key in ("offense_date", "birth_year", "birth_month", "birth_day", "birth_quarter", "birth_half"):
        val = getattr(rec, key, None)
        if val is not None and raw.get(key) is None:
            raw[key] = val
    if rec.forensic_age_range is not None:
        if raw.get("forensic_age_min") is None:
            raw["forensic_age_min"] = rec.forensic_age_range[0]
        if raw.get("forensic_age_max") is None:
            raw["forensic_age_max"] = rec.forensic_age_range[1]
    inp = CriminalAgeInput.model_validate(raw)
    art_417_applied = bool(rec.art_417_applied)
    if inp.forensic_age_min is not None:
        art_417_applied = True
    elif inp.birth_year is not None and (inp.birth_day is None or inp.birth_month is None):
        art_417_applied = True
    return inp, art_417_applied


def _build_verified_inherit_anchor(state: InheritanceCaseState, res: Any) -> Dict[str, Any]:
    """Build verified `CIVIL_INHERIT` symbolic anchor matching `symbolic_bridge.py` (no reasoning_summary)."""
    arithmetic_steps = [
        (
            "Bước 4 (Kỷ phần bắt buộc): Không phát sinh kỷ phần bắt buộc (chia thuần theo pháp luật)."
            if (not state.has_valid_will and step.startswith("Bước 4"))
            else step
        )
        for step in res.steps
    ]
    return {
        "mode": "CIVIL_INHERIT",
        "status": "VERIFIED",
        "verdict": (
            f"Di sản ròng: {res.net_estate_vnd:,} đ | "
            f"Bảo toàn di sản: {'ĐẠT' if res.conservation_verified else 'KIỂM TRA LẠI'}"
        ),
        "arithmetic_steps": arithmetic_steps,
        "structured_table": [
            {
                "heir_name": a.heir_name,
                "relation": a.relation.value,
                "exact_fraction": a.exact_fraction,
                "amount_vnd": a.amount_vnd,
                "forced_heir_644_topup_vnd": a.forced_heir_644_topup_vnd,
            }
            for a in res.allocations
        ],
        "citations": res.citations or ["Điều 612 BLDS 2015", "Điều 615 BLDS 2015", "Điều 651 BLDS 2015"],
    }


def _build_verified_age_anchor(res: Any) -> Dict[str, Any]:
    """Build verified `CRIMINAL_AGE` symbolic anchor without `reasoning_summary`."""
    verdict_txt = (
        "PHẢI chịu trách nhiệm hình sự"
        if res.liable_for_criminal_responsibility
        else "KHÔNG phải chịu trách nhiệm hình sự"
    )
    return {
        "mode": "CRIMINAL_AGE",
        "status": "VERIFIED",
        "subject_name": res.subject_name,
        "age_years": res.age_years,
        "verdict": verdict_txt,
        "liable_for_criminal_responsibility": res.liable_for_criminal_responsibility,
        "severity_resolved": res.severity_resolved.value,
        "in_art_12_clause_2_catalog": res.in_art_12_clause_2_catalog,
        "art_417_applied": res.art_417_applied,
        "applicable_articles": res.applicable_articles,
        "structured_table": [
            {
                "subject_name": res.subject_name,
                "age_years": res.age_years,
                "severity_resolved": res.severity_resolved.value,
                "in_art_12_clause_2_catalog": res.in_art_12_clause_2_catalog,
                "art_417_applied": res.art_417_applied,
                "liable_for_criminal_responsibility": res.liable_for_criminal_responsibility,
            }
        ],
        "citations": res.applicable_articles,
    }


def _build_v22_anchor_and_verify_think(
    *,
    rec: RawSeedRecord,
    mode_enum: ArchetypeMode,
    gold_inherit_state: Optional[InheritanceCaseState],
    gold_inherit_res: Optional[Any],
    gold_age_res: Optional[Any],
    think_txt: str,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Build clean or adversarially perturbed `SYMBOLIC_ANCHOR` (zero `reasoning_summary`) and verify `<think>`."""
    pert = rec.anchor_perturbation
    norm_think = normalize_for_search(think_txt)

    def _assert_think_corrects(required_tokens: Sequence[str] = ()) -> None:
        if not any(cue in norm_think for cue in _ANCHOR_CORRECTION_CUES):
            raise ValueError(
                f"Adversarial anchor ({pert}) requires <think> to catch & correct the incomplete anchor"
            )
        if required_tokens and not any(tok in norm_think for tok in required_tokens):
            raise ValueError(
                f"Adversarial anchor ({pert}) <think> must explicitly identify omitted fact {list(required_tokens)}"
            )

    if mode_enum == ArchetypeMode.CIVIL_INHERIT:
        if pert == "OMITTED_ART417":
            raise ValueError("OMITTED_ART417 perturbation is invalid for CIVIL_INHERIT")
        assert gold_inherit_state is not None and gold_inherit_res is not None
        if pert is None:
            if rec.symbolic_anchor is not None:
                anchor = {k: v for k, v in rec.symbolic_anchor.items() if k != "reasoning_summary"}
                anchor.setdefault("status", "VERIFIED")
                return anchor, str(anchor["status"]).upper()
            return _build_verified_inherit_anchor(gold_inherit_state, gold_inherit_res), "VERIFIED"

        if rec.symbolic_anchor is not None and str(rec.symbolic_anchor.get("status", "")).upper() == "PARTIAL_EXTRACTION":
            anchor = {k: v for k, v in rec.symbolic_anchor.items() if k != "reasoning_summary"}
            anchor["status"] = "PARTIAL_EXTRACTION"
            _assert_think_corrects()
            return anchor, "PARTIAL_EXTRACTION"

        # Perturb CIVIL_INHERIT anchor (omit an heir or secondary asset while preserving gold verification)
        partial_data = gold_inherit_state.model_dump()
        omitted_tokens: List[str] = []
        heirs_list = list(partial_data.get("heirs") or [])
        if len(heirs_list) >= 2:
            drop_idx = next(
                (i for i in range(len(heirs_list) - 1, -1, -1) if heirs_list[i].get("relation") != "SPOUSE"),
                len(heirs_list) - 1,
            )
            dropped = heirs_list.pop(drop_idx)
            omitted_name = str(dropped.get("name", ""))
            omitted_tokens = [
                tok
                for tok in extract_word_tokens(normalize_for_search(omitted_name), drop_stopwords=True)
                if len(tok) >= 2 and not tok.isdigit()
            ]
            partial_data["heirs"] = heirs_list
        elif len(heirs_list) == 1:
            dropped = heirs_list.pop(0)
            omitted_name = str(dropped.get("name", ""))
            omitted_tokens = [
                tok
                for tok in extract_word_tokens(normalize_for_search(omitted_name), drop_stopwords=True)
                if len(tok) >= 2 and not tok.isdigit()
            ]
            partial_data["heirs"] = []
        elif partial_data.get("tai_san_rieng_vnd", 0) > 0:
            partial_data["tai_san_rieng_vnd"] = 0
        elif partial_data.get("chi_phi_mai_tang_vnd", 0) > 0:
            partial_data["chi_phi_mai_tang_vnd"] = 0

        partial_state = InheritanceCaseState.model_validate(partial_data)
        partial_res = solve_inheritance(partial_state)
        anchor = _build_verified_inherit_anchor(partial_state, partial_res)
        anchor["status"] = "PARTIAL_EXTRACTION"
        anchor["note"] = "Trích xuất một phần; đối chiếu lại đề bài và [CĂN CỨ PHÁP LÝ] để bổ sung dữ kiện thiếu."
        _assert_think_corrects(omitted_tokens)
        return anchor, "PARTIAL_EXTRACTION"

    if mode_enum == ArchetypeMode.CRIMINAL_AGE:
        if pert == "MISSING_HEIR":
            raise ValueError("MISSING_HEIR perturbation is invalid for CRIMINAL_AGE")
        assert gold_age_res is not None
        if pert is None:
            if rec.symbolic_anchor is not None:
                anchor = {k: v for k, v in rec.symbolic_anchor.items() if k != "reasoning_summary"}
                anchor.setdefault("status", "VERIFIED")
                return anchor, str(anchor["status"]).upper()
            return _build_verified_age_anchor(gold_age_res), "VERIFIED"

        if pert == "OMITTED_ART417" and not gold_age_res.art_417_applied:
            raise ValueError("OMITTED_ART417 requires an active Art. 417 CRIMINAL_AGE case")

        anchor = _build_verified_age_anchor(gold_age_res)
        anchor["status"] = "PARTIAL_EXTRACTION"
        if pert == "OMITTED_ART417" or gold_age_res.art_417_applied:
            anchor["art_417_applied"] = False
            anchor["age_years"] = None
            anchor["verdict"] = "CHƯA ÁP DỤNG QUY TẮC TUỔI CÓ LỢI — CẦN ĐỐI CHIẾU ĐỀ BÀI"
            anchor["applicable_articles"] = [a for a in anchor["applicable_articles"] if "417" not in a]
            anchor["citations"] = [a for a in anchor["citations"] if "417" not in a]
            anchor["structured_table"] = [
                {
                    "subject_name": gold_age_res.subject_name,
                    "age_years": None,
                    "severity_resolved": gold_age_res.severity_resolved.value,
                    "in_art_12_clause_2_catalog": gold_age_res.in_art_12_clause_2_catalog,
                    "art_417_applied": False,
                }
            ]
            _assert_think_corrects(["417"])
        else:
            anchor["severity_resolved"] = None
            anchor["in_art_12_clause_2_catalog"] = None
            anchor["verdict"] = "CHƯA ĐẦY ĐỦ DỮ KIỆN PHÂN LOẠI — CẦN ĐỐI CHIẾU CĂN CỨ"
            anchor["structured_table"] = [
                {
                    "subject_name": gold_age_res.subject_name,
                    "age_years": gold_age_res.age_years,
                }
            ]
            _assert_think_corrects()
        return anchor, "PARTIAL_EXTRACTION"

    if rec.symbolic_anchor is not None:
        anchor = {k: v for k, v in rec.symbolic_anchor.items() if k != "reasoning_summary"}
        if pert is not None:
            anchor["status"] = "PARTIAL_EXTRACTION"
            _assert_think_corrects()
        else:
            anchor.setdefault("status", "VERIFIED")
        return anchor, str(anchor["status"]).upper()

    if pert is not None:
        raise ValueError(f"anchor_perturbation '{pert}' requires an anchored Task B mode")
    return None, None


def _check_dpo_rejected_v22(
    *,
    rejected_raw: str,
    chosen_text: str,
    user_text: str,
    task_type: str,
    is_abstain: bool,
    case_state: Optional[Dict[str, Any]],
    rejected_source: str,
    rollout_provenance: Optional[Dict[str, Any]],
    seen_rejected: Dict[str, str],
    seed_id: str,
) -> str:
    """Validate v2.2 DPO rejected response: symmetry, token ratio [0.75, 1.30], hygiene, honest provenance."""
    rej_clean = normalize_nfc(rejected_raw or "")
    if not rej_clean:
        raise ValueError("DPO seed missing 'rejected' response")
    if _DPO_PREFIX_RE.search(rej_clean):
        raise ValueError("Forbidden '[DPO]' prefix in DPO rejected")
    if _EMOJI_RE.search(rej_clean):
        raise ValueError("Decorative emoji detected in DPO rejected")
    if rej_clean == chosen_text.strip():
        raise ValueError("DPO chosen == rejected")

    rej_think, rej_vis, rej_balanced = split_think_and_visible(rej_clean)
    if not rej_balanced:
        raise ValueError("DPO rejected has unbalanced <think> tags")

    if task_type == "SLOT_EXTRACT":
        if "<think>" in rej_clean or "</think>" in rej_clean:
            raise ValueError("Task A DPO rejected must contain ZERO <think> tags")
    elif not is_abstain:
        if not rej_think or not rej_vis:
            raise ValueError(
                "Task B non-abstain DPO rejected must contain both natural <think> and visible answer (0 asymmetry)"
            )

    chosen_think, _, _ = split_think_and_visible(chosen_text)
    if bool(chosen_think) != bool(rej_think):
        raise ValueError("DPO <think> symmetry violated (has_think(chosen) != has_think(rejected))")

    # Token length ratio check [0.75, 1.30]
    chosen_tok = max(1, _count_text_bpe_tokens(chosen_text))
    rej_tok = max(1, _count_text_bpe_tokens(rej_clean))
    ratio = rej_tok / chosen_tok
    if ratio < 0.75 or ratio > 1.30:
        raise ValueError(f"DPO rejected/chosen token ratio {ratio:.3f} outside [0.75, 1.30]")

    # Anti-shortcut & dynamic grounding checks matching Gate 7
    ctx_pool = f"{user_text} {chosen_text} {json.dumps(case_state or {}, ensure_ascii=False)}"
    ctx_digits = re.sub(r"[.,]", "", ctx_pool)
    for static_amt in _STATIC_DPO_SHORTCUT_AMOUNTS:
        amt_digits = re.sub(r"[.,]", "", static_amt)
        if static_amt in rej_clean and static_amt not in ctx_pool and amt_digits not in ctx_digits:
            raise ValueError(f"DPO rejected contains static shortcut amount '{static_amt}'")

    user_tokens = {
        normalize_for_search(tok)
        for tok in extract_word_tokens(user_text, drop_stopwords=True)
        if len(normalize_for_search(tok)) >= 3
    }
    rej_tokens = {
        normalize_for_search(tok)
        for tok in extract_word_tokens(rej_clean, drop_stopwords=True)
        if len(normalize_for_search(tok)) >= 3
    }
    overlap = len(user_tokens & rej_tokens)
    min_req = 1 if len(user_tokens) < 6 else 2
    if overlap < min_req:
        raise ValueError(f"DPO rejected lacks dynamic prompt entity grounding (overlap={overlap} < {min_req})")

    norm_rej = normalize_for_search(rej_clean)
    if norm_rej in seen_rejected:
        raise ValueError(f"Duplicate DPO rejected matches '{seen_rejected[norm_rej]}'")
    seen_rejected[norm_rej] = seed_id

    if rejected_source == "on_policy_c3b":
        prov = rollout_provenance if isinstance(rollout_provenance, dict) else {}
        if not str(prov.get("adapter_sha256") or "").strip() or int(prov.get("n_rollouts") or 0) < 2:
            raise ValueError(
                "rejected_source='on_policy_c3b' requires rollout_provenance with adapter_sha256 and n_rollouts >= 2"
            )
    return rej_clean


def _split_families_stratified_v22(
    *,
    family_meta: Dict[str, Dict[str, Any]],
    val_ratio: float,
    rng: random.Random,
) -> Dict[str, str]:
    """Run group-disjoint Train/Val split within one stage (SFT OR DPO independently)."""
    if not family_meta:
        return {}
    fams = sorted(family_meta.keys())
    if len(fams) == 1:
        return {fams[0]: "train"}

    split_map: Dict[str, str] = {}
    by_stratum: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for fid in fams:
        info = family_meta[fid]
        by_stratum[(str(info["task_type"]), str(info["mode"]))].append(fid)

    for _, group_fams in sorted(by_stratum.items()):
        shuffled = list(group_fams)
        rng.shuffle(shuffled)
        if len(shuffled) <= 1:
            split_map[shuffled[0]] = "train"
            continue
        n_val = max(1, int(round(len(shuffled) * val_ratio)))
        if n_val >= len(shuffled):
            n_val = len(shuffled) - 1
        val_chosen: List[str] = []
        for flag in ("has_abstain", "has_non_vppl", "has_partial_anchor"):
            flagged = [f for f in shuffled if family_meta[f].get(flag) and f not in val_chosen]
            if len([f for f in shuffled if family_meta[f].get(flag)]) >= 2 and len(val_chosen) < n_val and flagged:
                val_chosen.append(flagged[0])
        for f in shuffled:
            if len(val_chosen) >= n_val:
                break
            if f not in val_chosen:
                val_chosen.append(f)
        val_set = set(val_chosen)
        for f in shuffled:
            split_map[f] = "val" if f in val_set else "train"

    # Guarantee non-empty val and special-trait coverage when >= 2 families exist
    if not any(v == "val" for v in split_map.values()):
        pick = rng.choice(fams)
        split_map[pick] = "val"
    for flag in ("has_slot_extract", "has_abstain", "has_non_vppl", "has_partial_anchor"):
        trait_fams = [f for f in fams if family_meta[f].get(flag)]
        if len(trait_fams) >= 2 and not any(split_map[f] == "val" for f in trait_fams):
            split_map[trait_fams[0]] = "val"

    # Guarantee train stays non-empty if all families accidentally landed in val
    if not any(v == "train" for v in split_map.values()):
        split_map[fams[-1]] = "train"
    return split_map


def _finalize_stage_row_v22(
    *,
    stype: str,
    seed_id: str,
    mode_str: str,
    fam_id: str,
    q_clean: str,
    prompt_msgs: List[Dict[str, str]],
    full_assistant: str,
    meta: Dict[str, Any],
    trait_info: Dict[str, Any],
    task_type: str,
    is_abstain: bool,
    rec: RawSeedRecord,
    holdout_items: Sequence[Dict[str, Any]],
    max_seq_len: int,
    seen_dpo_rejected: Dict[str, str],
    case_state: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """Build validated SFT or DPO row for v2.2 with symmetric token & leak checks."""
    if stype == "sft":
        sft_toks, _ = estimate_chatml_token_count([*prompt_msgs, {"role": "assistant", "content": full_assistant}])
        if sft_toks > max_seq_len:
            raise ValueError(f"Seed '{seed_id}': SFT tokens {sft_toks} > {max_seq_len}")
        return (
            stype,
            {
                "id": seed_id,
                "mode": mode_str,
                "scenario_family_id": fam_id,
                "messages": [*prompt_msgs, {"role": "assistant", "content": full_assistant}],
                "metadata": meta,
            },
            trait_info,
        )

    p_toks, _ = estimate_chatml_token_count(prompt_msgs)
    if p_toks > 2048:
        raise ValueError(f"Seed '{seed_id}': DPO prompt tokens {p_toks} > 2048")

    rej_clean = _check_dpo_rejected_v22(
        rejected_raw=rec.rejected or "",
        chosen_text=full_assistant,
        user_text=q_clean,
        task_type=task_type,
        is_abstain=is_abstain,
        case_state=case_state,
        rejected_source=rec.rejected_source,
        rollout_provenance=rec.rollout_provenance,
        seen_rejected=seen_dpo_rejected,
        seed_id=seed_id,
    )
    leaked_r, leak_r_info = is_holdout_leak(rej_clean, holdout_items)
    if leaked_r:
        raise ValueError(f"Seed '{seed_id}' DPO rejected leaks holdout_v2: {leak_r_info}")
    r_seq_toks, _ = estimate_chatml_token_count([*prompt_msgs, {"role": "assistant", "content": rej_clean}])
    if r_seq_toks > max_seq_len:
        raise ValueError(f"Seed '{seed_id}': DPO rejected sequence tokens {r_seq_toks} > {max_seq_len}")

    meta["rejected_source"] = rec.rejected_source
    if rec.rollout_provenance is not None:
        meta["rollout_provenance"] = dict(rec.rollout_provenance)
    default_err = "SLOT_EXTRACTION_ERROR" if task_type == "SLOT_EXTRACT" else "INCOMPLETE_CITATIONS"
    return (
        stype,
        {
            "id": seed_id,
            "mode": mode_str,
            "scenario_family_id": fam_id,
            "error_category": rec.error_category or default_err,
            "prompt": prompt_msgs,
            "chosen": [{"role": "assistant", "content": full_assistant}],
            "rejected": [{"role": "assistant", "content": rej_clean}],
            "metadata": meta,
        },
        trait_info,
    )


def _compile_task_a_v22(
    *,
    rec: RawSeedRecord,
    seed_id: str,
    stype: str,
    mode_str: str,
    mode_enum: ArchetypeMode,
    fam_id: str,
    q_clean: str,
    pool: CorpusPoolV22,
    holdout_items: Sequence[Dict[str, Any]],
    db_path: Path,
    max_seq_len: int,
    seen_dpo_rejected: Dict[str, str],
) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """Compile and solver-verify one Task A (`SLOT_EXTRACT`) seed with zero `<think>`."""
    if rec.is_abstain:
        raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT cannot be is_abstain=True")
    if rec.anchor_perturbation is not None:
        raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT cannot set anchor_perturbation")
    if rec.think and rec.think.strip():
        raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT must contain ZERO <think> content")

    schema_name = rec.target_schema
    if schema_name is None:
        if mode_enum == ArchetypeMode.CIVIL_INHERIT:
            schema_name = "InheritanceCaseState"
        elif mode_enum == ArchetypeMode.CRIMINAL_AGE:
            schema_name = "CriminalAgeInput"
        else:
            raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT requires target_schema")

    if schema_name == "InheritanceCaseState" and mode_enum != ArchetypeMode.CIVIL_INHERIT:
        raise ValueError(f"Seed '{seed_id}': InheritanceCaseState requires mode CIVIL_INHERIT")
    if schema_name == "CriminalAgeInput" and mode_enum != ArchetypeMode.CRIMINAL_AGE:
        raise ValueError(f"Seed '{seed_id}': CriminalAgeInput requires mode CRIMINAL_AGE")

    raw_ans = rec.answer if rec.answer is not None else rec.chosen
    if raw_ans is not None and raw_ans.strip():
        ans_clean = normalize_nfc(raw_ans)
        if "<think>" in ans_clean or "</think>" in ans_clean:
            raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT answer must contain ZERO <think> tags")
        try:
            parsed_obj = json.loads(ans_clean)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT answer is not valid JSON ({exc})") from exc
        if not isinstance(parsed_obj, dict):
            raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT JSON root must be an object")
    else:
        parsed_obj = None

    if schema_name == "InheritanceCaseState":
        src_dict = parsed_obj if parsed_obj is not None else rec.case_state
        if not isinstance(src_dict, dict):
            raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT missing JSON answer or case_state")
        validated_model: BaseModel = InheritanceCaseState.model_validate(src_dict)
        if parsed_obj is not None and isinstance(rec.case_state, dict):
            expected_model = InheritanceCaseState.model_validate(rec.case_state)
            if validated_model.model_dump(mode="json") != expected_model.model_dump(mode="json"):
                raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT JSON answer differs from case_state")
        sol_res = solve_inheritance(validated_model)  # type: ignore[arg-type]
        total_alloc = sum(a.amount_vnd for a in sol_res.allocations) + sol_res.state_escheat_622_vnd
        if not sol_res.conservation_verified or total_alloc != sol_res.net_estate_vnd:
            raise ValueError(f"Seed '{seed_id}': InheritanceCaseState conservation failed")
    else:
        if parsed_obj is not None:
            validated_model = CriminalAgeInput.model_validate(parsed_obj)
            if isinstance(rec.age_input, dict):
                expected_inp, _ = _merge_criminal_age_input(rec)
                if validated_model.model_dump(mode="json") != expected_inp.model_dump(mode="json"):
                    raise ValueError(f"Seed '{seed_id}': SLOT_EXTRACT JSON answer differs from age_input")
        else:
            validated_model, _ = _merge_criminal_age_input(rec)
        inp_obj: CriminalAgeInput = validated_model  # type: ignore[assignment]
        if inp_obj.age_years is None and inp_obj.forensic_age_min is None and inp_obj.offense_date is None:
            raise ValueError(
                f"Seed '{seed_id}': CriminalAgeInput with age_years=None requires offense_date or forensic_age_min"
            )
        solve_criminal_age(inp_obj, art_417_applied=bool(rec.art_417_applied), db_path=db_path)

    full_assistant = (
        normalize_nfc(raw_ans)
        if raw_ans is not None and raw_ans.strip()
        else json.dumps(validated_model.model_dump(mode="json"), ensure_ascii=False)
    )
    leaked_a, leak_a_info = is_holdout_leak(full_assistant, holdout_items)
    if leaked_a:
        raise ValueError(f"Seed '{seed_id}' assistant leaks holdout_v2: {leak_a_info}")

    prompt_msgs = build_slot_extraction_messages(query=q_clean, target_schema=schema_name)
    meta: Dict[str, Any] = {
        "source": "compiled_seeds_v22" if stype == "sft" else "compiled_dpo_v22",
        "task_type": "SLOT_EXTRACT",
        "target_schema": schema_name,
        "ground_truth_slots": validated_model.model_dump(mode="json"),
        "scenario_family_id": fam_id,
        "corpus_sha256": pool.corpus_sha256,
        "uses_compact_text": False,
        "has_distractors": False,
        "oracle_doc_ids": [],
        "distractor_doc_ids": [],
        "is_abstain": False,
    }
    return _finalize_stage_row_v22(
        stype=stype,
        seed_id=seed_id,
        mode_str=mode_str,
        fam_id=fam_id,
        q_clean=q_clean,
        prompt_msgs=prompt_msgs,
        full_assistant=full_assistant,
        meta=meta,
        trait_info={"task_type": "SLOT_EXTRACT", "mode": mode_str, "has_slot_extract": True},
        task_type="SLOT_EXTRACT",
        is_abstain=False,
        rec=rec,
        holdout_items=holdout_items,
        max_seq_len=max_seq_len,
        seen_dpo_rejected=seen_dpo_rejected,
        case_state=rec.case_state,
    )


def _compile_task_b_abstain_v22(
    *,
    rec: RawSeedRecord,
    seed_id: str,
    stype: str,
    mode_str: str,
    mode_enum: ArchetypeMode,
    fam_id: str,
    q_clean: str,
    think_txt: str,
    visible_ans: str,
    pool: CorpusPoolV22,
    holdout_items: Sequence[Dict[str, Any]],
    max_seq_len: int,
    seen_dpo_rejected: Dict[str, str],
) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """Validate and compile one honest `ABSTAIN` Task B seed preserving verbatim refusal."""
    reason_enum = AbstainReason(rec.abstain_reason or AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW.value)
    if not visible_ans:
        raise ValueError(f"Seed '{seed_id}': abstain seed missing verbatim refusal 'answer'")
    hyg_errs = _check_output_hygiene(visible_ans, mode=mode_str, is_abstain=True, record_id=seed_id)
    if hyg_errs:
        raise ValueError("; ".join(hyg_errs))
    barem_errs = _check_mode_barem_structure(visible_ans, mode=mode_str, is_abstain=True, record_id=seed_id)
    if barem_errs:
        raise ValueError("; ".join(barem_errs))

    full_assistant = f"<think>\n{think_txt}\n</think>\n\n{visible_ans}" if think_txt else visible_ans
    leaked_a, leak_a_info = is_holdout_leak(full_assistant, holdout_items)
    if leaked_a:
        raise ValueError(f"Seed '{seed_id}' answer leaks holdout_v2: {leak_a_info}")

    bundle = EvidenceBundle(
        query=q_clean,
        mode=mode_enum,
        corpus_sha256=pool.corpus_sha256,
        evidence=[],
        abstain=AbstainDecision(
            should_abstain=True,
            reason=reason_enum,
            message_vi=f"Không đủ căn cứ xác thực trong kho dữ liệu vietlaw_v2.db ({reason_enum.value}).",
        ),
        missing_citations=list(rec.missing_citations),
        formatted_context="",
    )
    prompt_msgs = build_messages(
        query=q_clean,
        mode=mode_enum,
        evidence_bundle=bundle,
        symbolic_anchor=None,
    )
    meta = {
        "source": "compiled_seeds_v22" if stype == "sft" else "compiled_dpo_v22",
        "task_type": "LEGAL_SYNTHESIS",
        "writing_style": rec.writing_style,
        "scenario_family_id": fam_id,
        "corpus_sha256": pool.corpus_sha256,
        "uses_compact_text": False,
        "has_distractors": False,
        "oracle_doc_ids": [],
        "distractor_doc_ids": [],
        "expected_citations": [],
        "is_abstain": True,
        "abstain_reason": reason_enum.value,
    }
    return _finalize_stage_row_v22(
        stype=stype,
        seed_id=seed_id,
        mode_str=mode_str,
        fam_id=fam_id,
        q_clean=q_clean,
        prompt_msgs=prompt_msgs,
        full_assistant=full_assistant,
        meta=meta,
        trait_info={"task_type": "LEGAL_SYNTHESIS", "mode": mode_str, "has_abstain": True},
        task_type="LEGAL_SYNTHESIS",
        is_abstain=True,
        rec=rec,
        holdout_items=holdout_items,
        max_seq_len=max_seq_len,
        seen_dpo_rejected=seen_dpo_rejected,
        case_state=rec.case_state,
    )


def _compile_single_v22_seed(
    *,
    rec: RawSeedRecord,
    seed_idx: int,
    pool: CorpusPoolV22,
    holdout_items: Sequence[Dict[str, Any]],
    db_path: Path,
    max_seq_len: int,
    rng: random.Random,
    seen_sft_families: Set[str],
    seen_dpo_families: Set[str],
    seen_dpo_rejected: Dict[str, str],
) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """Validate and compile one v2.2 raw seed (Task A or Task B) with Rejection Sampling."""
    seed_id = rec.id or f"SEED_{seed_idx}"
    mode_str = rec.mode.strip().upper()
    mode_enum = ArchetypeMode(mode_str)
    if mode_enum == ArchetypeMode.AUTO:
        raise ValueError(f"Seed '{seed_id}': mode cannot be AUTO")

    fam_id = rec.scenario_family_id.strip()
    if not fam_id:
        raise ValueError(f"Seed '{seed_id}': scenario_family_id must be non-empty")

    stype = (rec.seed_type or ("dpo" if rec.rejected else "sft")).strip().lower()
    if stype == "both" or rec.also_dpo:
        raise ValueError(
            f"Seed '{seed_id}': v2.2 forbids seed_type='both' or also_dpo=True (SFT and DPO families must be disjoint)"
        )
    if stype not in ("sft", "dpo"):
        raise ValueError(f"Seed '{seed_id}': invalid seed_type '{stype}' (expected sft|dpo)")

    if stype == "sft" and fam_id in seen_dpo_families:
        raise ValueError(f"Seed '{seed_id}': SFT family '{fam_id}' overlaps existing DPO family")
    if stype == "dpo" and fam_id in seen_sft_families:
        raise ValueError(f"Seed '{seed_id}': DPO family '{fam_id}' overlaps existing SFT family")

    q_clean = normalize_nfc(rec.question or "")
    if not q_clean:
        raise ValueError(f"Seed '{seed_id}': empty question")

    for field_name, raw_val in (
        ("question", q_clean),
        ("think", rec.think),
        ("answer", rec.answer),
        ("chosen", rec.chosen),
        ("rejected", rec.rejected),
    ):
        if raw_val and _DPO_PREFIX_RE.search(raw_val):
            raise ValueError(f"Seed '{seed_id}': forbidden '[DPO]' prefix in {field_name}")
        if raw_val and _EMOJI_RE.search(raw_val):
            raise ValueError(f"Seed '{seed_id}': decorative emoji detected in {field_name}")

    leaked_q, leak_q_info = is_holdout_leak(q_clean, holdout_items)
    if leaked_q:
        raise ValueError(f"Seed '{seed_id}' question leaks holdout_v2: {leak_q_info}")

    if rec.task_type == "SLOT_EXTRACT":
        return _compile_task_a_v22(
            rec=rec,
            seed_id=seed_id,
            stype=stype,
            mode_str=mode_str,
            mode_enum=mode_enum,
            fam_id=fam_id,
            q_clean=q_clean,
            pool=pool,
            holdout_items=holdout_items,
            db_path=db_path,
            max_seq_len=max_seq_len,
            seen_dpo_rejected=seen_dpo_rejected,
        )

    raw_ans = (rec.answer if rec.answer is not None else rec.chosen) or ""
    if not raw_ans.strip():
        raise ValueError(f"Seed '{seed_id}' ({mode_str}): missing 'answer'/'chosen'")

    emb_think, visible_raw, balanced = split_think_and_visible(raw_ans)
    if not balanced:
        raise ValueError(f"Seed '{seed_id}': unbalanced <think> tags in answer/chosen")

    rec_think_raw = rec.think or ""
    if "<think>" in rec_think_raw or "</think>" in rec_think_raw:
        t_inner, t_outer, t_bal = split_think_and_visible(rec_think_raw)
        if not t_bal or t_outer:
            raise ValueError(f"Seed '{seed_id}': malformed <think> tags inside rec.think")
        rec_think_clean = normalize_nfc(t_inner)
    else:
        rec_think_clean = normalize_nfc(rec_think_raw)

    emb_think_clean = normalize_nfc(emb_think)
    if rec_think_clean and emb_think_clean and rec_think_clean != emb_think_clean:
        raise ValueError(f"Seed '{seed_id}': conflicting rec.think and embedded <think> in answer")

    think_txt = rec_think_clean or emb_think_clean
    visible_ans = normalize_nfc(visible_raw)

    if rec.is_abstain:
        return _compile_task_b_abstain_v22(
            rec=rec,
            seed_id=seed_id,
            stype=stype,
            mode_str=mode_str,
            mode_enum=mode_enum,
            fam_id=fam_id,
            q_clean=q_clean,
            think_txt=think_txt,
            visible_ans=visible_ans,
            pool=pool,
            holdout_items=holdout_items,
            max_seq_len=max_seq_len,
            seen_dpo_rejected=seen_dpo_rejected,
        )

    # Non-abstain Task B validation
    if not think_txt or len(think_txt) < 50:
        raise ValueError(
            f"Seed '{seed_id}': Task B non-abstain requires natural <think> (>= 50 chars); wrapper disabled in v2.2"
        )
    for pat in _SLOGAN_THINK_PATTERNS:
        if pat.search(think_txt):
            raise ValueError(f"Seed '{seed_id}': empty slogan detected in <think>")
    for pat in _V21_TEMPLATE_THINK_PATTERNS:
        if pat.search(think_txt):
            raise ValueError(f"Seed '{seed_id}': legacy v2.1 3-bullet template wrapper forbidden in v2.2 <think>")

    full_assistant = f"<think>\n{think_txt}\n</think>\n\n{visible_ans}"
    hyg_errs = _check_output_hygiene(full_assistant, mode=mode_str, is_abstain=False, record_id=seed_id)
    if hyg_errs:
        raise ValueError("; ".join(hyg_errs))
    barem_errs = _check_mode_barem_structure(visible_ans, mode=mode_str, is_abstain=False, record_id=seed_id)
    if barem_errs:
        raise ValueError("; ".join(barem_errs))

    # Symbolic verification for CIVIL_INHERIT & CRIMINAL_AGE
    gold_inherit_state: Optional[InheritanceCaseState] = None
    gold_inherit_res: Optional[Any] = None
    gold_age_inp: Optional[CriminalAgeInput] = None
    gold_age_res: Optional[Any] = None
    has_valid_will = True
    art_417_applied = True
    mode_extra_meta: Dict[str, Any] = {}

    if mode_enum == ArchetypeMode.CIVIL_INHERIT:
        if not isinstance(rec.case_state, dict):
            raise ValueError(f"Seed '{seed_id}': CIVIL_INHERIT missing 'case_state'")
        gold_inherit_state = InheritanceCaseState.model_validate(rec.case_state)
        gold_inherit_res = solve_inheritance(gold_inherit_state)
        has_valid_will = bool(gold_inherit_state.has_valid_will)

        total_alloc = sum(a.amount_vnd for a in gold_inherit_res.allocations) + gold_inherit_res.state_escheat_622_vnd
        if not gold_inherit_res.conservation_verified or total_alloc != gold_inherit_res.net_estate_vnd:
            raise ValueError(f"Seed '{seed_id}': solve_inheritance conservation check failed")

        net_str = f"{gold_inherit_res.net_estate_vnd:,}"
        if net_str not in visible_ans:
            raise ValueError(f"Seed '{seed_id}': net_estate '{net_str}' missing in visible answer")
        if gold_inherit_res.state_escheat_622_vnd > 0:
            esc_str = f"{gold_inherit_res.state_escheat_622_vnd:,}"
            if esc_str not in visible_ans:
                raise ValueError(f"Seed '{seed_id}': state_escheat_622_vnd '{esc_str}' missing in visible answer")
            norm_vis_esc = normalize_for_search(visible_ans)
            if not re.search(r"\bdieu\s+622\b", norm_vis_esc) or "nha nuoc" not in norm_vis_esc:
                raise ValueError(f"Seed '{seed_id}': state escheat missing Điều 622 / Nhà nước explanation")
        for alloc in gold_inherit_res.allocations:
            amt_str = f"{alloc.amount_vnd:,}"
            if amt_str not in visible_ans:
                raise ValueError(f"Seed '{seed_id}': heir '{alloc.heir_name}' amount '{amt_str}' missing")
            if not re.search(rf"(?<![\d/,]){re.escape(alloc.exact_fraction)}(?![\d/,])", visible_ans):
                raise ValueError(
                    f"Seed '{seed_id}': heir '{alloc.heir_name}' exact_fraction '{alloc.exact_fraction}' missing"
                )

        if not has_valid_will:
            vis_low = visible_ans.lower()
            norm_vis = normalize_for_search(visible_ans)
            if re.search(r"điều\s+644\b", vis_low) or re.search(r"\bdieu\s+644\b", norm_vis) or "blds2015_d644" in vis_low:
                raise ValueError(f"Seed '{seed_id}': intestate CIVIL_INHERIT wrongly cites Điều 644 in visible answer")

        mode_extra_meta["case_state"] = gold_inherit_state.model_dump(mode="json")

    elif mode_enum == ArchetypeMode.CRIMINAL_AGE:
        gold_age_inp, art_417_applied = _merge_criminal_age_input(rec)
        gold_age_res = solve_criminal_age(gold_age_inp, art_417_applied=art_417_applied, db_path=db_path)
        art_417_applied = bool(gold_age_res.art_417_applied)

        vis_low = visible_ans.lower()
        exp_phrase = (
            "phải chịu trách nhiệm hình sự"
            if gold_age_res.liable_for_criminal_responsibility
            else "không phải chịu trách nhiệm hình sự"
        )
        wrong_phrase = (
            "không phải chịu trách nhiệm hình sự"
            if gold_age_res.liable_for_criminal_responsibility
            else "phải chịu trách nhiệm hình sự"
        )
        if exp_phrase not in vis_low:
            raise ValueError(f"Seed '{seed_id}': CRIMINAL_AGE visible answer missing verdict '{exp_phrase}'")
        if gold_age_res.liable_for_criminal_responsibility and wrong_phrase in vis_low:
            raise ValueError(f"Seed '{seed_id}': CRIMINAL_AGE verdict contradicts '{wrong_phrase}'")
        parsed_age_cits = parse_legal_query(visible_ans)
        cites_417 = any(c.article_number == 417 for c in parsed_age_cits.citations)
        if not art_417_applied and cites_417:
            raise ValueError(f"Seed '{seed_id}': CRIMINAL_AGE wrongly cites Điều 417 when art_417_applied=False")
        if art_417_applied and not cites_417:
            raise ValueError(f"Seed '{seed_id}': CRIMINAL_AGE missing Điều 417 citation when art_417_applied=True")

        mode_extra_meta["age_input"] = gold_age_inp.model_dump(mode="json")
        mode_extra_meta["art_417_applied"] = art_417_applied

    elif mode_enum == ArchetypeMode.VPPL_ELEMENTS:
        is_non_vppl = _is_non_vppl_case(visible_ans, {"is_vppl": False})
        if rec.is_vppl is False and not is_non_vppl:
            raise ValueError(f"Seed '{seed_id}': is_vppl=False but visible answer lacks non-VPPL conclusion")
        if rec.is_vppl is True and is_non_vppl:
            raise ValueError(f"Seed '{seed_id}': is_vppl=True but visible answer concludes non-VPPL")
        mode_extra_meta["is_vppl"] = bool(rec.is_vppl) if rec.is_vppl is not None else (not is_non_vppl)

    if rec.abstain_reason:
        mode_extra_meta["abstain_reason"] = rec.abstain_reason

    anchor, anchor_status = _build_v22_anchor_and_verify_think(
        rec=rec,
        mode_enum=mode_enum,
        gold_inherit_state=gold_inherit_state,
        gold_inherit_res=gold_inherit_res,
        gold_age_res=gold_age_res,
        think_txt=think_txt,
    )
    if anchor_status is not None:
        mode_extra_meta["has_symbolic_anchor"] = True
        mode_extra_meta["anchor_status"] = anchor_status
        if rec.anchor_perturbation is not None:
            mode_extra_meta["anchor_perturbation"] = rec.anchor_perturbation

    # Validate explicit oracle_doc_ids + auto-ensure active statutory citations in visible_ans
    is_quoted_hist = rec.abstain_reason == "PASS_QUOTED_TEXT"
    oracle_item_ids: List[str] = [str(x).strip() for x in rec.oracle_doc_ids if str(x).strip()]
    if mode_enum == ArchetypeMode.CIVIL_INHERIT and not has_valid_will:
        for oid in oracle_item_ids:
            if pool.parent_article_id(oid) in ("BLDS2015_D644", "BLDS2015_D659"):
                raise ValueError(f"Seed '{seed_id}': intestate CIVIL_INHERIT cannot list '{oid}' as oracle")
    if mode_enum == ArchetypeMode.CRIMINAL_AGE and not art_417_applied:
        for oid in oracle_item_ids:
            if pool.parent_article_id(oid) == "BLTTHS2015_D417":
                raise ValueError(f"Seed '{seed_id}': non-Art.417 CRIMINAL_AGE cannot list '{oid}' as oracle")

    if oracle_item_ids:
        pool.resolve_item_docs(oracle_item_ids, exact_match=True, allow_inactive=is_quoted_hist, role_label="oracle")

    parsed_ans = parse_legal_query(visible_ans)
    cited_article_ids: List[str] = []
    if not is_quoted_hist:
        if parsed_ans.out_of_corpus_law_mentioned and "dat dai 2024" not in normalize_for_search(
            parsed_ans.out_of_corpus_law_mentioned
        ):
            raise ValueError(
                f"Seed '{seed_id}': visible answer cites out-of-corpus law '{parsed_ans.out_of_corpus_law_mentioned}'"
            )

        oracle_parents = {pool.parent_article_id(oid) for oid in oracle_item_ids}
        for cit in _parse_legal_citations_v22(visible_ans):
            resolved_law = _resolve_citation_law_code_v22(visible_ans, cit)
            if resolved_law:
                hits_all = pool.store.exact_article_lookup(resolved_law, cit.article_number, include_inactive=True)
                hits_act = pool.store.exact_article_lookup(resolved_law, cit.article_number, include_inactive=False)
                if not hits_all:
                    raise ValueError(
                        f"Seed '{seed_id}': hallucinated citation '{resolved_law} Điều {cit.article_number}'"
                    )
                if not hits_act:
                    raise ValueError(
                        f"Seed '{seed_id}': inactive citation '{resolved_law} Điều {cit.article_number}' (is_active=0)"
                    )
                target_art_id = hits_act[0].doc_id
            else:
                matching_oracle = [
                    pid
                    for pid in oracle_parents
                    if pid in pool.by_id
                    and pool.by_id[pid].doc_type == "article"
                    and pool.by_id[pid].is_active
                    and pool.by_id[pid].article_number == cit.article_number
                ]
                if matching_oracle:
                    target_art_id = matching_oracle[0]
                else:
                    hits_act = pool.store.exact_article_lookup(None, cit.article_number, include_inactive=False)
                    if not hits_act:
                        hits_all = pool.store.exact_article_lookup(None, cit.article_number, include_inactive=True)
                        if hits_all:
                            raise ValueError(f"Seed '{seed_id}': inactive citation 'Điều {cit.article_number}'")
                        raise ValueError(f"Seed '{seed_id}': unverified citation 'Điều {cit.article_number}'")
                    if len(hits_act) == 1:
                        target_art_id = hits_act[0].doc_id
                    else:
                        preferred_law = {
                            "CIVIL_INHERIT": "BLDS2015",
                            "QHPL_STRUCTURE": "BLDS2015",
                            "CRIMINAL_AGE": "BLHS2015",
                            "VPPL_ELEMENTS": "BLHS2015",
                        }.get(mode_str)
                        pref_hits = [h for h in hits_act if h.law_code == preferred_law] if preferred_law else []
                        if len(pref_hits) == 1:
                            target_art_id = pref_hits[0].doc_id
                        else:
                            raise ValueError(
                                f"Seed '{seed_id}': ambiguous citation 'Điều {cit.article_number}' without law code"
                            )

            if target_art_id not in cited_article_ids:
                cited_article_ids.append(target_art_id)

            has_full = target_art_id in oracle_item_ids
            has_any_clause = any(pool.parent_article_id(oid) == target_art_id for oid in oracle_item_ids)
            if not has_full:
                if cit.clause_number is not None:
                    clause_cand = f"{target_art_id}_K{cit.clause_number}"
                    has_specific_clause = any(
                        oid == clause_cand or oid.startswith(f"{clause_cand}_") for oid in oracle_item_ids
                    )
                    if not has_specific_clause:
                        if clause_cand in pool.clauses_by_id:
                            oracle_item_ids.append(clause_cand)
                        elif not has_any_clause:
                            oracle_item_ids.append(target_art_id)
                elif not has_any_clause:
                    oracle_item_ids.append(target_art_id)

    elif not oracle_item_ids:
        for tid in ("TB_CH03_3.1.1_3.1.2", "TH_CH04_SEC01_QPPL_STRUCTURE"):
            if pool.get_doc(tid) is not None:
                oracle_item_ids.append(tid)

    if not oracle_item_ids:
        raise ValueError(f"Seed '{seed_id}': non-abstain Task B seed has empty oracle_doc_ids")

    oracle_docs, used_oracle_ids = pool.resolve_item_docs(
        oracle_item_ids, exact_match=True, allow_inactive=is_quoted_hist, role_label="oracle"
    )
    dist_docs, used_dist_ids = pool.pick_hard_distractors(
        mode=mode_str,
        oracle_ids=used_oracle_ids,
        cited_article_ids=cited_article_ids,
        requested_ids=rec.hard_distractor_ids,
        has_valid_will=has_valid_will,
        art_417_applied=art_417_applied,
        rng=rng,
        max_distractors=2,
    )
    if not dist_docs:
        raise ValueError(f"Seed '{seed_id}': failed to select at least 1 intact hard distractor")

    bundle = pool.make_full_raft_bundle(
        query=q_clean,
        mode=mode_enum,
        oracle_docs=oracle_docs,
        distractor_docs=dist_docs,
        rng=rng,
        abstain_reason_override=AbstainReason.PASS_QUOTED_TEXT if is_quoted_hist else None,
    )
    prompt_msgs = build_messages(
        query=q_clean,
        mode=mode_enum,
        evidence_bundle=bundle,
        symbolic_anchor=anchor,
    )
    prompt_toks, _ = estimate_chatml_token_count(prompt_msgs)
    total_toks, _ = estimate_chatml_token_count([*prompt_msgs, {"role": "assistant", "content": full_assistant}])
    if (total_toks > max_seq_len or (stype == "dpo" and prompt_toks > 2048)) and len(dist_docs) > 1:
        dist_docs_one = dist_docs[:1]
        used_dist_one = used_dist_ids[:1]
        bundle_one = pool.make_full_raft_bundle(
            query=q_clean,
            mode=mode_enum,
            oracle_docs=oracle_docs,
            distractor_docs=dist_docs_one,
            rng=rng,
            abstain_reason_override=AbstainReason.PASS_QUOTED_TEXT if is_quoted_hist else None,
        )
        prompt_one = build_messages(
            query=q_clean,
            mode=mode_enum,
            evidence_bundle=bundle_one,
            symbolic_anchor=anchor,
        )
        ptoks_one, _ = estimate_chatml_token_count(prompt_one)
        toks_one, _ = estimate_chatml_token_count([*prompt_one, {"role": "assistant", "content": full_assistant}])
        if toks_one <= max_seq_len and (stype != "dpo" or ptoks_one <= 2048 or ptoks_one < prompt_toks):
            dist_docs, used_dist_ids, bundle, prompt_msgs, total_toks = (
                dist_docs_one,
                used_dist_one,
                bundle_one,
                prompt_one,
                toks_one,
            )

    if total_toks > max_seq_len:
        raise ValueError(f"Seed '{seed_id}': total tokens {total_toks} exceeds max_seq_len={max_seq_len}")

    if not is_quoted_hist:
        for art_id in cited_article_ids:
            m_art = _ARTICLE_ID_RE.match(art_id)
            if m_art:
                hdr_needle = f"[{m_art.group(1)} | Điều {m_art.group(2)} |"
                if hdr_needle not in bundle.formatted_context:
                    raise ValueError(
                        f"Seed '{seed_id}': citation '{art_id}' missing from sample RAG context block"
                    )

    raw_t_low = think_txt.lower()
    norm_t = normalize_for_search(think_txt)
    if not any(_doc_id_mentioned_in_text_v22(did, norm_t, raw_t_low, is_distractor=False) for did in used_oracle_ids):
        raise ValueError(f"Seed '{seed_id}': <think> does not cite any Oracle doc/clause from {used_oracle_ids}")
    if used_dist_ids:
        has_cue = _has_exclusion_cue(norm_t, raw_t_low)
        has_dist = any(
            _doc_id_mentioned_in_text_v22(did, norm_t, raw_t_low, is_distractor=True) for did in used_dist_ids
        )
        if not has_cue or not has_dist:
            raise ValueError(
                f"Seed '{seed_id}': <think> missing explicit exclusion rationale for distractors {used_dist_ids}"
            )
    if mode_enum == ArchetypeMode.CIVIL_INHERIT and not has_valid_will and "BLDS2015_D644" not in used_dist_ids:
        if re.search(r"\bdieu\s+644\b", norm_t) or "blds2015_d644" in raw_t_low:
            raise ValueError(
                f"Seed '{seed_id}': intestate <think> mentions Điều 644 without BLDS2015_D644 in distractor_doc_ids"
            )

    leaked_a, leak_a_info = is_holdout_leak(full_assistant, holdout_items)
    if leaked_a:
        raise ValueError(f"Seed '{seed_id}' answer leaks holdout_v2: {leak_a_info}")

    expected_cits = list(dict.fromkeys(pool.parent_article_id(oid) for oid in used_oracle_ids))
    mode_extra_meta["expected_citations"] = expected_cits
    mode_extra_meta["is_abstain"] = False

    meta = {
        "source": "compiled_seeds_v22" if stype == "sft" else "compiled_dpo_v22",
        "task_type": "LEGAL_SYNTHESIS",
        "writing_style": rec.writing_style,
        "scenario_family_id": fam_id,
        "corpus_sha256": pool.corpus_sha256,
        "uses_compact_text": False,
        "has_distractors": len(used_dist_ids) > 0,
        "oracle_doc_ids": used_oracle_ids,
        "distractor_doc_ids": used_dist_ids,
        **mode_extra_meta,
    }
    trait_info = {
        "task_type": "LEGAL_SYNTHESIS",
        "mode": mode_str,
        "has_abstain": False,
        "has_non_vppl": (mode_str == "VPPL_ELEMENTS" and mode_extra_meta.get("is_vppl") is False),
        "has_partial_anchor": (anchor_status == "PARTIAL_EXTRACTION"),
        "has_anchor": (anchor is not None),
    }
    return _finalize_stage_row_v22(
        stype=stype,
        seed_id=seed_id,
        mode_str=mode_str,
        fam_id=fam_id,
        q_clean=q_clean,
        prompt_msgs=prompt_msgs,
        full_assistant=full_assistant,
        meta=meta,
        trait_info=trait_info,
        task_type="LEGAL_SYNTHESIS",
        is_abstain=False,
        rec=rec,
        holdout_items=holdout_items,
        max_seq_len=max_seq_len,
        seen_dpo_rejected=seen_dpo_rejected,
        case_state=mode_extra_meta.get("case_state"),
    )


def _register_stage_row_v22(
    *,
    stage_label: str,
    rec: RawSeedRecord,
    row: Dict[str, Any],
    trait_info: Dict[str, Any],
    max_per_family: int,
    compiled_rows: List[Dict[str, Any]],
    fam_counter: Counter[str],
    seen_families: Set[str],
    seen_questions: Set[str],
    seen_ids: Set[str],
    family_meta: Dict[str, Dict[str, Any]],
) -> None:
    """Register one validated SFT or DPO row while enforcing family cap & uniqueness."""
    fam_id = row["scenario_family_id"]
    q_norm = normalize_for_search(normalize_nfc(rec.question or ""))
    if fam_counter[fam_id] >= max_per_family:
        raise ValueError(f"{stage_label} scenario_family_id '{fam_id}' exceeds max_per_family={max_per_family}")
    if q_norm in seen_questions:
        raise ValueError(f"Duplicate {stage_label} normalized question: {rec.question[:80]}")
    row_id = rec.id or f"V22_{stage_label}_{row['mode']}_{len(compiled_rows) + 1:04d}"
    if row_id in seen_ids:
        raise ValueError(f"Duplicate {stage_label} seed id '{row_id}'")
    row["id"] = row_id
    seen_ids.add(row_id)
    seen_questions.add(q_norm)
    seen_families.add(fam_id)
    fam_counter[fam_id] += 1
    compiled_rows.append(row)

    fentry = family_meta.setdefault(
        fam_id,
        {
            "task_type": trait_info["task_type"],
            "mode": trait_info["mode"],
            "has_slot_extract": False,
            "has_abstain": False,
            "has_non_vppl": False,
            "has_partial_anchor": False,
        },
    )
    for fk in ("has_slot_extract", "has_abstain", "has_non_vppl", "has_partial_anchor"):
        if trait_info.get(fk):
            fentry[fk] = True


def compile_seeds_to_v22_datasets(
    *,
    seed_files: Optional[Sequence[Path]] = None,
    seeds_dir: Path = DEFAULT_RAW_SEEDS_DIR,
    on_policy_dpo_path: Optional[Path] = None,
    out_dir: Path = DEFAULT_ARTIFACTS_V22_DIR,
    db_path: Path = DEFAULT_DB_PATH,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
    sha_path: Path = DEFAULT_SHA_PATH,
    seed: int = 20261127,
    val_ratio: float = 0.12,
    max_per_family: int = 3,
    max_seq_len: int = 3072,
    reject_invalid: bool = False,
    enforce_anchor_ratio: Optional[bool] = None,
    synthesize_dpo_from_sft: bool = False,
    include_samples: bool = False,
    run_audit: bool = True,
    package_zip: bool = False,
) -> Dict[str, Any]:
    """Compile v2.2 multi-task seeds into Task A + Task B SFT, DPO, and `dpo_prompts_v22.jsonl`."""
    if synthesize_dpo_from_sft:
        raise ValueError("v2.2 forbids synthesize_dpo_from_sft (SFT and DPO families must remain strictly disjoint)")

    rng = random.Random(seed)
    resolved_files = discover_seed_files(
        seeds_dir=seeds_dir, seed_files=seed_files, include_samples=include_samples
    )

    raw_items: List[Tuple[str, int, Dict[str, Any]]] = []
    for src_path, force_dpo in (*[(p, False) for p in resolved_files], *(([(on_policy_dpo_path, True)] if on_policy_dpo_path is not None else []))):
        if not src_path.exists():
            raise FileNotFoundError(f"Seed file not found: {src_path}")
        for line_no, line in enumerate(src_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                raw_dict = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{src_path.name}:{line_no}: invalid JSON ({exc})") from exc
            if force_dpo:
                raw_dict["seed_type"] = "dpo"
            raw_items.append((src_path.name, line_no, raw_dict))

    holdout_data = json.loads(holdout_path.read_text(encoding="utf-8"))
    holdout_items = holdout_data.get("items", [])

    compiled_sft: List[Dict[str, Any]] = []
    compiled_dpo: List[Dict[str, Any]] = []
    rejected_seeds: List[Dict[str, Any]] = []

    sft_fam_counter: Counter[str] = Counter()
    dpo_fam_counter: Counter[str] = Counter()
    seen_sft_families: Set[str] = set()
    seen_dpo_families: Set[str] = set()
    seen_sft_q: Set[str] = set()
    seen_dpo_q: Set[str] = set()
    seen_sft_ids: Set[str] = set()
    seen_dpo_ids: Set[str] = set()
    seen_dpo_rejected: Dict[str, str] = {}
    sft_family_meta: Dict[str, Dict[str, Any]] = {}
    dpo_family_meta: Dict[str, Dict[str, Any]] = {}

    anchored_task_b_count = 0
    adversarial_anchor_count = 0

    with CorpusStore(db_path) as store:
        pool = CorpusPoolV22(store)
        corpus_sha256_val = pool.corpus_sha256
        for idx, (fname, line_no, raw_dict) in enumerate(raw_items):
            cand_id = str(raw_dict.get("id") or f"{fname}:{line_no}")
            try:
                rec = RawSeedRecord.model_validate(raw_dict)
                if rec.seed_type == "both" or rec.also_dpo:
                    raise ValueError(
                        f"Seed '{cand_id}': v2.2 forbids seed_type='both' or also_dpo=True"
                    )
                stype, row, trait_info = _compile_single_v22_seed(
                    rec=rec,
                    seed_idx=idx,
                    pool=pool,
                    holdout_items=holdout_items,
                    db_path=db_path,
                    max_seq_len=max_seq_len,
                    rng=rng,
                    seen_sft_families=seen_sft_families,
                    seen_dpo_families=seen_dpo_families,
                    seen_dpo_rejected=seen_dpo_rejected,
                )
                if stype == "sft":
                    _register_stage_row_v22(
                        stage_label="SFT",
                        rec=rec,
                        row=row,
                        trait_info=trait_info,
                        max_per_family=max_per_family,
                        compiled_rows=compiled_sft,
                        fam_counter=sft_fam_counter,
                        seen_families=seen_sft_families,
                        seen_questions=seen_sft_q,
                        seen_ids=seen_sft_ids,
                        family_meta=sft_family_meta,
                    )
                else:
                    _register_stage_row_v22(
                        stage_label="DPO",
                        rec=rec,
                        row=row,
                        trait_info=trait_info,
                        max_per_family=max_per_family,
                        compiled_rows=compiled_dpo,
                        fam_counter=dpo_fam_counter,
                        seen_families=seen_dpo_families,
                        seen_questions=seen_dpo_q,
                        seen_ids=seen_dpo_ids,
                        family_meta=dpo_family_meta,
                    )
                if trait_info.get("has_anchor"):
                    anchored_task_b_count += 1
                    if trait_info.get("has_partial_anchor"):
                        adversarial_anchor_count += 1

            except Exception as exc:
                if "forbids seed_type='both'" in str(exc) or not reject_invalid:
                    raise ValueError(f"{fname}:{line_no} ({cand_id}): {exc}") from exc
                _LOGGER.warning("[REJECTED_SEED] %s:%d (%s): %s", fname, line_no, cand_id, exc)
                rejected_seeds.append(
                    {
                        "id": cand_id,
                        "file": fname,
                        "line": line_no,
                        "reason": str(exc),
                    }
                )

    overlap_fams = sorted(seen_sft_families & seen_dpo_families)
    if overlap_fams:
        raise ValueError(f"SFT and DPO scenario_family_id overlap forbidden in v2.2: {overlap_fams}")

    anchor_ratio = (
        round(adversarial_anchor_count / anchored_task_b_count, 4)
        if anchored_task_b_count > 0
        else 0.0
    )
    should_enforce_anchor = (
        enforce_anchor_ratio
        if enforce_anchor_ratio is not None
        else (run_audit and anchored_task_b_count >= 4)
    )
    if should_enforce_anchor and anchored_task_b_count > 0 and not (0.15 <= anchor_ratio <= 0.25):
        raise ValueError(
            f"Adversarial PARTIAL_EXTRACTION anchor ratio {anchor_ratio:.4f} "
            f"({adversarial_anchor_count}/{anchored_task_b_count}) outside required [0.15, 0.25]"
        )

    # Separate group-disjoint Train/Val splits for SFT and DPO
    sft_split_map = _split_families_stratified_v22(family_meta=sft_family_meta, val_ratio=val_ratio, rng=rng)
    dpo_split_map = _split_families_stratified_v22(family_meta=dpo_family_meta, val_ratio=val_ratio, rng=rng)

    sft_train = [r for r in compiled_sft if sft_split_map[r["scenario_family_id"]] == "train"]
    sft_val = [r for r in compiled_sft if sft_split_map[r["scenario_family_id"]] == "val"]
    dpo_train = [r for r in compiled_dpo if dpo_split_map[r["scenario_family_id"]] == "train"]
    dpo_val = [r for r in compiled_dpo if dpo_split_map[r["scenario_family_id"]] == "val"]

    rng.shuffle(sft_train)
    rng.shuffle(sft_val)
    rng.shuffle(dpo_train)
    rng.shuffle(dpo_val)

    dpo_prompts_rows: List[Dict[str, Any]] = []
    for split_lbl, rows in (("train", dpo_train), ("val", dpo_val)):
        for r in rows:
            dpo_prompts_rows.append(
                {
                    "id": r["id"],
                    "mode": r["mode"],
                    "scenario_family_id": r["scenario_family_id"],
                    "split": split_lbl,
                    "error_category": r.get("error_category"),
                    "prompt": r["prompt"],
                    "chosen": r["chosen"],
                    "rejected": r["rejected"],
                    "metadata": r["metadata"],
                }
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    for fname, rows in (
        ("train_sft_v2.jsonl", sft_train),
        ("val_sft_v2.jsonl", sft_val),
        ("train_dpo_v2.jsonl", dpo_train),
        ("val_dpo_v2.jsonl", dpo_val),
        ("dpo_prompts_v22.jsonl", dpo_prompts_rows),
    ):
        (out_dir / fname).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
            newline="\n",
        )

    manifest = {
        "schema_version": "phase4-v2.2-post-training",
        "corpus_sha256": corpus_sha256_val,
        "seed": seed,
        "val_ratio": val_ratio,
        "max_per_family": max_per_family,
        "max_seq_len": max_seq_len,
        "reject_invalid": reject_invalid,
        "seed_files": [str(p) for p in resolved_files],
        "rejected_seeds_count": len(rejected_seeds),
        "rejected_seeds": rejected_seeds,
        "task_b_anchors": {
            "anchored_count": anchored_task_b_count,
            "partial_extraction_count": adversarial_anchor_count,
            "partial_extraction_ratio": anchor_ratio,
        },
        "sft": {
            "train_count": len(sft_train),
            "val_count": len(sft_val),
            "total_count": len(compiled_sft),
            "unique_families": len(seen_sft_families),
            "task_types": dict(Counter((r.get("metadata") or {}).get("task_type", "LEGAL_SYNTHESIS") for r in compiled_sft)),
            "writing_styles": dict(
                Counter(
                    str((r.get("metadata") or {}).get("writing_style"))
                    for r in compiled_sft
                    if (r.get("metadata") or {}).get("writing_style")
                )
            ),
            "modes": dict(Counter(r["mode"] for r in compiled_sft)),
        },
        "dpo": {
            "train_count": len(dpo_train),
            "val_count": len(dpo_val),
            "total_count": len(compiled_dpo),
            "unique_families": len(seen_dpo_families),
            "task_types": dict(Counter((r.get("metadata") or {}).get("task_type", "LEGAL_SYNTHESIS") for r in compiled_dpo)),
            "modes": dict(Counter(r["mode"] for r in compiled_dpo)),
            "error_categories": dict(Counter(r["error_category"] for r in compiled_dpo)),
            "rejected_sources": dict(Counter(r["metadata"].get("rejected_source", "") for r in compiled_dpo)),
        },
    }
    (out_dir / "dataset_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    result: Dict[str, Any] = {"manifest": manifest, "out_dir": str(out_dir)}
    if run_audit:
        audit_rep = audit_datasets_v22(
            sft_train_path=out_dir / "train_sft_v2.jsonl",
            sft_val_path=out_dir / "val_sft_v2.jsonl",
            dpo_train_path=out_dir / "train_dpo_v2.jsonl",
            dpo_val_path=out_dir / "val_dpo_v2.jsonl",
            db_path=db_path,
            holdout_path=holdout_path,
            sha_path=sha_path,
            max_samples_per_family=max_per_family,
            max_seq_len=max_seq_len,
        )
        (out_dir / "audit_report.json").write_text(
            json.dumps(audit_rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        result["audit"] = audit_rep

        if package_zip:
            if not audit_rep["passed"]:
                raise RuntimeError(
                    "9-Gate v2.2 audit failed; refusing to package Kaggle zip.\n"
                    + json.dumps(audit_rep["error_samples"], ensure_ascii=False, indent=2)
                )
            scripts = [
                p
                for p in (
                    _TRAINING_DIR / "train_raft_sft_v2.py",
                    _TRAINING_DIR / "harvest_on_policy_c3b.py",
                    _TRAINING_DIR / "train_dpo_v2.py",
                    _TRAINING_DIR / "export_gguf_awq_v2.py",
                )
                if p.exists()
            ]
            result["kaggle_package"] = package_kaggle_dataset(
                artifacts_dir=out_dir,
                output_zip_path=out_dir / DEFAULT_KAGGLE_V22_ZIP_NAME,
                training_scripts=scripts,
            )

    return result


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile human/LLM raw seeds into v2.2 Multi-Task RAFT SFT + Contrastive DPO (or v2.1 legacy)."
    )
    parser.add_argument("--profile", choices=["v2.2", "v2.1"], default="v2.2")
    parser.add_argument("--seeds-dir", type=Path, default=DEFAULT_RAW_SEEDS_DIR)
    parser.add_argument("--seed-files", type=Path, nargs="*", default=None)
    parser.add_argument("--on-policy-dpo", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    parser.add_argument("--sha-file", type=Path, default=DEFAULT_SHA_PATH)
    parser.add_argument("--seed", type=int, default=20261127)
    parser.add_argument("--val-ratio", type=float, default=0.12)
    parser.add_argument("--max-per-family", type=int, default=3)
    parser.add_argument("--max-seq-len", type=int, default=3072)
    parser.add_argument("--reject-invalid", action="store_true")
    parser.add_argument("--synthesize-dpo-from-sft", action="store_true")
    parser.add_argument("--include-samples", action="store_true")
    parser.add_argument("--skip-audit", action="store_true")
    parser.add_argument("--package-zip", action="store_true")
    args = parser.parse_args(argv)

    if args.profile == "v2.1":
        resolved_out = args.out_dir or DEFAULT_ARTIFACTS_V21_DIR
        res = compile_seeds_to_v21_datasets(
            seed_files=args.seed_files,
            seeds_dir=args.seeds_dir,
            on_policy_dpo_path=args.on_policy_dpo,
            out_dir=resolved_out,
            db_path=args.db,
            holdout_path=args.holdout,
            sha_path=args.sha_file,
            seed=args.seed,
            val_ratio=args.val_ratio,
            max_per_family=args.max_per_family,
            synthesize_dpo_from_sft=args.synthesize_dpo_from_sft,
            include_samples=args.include_samples,
            run_audit=not args.skip_audit,
            package_zip=args.package_zip,
        )
    else:
        resolved_out = args.out_dir or DEFAULT_ARTIFACTS_V22_DIR
        res = compile_seeds_to_v22_datasets(
            seed_files=args.seed_files,
            seeds_dir=args.seeds_dir,
            on_policy_dpo_path=args.on_policy_dpo,
            out_dir=resolved_out,
            db_path=args.db,
            holdout_path=args.holdout,
            sha_path=args.sha_file,
            seed=args.seed,
            val_ratio=args.val_ratio,
            max_per_family=args.max_per_family,
            max_seq_len=args.max_seq_len,
            reject_invalid=args.reject_invalid,
            synthesize_dpo_from_sft=args.synthesize_dpo_from_sft,
            include_samples=args.include_samples,
            run_audit=not args.skip_audit,
            package_zip=args.package_zip,
        )

    print(json.dumps(res, ensure_ascii=False, indent=2))
    if "audit" in res and not res["audit"]["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
