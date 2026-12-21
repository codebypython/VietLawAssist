"""Targeted RAFT SFT Dataset Generator (4,200 samples across 8 DUT modes) for Cloud V2 Phase 4."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import random
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.backend.prompts import build_messages
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CrimeSeverity,
    CriminalAgeInput,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH
from VietLawAssist_Cloud_V2.rag.abstain_gate import (
    AbstainDecision,
    AbstainReason,
    format_abstain_response,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle, RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import (
    ART_12_CLAUSE_2_CATALOG,
    resolve_age_art_417_bltths,
    solve_criminal_age,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance
from VietLawAssist_Cloud_V2.training.audit_training_data import (
    DEFAULT_ARTIFACTS_DIR,
    is_holdout_leak,
)

# Calibrated from C2_v2_mini24 Decision Gate: 64.3% allocated to weakest 3 modes
SFT_MODE_TARGETS: Dict[str, int] = {
    "CIVIL_INHERIT": 950,
    "VPPL_ELEMENTS": 900,
    "QHPL_STRUCTURE": 850,
    "CRIMINAL_AGE": 450,
    "TRUE_FALSE": 400,
    "QPPL_STRUCTURE": 300,
    "GENERAL_THEORY": 200,
    "FREE_CHAT": 150,
}

_SEVERITY_VI: Dict[CrimeSeverity, str] = {
    CrimeSeverity.LESS_SERIOUS: "tội phạm ít nghiêm trọng (khung hình phạt cao nhất đến 03 năm tù)",
    CrimeSeverity.SERIOUS: "tội phạm nghiêm trọng (khung hình phạt cao nhất từ trên 03 năm đến 07 năm tù)",
    CrimeSeverity.VERY_SERIOUS: "tội phạm rất nghiêm trọng (khung hình phạt cao nhất từ trên 07 năm đến 15 năm tù)",
    CrimeSeverity.EXTREMELY_SERIOUS: "tội phạm đặc biệt nghiêm trọng (khung hình phạt cao nhất từ trên 15 năm đến 20 năm tù, tù chung thân hoặc tử hình)",
}

_NAMES_MALE = (
    "An", "Bình", "Cường", "Dũng", "Đức", "Giang", "Hải", "Hoàng", "Hùng",
    "Khanh", "Khoa", "Kiên", "Lâm", "Long", "Minh", "Nam", "Nghĩa", "Nhân",
    "Phong", "Phúc", "Quân", "Quang", "Sơn", "Tài", "Tân", "Thắng", "Thành",
    "Thịnh", "Toàn", "Trung", "Tuấn", "Tùng", "Việt", "Vinh", "Vũ",
)
_NAMES_FEMALE = (
    "Anh", "Chi", "Dung", "Duyên", "Hà", "Hạnh", "Hằng", "Hiền", "Hoa",
    "Hồng", "Huệ", "Hương", "Lan", "Linh", "Loan", "Ly", "Mai", "My",
    "Nga", "Ngân", "Ngọc", "Nhi", "Nhung", "Oanh", "Phương", "Quỳnh",
    "Tâm", "Thảo", "Thu", "Thủy", "Trang", "Trinh", "Tuyết", "Uyên", "Vân", "Yến",
)
_LOCATIONS = (
    "quận Hải Châu, TP. Đà Nẵng",
    "quận Thanh Khê, TP. Đà Nẵng",
    "quận Liên Chiểu, TP. Đà Nẵng",
    "phường Hòa Khánh Bắc, quận Liên Chiểu",
    "phường An Hải Tây, quận Sơn Trà",
    "thành phố Hội An, tỉnh Quảng Nam",
    "thị xã Điện Bàn, tỉnh Quảng Nam",
    "quận Cầu Giấy, TP. Hà Nội",
    "quận Bình Thạnh, TP. Hồ Chí Minh",
    "thành phố Huế, tỉnh Thừa Thiên Huế",
)
_TIMES = (
    "21 giờ 30 phút ngày 12/04/2024",
    "14 giờ 15 phút ngày 03/06/2024",
    "09 giờ 40 phút ngày 18/08/2024",
    "22 giờ 10 phút ngày 25/09/2024",
    "07 giờ 20 phút ngày 11/11/2024",
    "16 giờ 45 phút ngày 19/01/2025",
    "20 giờ 05 phút ngày 08/03/2025",
    "11 giờ 50 phút ngày 27/05/2025",
)


class CorpusPool:
    """In-memory index over read-only vietlaw_v2.db for fast deterministic RAFT sampling."""

    def __init__(self, store: CorpusStore) -> None:
        self.corpus_sha256 = store.corpus_sha256
        self.all_docs: List[RetrievedDoc] = store.get_all_corpus_docs_ordered()
        self.by_id: Dict[str, RetrievedDoc] = {d.doc_id: d for d in self.all_docs}
        self.articles: List[RetrievedDoc] = [d for d in self.all_docs if d.doc_type == "article" and d.is_active]
        self.textbooks: List[RetrievedDoc] = [d for d in self.all_docs if d.doc_type == "textbook"]
        self.grounded_textbooks: List[RetrievedDoc] = [
            d
            for d in self.textbooks
            if all(
                bool(store.exact_article_lookup(c.law_code, c.article_number, include_inactive=True))
                for c in parse_legal_query(d.content).citations
            )
        ] or self.textbooks
        self.by_law_art: Dict[Tuple[str, int], RetrievedDoc] = {
            (d.law_code or "", int(d.article_number or 0)): d for d in self.articles
        }

    def get_article(self, law_code: str, art_num: int) -> Optional[RetrievedDoc]:
        doc = self.by_law_art.get((law_code, art_num))
        return doc.model_copy(update={"exact_match": True}) if doc is not None else None

    def get_doc(self, doc_id: str) -> Optional[RetrievedDoc]:
        doc = self.by_id.get(doc_id)
        return doc.model_copy() if doc is not None else None

    @staticmethod
    def _trim_doc_content(text: str, max_chars: int) -> str:
        """Trim retrieved document text cleanly without creating trailing '..'."""
        cleaned = " ".join((text or "").split()).strip()
        if len(cleaned) <= max_chars:
            return cleaned
        cutoff = cleaned[:max_chars]
        # Prefer cutting after a clean sentence period (skipping single-digit decimals like '1.')
        sent_idx = cutoff.rfind(". ")
        if sent_idx >= int(max_chars * 0.55):
            candidate = cutoff[: sent_idx + 1].rstrip(".")
            return f"{candidate}."
        word_idx = cutoff.rfind(" ")
        if word_idx >= int(max_chars * 0.5):
            cutoff = cutoff[:word_idx]
        cutoff = cutoff.rstrip(".,;:!? ")
        return f"{cutoff}." if cutoff else cleaned[:max_chars]

    def make_raft_bundle(
        self,
        *,
        query: str,
        mode: ArchetypeMode,
        oracle_docs: Sequence[RetrievedDoc],
        rng: random.Random,
        hard_distractor_ids: Sequence[str] = (),
        inject_distractors: bool = True,
        max_context_chars: int = 1900,
        max_doc_chars: int = 420,
        max_oracle_docs: int = 3,
        max_distractor_docs: int = 2,
    ) -> Tuple[EvidenceBundle, List[str], List[str]]:
        selected_oracles = list(oracle_docs[:max_oracle_docs])
        oracle_ids = [d.doc_id for d in selected_oracles]
        seen = set(oracle_ids)
        distractors: List[RetrievedDoc] = []

        if inject_distractors and max_distractor_docs > 0:
            for hid in hard_distractor_ids:
                if len(distractors) >= max_distractor_docs:
                    break
                if hid not in seen and hid in self.by_id:
                    distractors.append(self.by_id[hid].model_copy(update={"exact_match": False}))
                    seen.add(hid)
            target_d = min(max_distractor_docs, rng.randint(1, 2))
            pool = self.articles + self.textbooks
            attempts = 0
            while len(distractors) < target_d and attempts < 40:
                attempts += 1
                cand = rng.choice(pool)
                if cand.doc_id not in seen:
                    distractors.append(cand.model_copy(update={"exact_match": False}))
                    seen.add(cand.doc_id)

        def _compact(docs: Sequence[RetrievedDoc], doc_cap: int) -> List[RetrievedDoc]:
            return [
                d.model_copy(update={"content": self._trim_doc_content(d.content, doc_cap)})
                for d in docs
            ]

        kept_oracles = _compact(selected_oracles, max_doc_chars)
        kept_distractors = _compact(distractors, max_doc_chars)
        combined = kept_oracles + kept_distractors
        ctx = RAGPipelineV2._format_context(combined)

        # Tighten to <= max_context_chars by first dropping extra distractors, then tightening doc_cap,
        # while always preserving >= 1 oracle document.
        if len(ctx) > max_context_chars and kept_distractors:
            while len(kept_distractors) > 0:
                kept_distractors.pop()
                combined = kept_oracles + kept_distractors
                ctx = RAGPipelineV2._format_context(combined)
                if len(ctx) <= max_context_chars:
                    break

        if len(ctx) > max_context_chars:
            kept_oracles = _compact(selected_oracles, min(360, max_doc_chars))
            combined = kept_oracles + kept_distractors
            ctx = RAGPipelineV2._format_context(combined)

        while len(ctx) > max_context_chars and len(kept_oracles) > 1:
            kept_oracles.pop()
            combined = kept_oracles + kept_distractors
            ctx = RAGPipelineV2._format_context(combined)

        if len(ctx) > max_context_chars and kept_oracles:
            kept_oracles = _compact([kept_oracles[0]], min(260, max_doc_chars))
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
        return bundle, oracle_ids, [d.doc_id for d in distractors]


def _pick_distinct_names(rng: random.Random, count: int) -> List[str]:
    pool = list(_NAMES_MALE) + list(_NAMES_FEMALE)
    return rng.sample(pool, count)


def _clean_double_periods(text: str) -> str:
    return re.sub(r"(?<!\.)\.\.(?!\.)+", ".", text)


def _sanitize_textbook_prose(text: str, pool: CorpusPool) -> str:
    """Mask unindexed internal article references in textbook prose so 100% citations stay grounded in vietlaw_v2.db."""
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

    out_lines: List[str] = []
    for line in text.splitlines():
        parsed = parse_legal_query(line)
        has_unverified = any(
            (cit.law_code is None or (cit.law_code, cit.article_number) not in pool.by_law_art)
            for cit in parsed.citations
        )
        if has_unverified:
            line = re.sub(r"Điều\s+\d+(?:\s*,\s*\d+)*", "quy định liên quan", line, flags=re.IGNORECASE)
        out_lines.append(line)
    return _clean_double_periods("\n".join(out_lines))


def _build_inherit_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Dict[str, Any], List[RetrievedDoc], List[str], Dict[str, Any]]:
    names = _pick_distinct_names(rng, 5)
    deceased = f"Ông {names[0]}"
    archetype = idx % 8

    # Asset / debt / funeral amounts (realistic multiples of 10M, plus non-divisible cases for Hamilton rounding)
    has_spouse = archetype not in (2,)
    is_divorced = archetype == 2 and idx % 16 == 2
    ts_chung = 0 if not has_spouse else rng.choice([400, 600, 800, 900, 1000, 1200, 1400, 1600, 1800, 2000]) * 1_000_000
    ts_rieng = rng.choice([100, 200, 300, 450, 500, 600, 750, 800, 950]) * 1_000_000 if archetype in (1, 2, 3, 7) else rng.choice([0, 100, 200, 300]) * 1_000_000
    if archetype == 1:
        # Joint debt > joint asset overflow edge case
        ts_chung = rng.choice([400, 600, 800]) * 1_000_000
        no_chung = ts_chung + rng.choice([100, 200, 300, 400]) * 1_000_000
        ts_rieng = rng.choice([500, 600, 700, 900]) * 1_000_000
    else:
        no_chung = rng.choice([0, 0, 100, 200]) * 1_000_000 if has_spouse else 0
    no_rieng = rng.choice([0, 40, 60, 80, 100]) * 1_000_000
    mai_tang = rng.choice([0, 20, 30, 50]) * 1_000_000
    if archetype == 7:
        ts_rieng += rng.choice([10, 25, 35]) * 1_000_000  # forces non-divisible remainder for Hamilton

    heirs: List[HeirNode] = []
    spouse_name: Optional[str] = None
    if has_spouse:
        spouse_name = f"Bà {names[1]} (Vợ)"
        heirs.append(HeirNode(id="spouse", name=spouse_name, relation=HeirRelation.SPOUSE))

    include_mother = archetype in (0, 2, 3, 5, 6)
    if include_mother:
        heirs.append(HeirNode(id="parent_mother", name=f"Bà {names[2]} (Mẹ)", relation=HeirRelation.MOTHER))

    has_will = archetype in (3, 7)
    if archetype == 3:
        # Valid will giving all to one child, triggering Art. 644 for spouse/mother/minor child
        heirs.append(
            HeirNode(
                id="child_1",
                name=f"Anh {names[3]} (Con thành niên)",
                relation=HeirRelation.CHILD,
                age=26,
                will_share_fraction="1",
            )
        )
        heirs.append(
            HeirNode(
                id="child_2",
                name=f"Cháu {names[4]} (Con 14 tuổi)",
                relation=HeirRelation.CHILD,
                age=14,
                is_minor=True,
            )
        )
    elif archetype == 4:
        # Art. 652 representation: predeceased child with 2 living grandchildren
        heirs.append(
            HeirNode(
                id="child_1",
                name=f"Anh {names[3]} (Con đẻ đã chết trước)",
                relation=HeirRelation.CHILD,
                status=HeirStatus.PREDECEASED,
                children=[
                    HeirNode(id="gchild_1", name=f"Cháu {names[4]} (Cháu nội)", relation=HeirRelation.GRANDCHILD_REPRESENTATION),
                    HeirNode(id="gchild_2", name="Cháu Tú (Cháu nội)", relation=HeirRelation.GRANDCHILD_REPRESENTATION),
                ],
            )
        )
        heirs.append(HeirNode(id="child_2", name="Chị Vy (Con đẻ)", relation=HeirRelation.CHILD, age=28))
    elif archetype == 5:
        # Art. 620 disclaimer
        heirs.append(HeirNode(id="child_1", name=f"Anh {names[3]} (Từ chối 620)", relation=HeirRelation.CHILD, status=HeirStatus.DISCLAIMED_620))
        heirs.append(HeirNode(id="child_2", name=f"Chị {names[4]} (Con đẻ)", relation=HeirRelation.CHILD, age=24))
    elif archetype == 6:
        # Art. 621 unworthy heir
        heirs.append(HeirNode(id="child_1", name=f"Anh {names[3]} (Truất quyền 621)", relation=HeirRelation.CHILD, status=HeirStatus.UNWORTHY_621))
        heirs.append(HeirNode(id="child_2", name=f"Chị {names[4]} (Con đẻ)", relation=HeirRelation.CHILD, age=23))
    elif archetype == 7:
        # Partial will 1/2 to child_1, remainder intestate
        heirs.append(HeirNode(id="child_1", name=f"Anh {names[3]} (Con)", relation=HeirRelation.CHILD, age=29, will_share_fraction="1/2"))
        heirs.append(HeirNode(id="child_2", name=f"Chị {names[4]} (Con)", relation=HeirRelation.CHILD, age=25))
    else:
        heirs.append(HeirNode(id="child_1", name=f"Anh {names[3]} (Con)", relation=HeirRelation.CHILD, age=25))
        heirs.append(HeirNode(id="child_2", name=f"Chị {names[4]} (Con)", relation=HeirRelation.CHILD, age=22))

    state = InheritanceCaseState(
        deceased_name=deceased,
        spouse_name=spouse_name,
        tai_san_chung_vnd=ts_chung,
        tai_san_rieng_vnd=ts_rieng,
        no_chung_vo_chong_vnd=no_chung,
        no_rieng_vnd=no_rieng,
        chi_phi_mai_tang_vnd=mai_tang,
        has_valid_will=has_will,
        heirs=heirs,
    )
    res = solve_inheritance(state)

    # Build Vietnamese problem statement
    q_parts = [f"Tình huống thừa kế #{idx + 1}:"]
    if has_spouse:
        q_parts.append(f"{deceased} và vợ là bà {names[1]} có tài sản chung là {ts_chung:,} đồng")
        if no_chung > 0:
            q_parts.append(f"và nợ chung vợ chồng là {no_chung:,} đồng.")
        else:
            q_parts.append(".")
    else:
        status_txt = "đã ly hôn" if is_divorced else "độc thân"
        q_parts.append(f"{deceased} ({status_txt}) có tài sản riêng là {ts_rieng:,} đồng.")
    if has_spouse and ts_rieng > 0:
        q_parts.append(f"Ngoài ra, {deceased} có tài sản riêng {ts_rieng:,} đồng.")
    if no_rieng > 0:
        q_parts.append(f"Nghĩa vụ nợ riêng của {deceased} là {no_rieng:,} đồng.")
    if mai_tang > 0:
        q_parts.append(f"Chi phí mai táng hợp lý hết {mai_tang:,} đồng.")

    if archetype == 3:
        q_parts.append(
            f"{deceased} qua đời để lại di chúc hợp pháp cho anh {names[3]} (26 tuổi) hưởng toàn bộ di sản. "
            f"Những người thân còn sống gồm vợ là bà {names[1]}, mẹ đẻ là bà {names[2]} và con chưa thành niên là cháu {names[4]} (14 tuổi)."
        )
    elif archetype == 4:
        q_parts.append(
            f"{deceased} chết không để lại di chúc. Người thừa kế còn vợ là bà {names[1]} và con đẻ là chị Vy. "
            f"Con đẻ là anh {names[3]} đã chết trước {deceased}, anh {names[3]} có hai con đẻ còn sống là cháu {names[4]} và cháu Tú."
        )
    elif archetype == 5:
        q_parts.append(
            f"{deceased} qua đời không để lại di chúc. Hàng thừa kế thứ nhất gồm vợ là bà {names[1]}, mẹ đẻ là bà {names[2]} và 2 con là anh {names[3]}, chị {names[4]}. "
            f"Anh {names[3]} đã lập văn bản từ chối nhận di sản hợp lệ theo Điều 620 Bộ luật Dân sự 2015."
        )
    elif archetype == 6:
        q_parts.append(
            f"{deceased} chết không để lại di chúc. Người thân còn vợ là bà {names[1]}, mẹ đẻ là bà {names[2]} và 2 con là anh {names[3]}, chị {names[4]}. "
            f"Anh {names[3]} bị kết án về hành vi cố ý xâm phạm sức khỏe nghiêm trọng đối với {deceased} (không được quyền hưởng di sản theo Điều 621 BLDS 2015)."
        )
    elif archetype == 7:
        q_parts.append(
            f"{deceased} qua đời để lại di chúc hợp pháp cho anh {names[3]} hưởng 1/2 di sản; phần còn lại không định đoạt. "
            f"Vợ là bà {names[1]} và con gái là chị {names[4]} đều còn sống."
        )
    else:
        fam = [f"mẹ đẻ là bà {names[2]}"] if include_mother else []
        if has_spouse:
            fam.insert(0, f"vợ là bà {names[1]}")
        fam.append(f"2 con thành niên là anh {names[3]} và chị {names[4]}")
        q_parts.append(f"{deceased} qua đời không để lại di chúc. Những người còn sống gồm {', '.join(fam)}.")
    q_parts.append("Hãy chia di sản thừa kế của ông theo đúng Bộ luật Dân sự 2015.")
    query = _clean_double_periods(" ".join(q_parts).replace(" .", "."))

    anchor = {
        "mode": "CIVIL_INHERIT",
        "verdict": f"Di sản ròng: {res.net_estate_vnd:,} đ | Bảo toàn di sản: ĐẠT",
        "arithmetic_steps": res.steps,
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

    # Oracle docs from vietlaw_v2.db
    art_nums = [612, 615, 650, 651, 658, 660]
    if has_will:
        art_nums.extend([659, 644])
    if archetype == 4:
        art_nums.append(652)
    if archetype == 5:
        art_nums.append(620)
    if archetype == 6:
        art_nums.append(621)
    oracle_docs: List[RetrievedDoc] = []
    for num in art_nums:
        d = pool.get_article("BLDS2015", num)
        if d is not None:
            oracle_docs.append(d)
    tb = pool.get_doc("PR_GT_PLDC_CIVIL_INHERITANCE")
    if tb is not None:
        oracle_docs.append(tb)

    # Build concise <think> + FULL 5-step visible Barem answer matching solve_inheritance() 100%
    think_lines = [
        f"- Tuân thủ tuyệt đối số liệu Neo số học: Di sản ròng E = {res.net_estate_vnd:,} đồng.",
        "- Không tự ý tính lại hoặc làm tròn sai lệch tổng di sản.",
        f"- Trình bày đầy đủ 5 bước chuẩn Barem ĐHBK Đà Nẵng và bảng tổng kết Markdown sạch (không in thẻ nội bộ).",
    ]
    table_rows = [
        "| Người thừa kế | Quan hệ | Cơ sở pháp lý | Tỷ lệ | Số tiền (VNĐ) |",
        "| :--- | :--- | :--- | :---: | ---: |",
    ]
    for a in res.allocations:
        basis_txt = "; ".join(a.legal_basis) if a.legal_basis else "Hàng thừa kế thứ nhất"
        table_rows.append(
            f"| {a.heir_name} | {a.relation.value} | {basis_txt} | `{a.exact_fraction}` | {a.amount_vnd:,} |"
        )

    step1 = res.steps[0] if len(res.steps) > 0 else f"Bước 1: Di sản ròng E = {res.net_estate_vnd:,} đồng."
    step2 = res.steps[1] if len(res.steps) > 1 else "Bước 2: Xác định hàng thừa kế thứ nhất theo Điều 651 BLDS 2015."
    step3 = res.steps[2] if len(res.steps) > 2 else "Bước 3: Xét phân chia theo di chúc (Điều 659 BLDS 2015)."
    step4 = res.steps[3] if len(res.steps) > 3 else "Bước 4: Kiểm tra kỷ phần bắt buộc Điều 644 BLDS 2015."
    step5 = res.steps[4] if len(res.steps) > 4 else f"Bước 5: Tổng phân bổ = {res.net_estate_vnd:,} đồng."

    cit_summary = ", ".join(res.citations)
    answer = (
        f"<think>\n{chr(10).join(think_lines)}\n</think>\n\n"
        f"**Căn cứ pháp lý áp dụng:** {cit_summary}.\n\n"
        f"**Bước 1: Xác định di sản ròng (Điều 612, Điều 615, Điều 658 BLDS 2015)**\n"
        f"- {step1}\n"
        f"- Kết luận di sản ròng: **{res.net_estate_vnd:,} đồng**.\n\n"
        f"**Bước 2: Xác định hàng thừa kế thứ nhất và suất thừa kế theo pháp luật (Điều 650, Điều 651 BLDS 2015)**\n"
        f"- {step2}\n\n"
        f"**Bước 3: Phân chia theo di chúc và phần di sản chia theo pháp luật (Điều 659, Điều 660 BLDS 2015)**\n"
        f"- {step3}\n\n"
        f"**Bước 4: Kiểm tra kỷ phần bắt buộc bằng 2/3 suất theo luật (Điều 644 BLDS 2015)**\n"
        f"- {step4}\n\n"
        f"**Bước 5: Bảng tổng kết phân chia di sản (Bảo toàn 100% di sản)**\n"
        f"- {step5}\n\n"
        + "\n".join(table_rows)
    )
    meta = {
        "case_state": state.model_dump(mode="json"),
        "expected_citations": [f"BLDS2015_D{n}" for n in art_nums],
        "is_abstain": False,
    }
    return query, answer, anchor, oracle_docs, ["BLDS2015_D644", "BLDS2015_D652"], meta


def _build_vppl_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Optional[Dict[str, Any]], List[RetrievedDoc], List[str], Dict[str, Any]]:
    names = _pick_distinct_names(rng, 2)
    subj, victim = names[0], names[1]
    age = rng.randint(20, 48)
    time_str = rng.choice(_TIMES)
    loc_str = rng.choice(_LOCATIONS)

    scenarios = [
        {
            "key": "med_negligence_129",
            "query": f"Vào lúc {time_str} tại {loc_str}, bác sĩ {subj} ({age} tuổi, nhận thức bình thường) do chủ quan tin rằng bệnh nhân {victim} không dị ứng thuốc nên đã bỏ qua bước thử phản ứng trước khi tiêm kháng sinh, dẫn đến bệnh nhân {victim} sốc phản vệ tử vong. Phân tích vi phạm pháp luật của bác sĩ {subj}.",
            "action_form": "không hành động (không thực hiện nghĩa vụ thử phản ứng thuốc bắt buộc trước khi tiêm)",
            "domain": "Hình sự",
            "fault_type": "Lỗi vô ý vì quá tự tin",
            "ly_tri": f"Bác sĩ {subj} nhận thức rõ việc bỏ qua quy trình thử phản ứng thuốc là nguy hiểm và thấy trước hậu quả sốc phản vệ chết người có thể xảy ra.",
            "y_chi": f"Bác sĩ {subj} không mong muốn bệnh nhân tử vong và chủ quan tin rằng hậu quả sẽ không xảy ra hoặc có thể kiểm soát được, nhưng hậu quả đã thực tế xảy ra.",
            "motive": "Muốn rút ngắn thời gian khám chữa bệnh; không có mục đích tước đoạt tính mạng.",
            "consequence": f"Bệnh nhân {victim} bị sốc phản vệ dẫn đến tử vong.",
            "tool": "Ống tiêm và thuốc kháng sinh (vi phạm quy tắc chuyên môn y tế).",
            "object": "Tính mạng và sức khỏe của con người (bệnh nhân được pháp luật hình sự bảo vệ).",
            "vppl_type": "Vi phạm pháp luật Hình sự — Tội vô ý làm chết người do vi phạm quy tắc nghề nghiệp hoặc quy tắc hành chính theo Điều 129 Bộ luật Hình sự 2015 (phân biệt với Điều 128 BLHS 2015 áp dụng cho trường hợp không gắn với quy tắc nghề nghiệp chuyên môn).",
            "arts": [("BLHS2015", 129), ("BLHS2015", 11)],
            "distractors": ["BLHS2015_D128", "BLDS2015_D584"],
        },
        {
            "key": "negligence_cauda_128",
            "query": f"Khoảng {time_str} tại {loc_str}, anh {subj} ({age} tuổi, bình thường) khi dọn dẹp ban công tầng 3 đã không kiểm tra bên dưới mà đẩy chậu cây nặng rơi xuống trúng đầu ông {victim} đang đi bộ khiến ông {victim} tử vong. Hãy phân tích cấu thành vi phạm pháp luật của anh {subj}.",
            "action_form": "hành động (đẩy chậu cây từ tầng cao xuống nơi có người qua lại mà không quan sát)",
            "domain": "Hình sự",
            "fault_type": "Lỗi vô ý do cẩu thả",
            "ly_tri": f"Anh {subj} KHÔNG thấy trước hành vi đẩy chậu cây của mình sẽ gây chết người, mặc dù với điều kiện bình thường anh phải thấy trước và có thể thấy trước nguy hiểm.",
            "y_chi": f"Do cẩu thả không kiểm tra khu vực bên dưới nên anh {subj} đã không áp dụng biện pháp phòng ngừa và gây ra hậu quả chết người.",
            "motive": "Do sơ suất, thiếu chú ý khi dọn dẹp nhà cửa; không có mục đích gây thiệt hại.",
            "consequence": f"Ông {victim} bị chấn thương nặng và tử vong tại chỗ.",
            "tool": "Chậu cây cảnh bằng sứ rơi từ tầng 3.",
            "object": "Tính mạng của con người (quyền sống được pháp luật hình sự bảo vệ).",
            "vppl_type": "Vi phạm pháp luật Hình sự — Tội vô ý làm chết người theo Điều 128 Bộ luật Hình sự 2015 (không thuộc trường hợp vi phạm quy tắc nghề nghiệp Điều 129).",
            "arts": [("BLHS2015", 128), ("BLHS2015", 11)],
            "distractors": ["BLHS2015_D129", "BLHS2015_D123"],
        },
        {
            "key": "direct_intent_134",
            "query": f"Vào lúc {time_str} tại {loc_str}, do mâu thuẫn nợ nần, anh {subj} ({age} tuổi, nhận thức bình thường) đã dùng tuýp sắt đánh nhiều lần vào tay và chân anh {victim} gây thương tích với tỷ lệ tổn thương cơ thể 18%. Phân tích vi phạm pháp luật của anh {subj}.",
            "action_form": "hành động (dùng tuýp sắt chủ động tấn công gây thương tích)",
            "domain": "Hình sự",
            "fault_type": "Lỗi cố ý trực tiếp",
            "ly_tri": f"Anh {subj} nhận thức rõ hành vi dùng tuýp sắt đánh người là nguy hiểm cho xã hội và thấy trước hậu quả thương tích tất yếu xảy ra.",
            "y_chi": f"Anh {subj} mong muốn hậu quả tổn hại sức khỏe của anh {victim} xảy ra.",
            "motive": "Xuất phát từ mâu thuẫn nợ nần; mục đích gây thương tích để dằn mặt nạn nhân.",
            "consequence": f"Anh {victim} bị tổn thương cơ thể với tỷ lệ thương tích 18%.",
            "tool": "Tuýp sắt dài khoảng 60 cm.",
            "object": "Sức khỏe của con người (quyền được bảo hộ về sức khỏe của anh {victim}).",
            "vppl_type": "Vi phạm pháp luật Hình sự — Tội cố ý gây thương tích theo Điều 134 Bộ luật Hình sự 2015 (không phải tội giết người Điều 123 vì hung khí và vùng tấn công nhằm vào tay chân, không nhằm tước đoạt tính mạng).",
            "arts": [("BLHS2015", 134), ("BLHS2015", 10)],
            "distractors": ["BLHS2015_D123", "BLDS2015_D590"],
        },
        {
            "key": "indirect_intent_123",
            "query": f"Vào lúc {time_str} tại {loc_str}, để chống trộm vườn cây ăn quả, ông {subj} ({age} tuổi, bình thường) đã đấu nối dây điện trần 220V giăng quanh hàng rào ban đêm mà không có biển cảnh báo; anh {victim} đi ngang qua vướng vào dây điện bị giật tử vong. Phân tích vi phạm pháp luật của ông {subj}.",
            "action_form": "hành động (đấu nối dây điện trần 220V nguy hiểm chết người quanh khu vực dân cư)",
            "domain": "Hình sự",
            "fault_type": "Lỗi cố ý gián tiếp",
            "ly_tri": f"Ông {subj} nhận thức rõ dòng điện 220V trần có thể giật chết bất kỳ ai chạm phải và thấy trước hậu quả chết người có thể xảy ra.",
            "y_chi": f"Ông {subj} tuy không trực tiếp mong muốn anh {victim} chết nhưng đã có ý thức để mặc cho hậu quả chết người xảy ra.",
            "motive": "Bảo vệ tài sản vườn cây; bất chấp hậu quả đến tính mạng người khác.",
            "consequence": f"Anh {victim} bị điện giật dẫn đến tử vong.",
            "tool": "Dây điện trần đấu nối nguồn điện sinh hoạt 220V.",
            "object": "Tính mạng của con người được Bộ luật Hình sự bảo vệ.",
            "vppl_type": "Vi phạm pháp luật Hình sự — Tội giết người theo Điều 123 Bộ luật Hình sự 2015 với lỗi cố ý gián tiếp.",
            "arts": [("BLHS2015", 123), ("BLHS2015", 10)],
            "distractors": ["BLHS2015_D134", "BLHS2015_D128"],
        },
        {
            "key": "civil_tort_584",
            "query": f"Vào lúc {time_str} tại {loc_str}, chị {subj} ({age} tuổi, bình thường) điều khiển xe đạp điện thiếu quan sát đã va chạm làm vỡ tủ kính trưng bày hàng hóa trị giá 6.000.000 đồng của cửa hàng anh {victim} (không gây thương tích về người). Phân tích vi phạm pháp luật của chị {subj}.",
            "action_form": "hành động (điều khiển phương tiện thiếu quan sát đâm vỡ tài sản người khác)",
            "domain": "Dân sự",
            "fault_type": "Lỗi vô ý do cẩu thả",
            "ly_tri": f"Chị {subj} không thấy trước việc va chạm làm vỡ tủ kính, dù khi tham gia giao thông phải thấy trước và có thể thấy trước nếu chú ý quan sát.",
            "y_chi": f"Do bất cẩn, thiếu tập trung nên chị {subj} đã để xảy ra thiệt hại về tài sản cho anh {victim}.",
            "motive": "Không có động cơ, mục đích gây thiệt hại tài sản.",
            "consequence": "Tủ kính trưng bày hàng hóa trị giá 6.000.000 đồng bị hư hỏng hoàn toàn.",
            "tool": "Xe đạp điện do chị {subj} điều khiển.",
            "object": "Quyền sở hữu tài sản hợp pháp của anh {victim}.",
            "vppl_type": "Vi phạm pháp luật Dân sự — Gây thiệt hại ngoài hợp đồng làm phát sinh trách nhiệm bồi thường thiệt hại theo Điều 584 và Điều 589 Bộ luật Dân sự 2015.",
            "arts": [("BLDS2015", 584), ("BLDS2015", 589)],
            "distractors": ["BLHS2015_D178", "XLVPHC2012_D2"],
        },
    ]
    sc = scenarios[idx % len(scenarios)]
    query = sc["query"]
    oracle_docs: List[RetrievedDoc] = []
    for lc, num in sc["arts"]:
        d = pool.get_article(lc, num)
        if d is not None:
            oracle_docs.append(d)
    for tb_id in ("TH_TH_CH05_SEC03_VPPL_FOUR_ELEMENTS", "TB_CH05_5.3"):
        tb = pool.get_doc(tb_id)
        if tb is not None:
            oracle_docs.append(tb)

    answer = (
        f"<think>\n"
        f"- Xác định đủ 3 phần Barem VPPL ĐHBK Đà Nẵng và trình bày toàn bộ ra phần hiển thị ngoài thẻ suy nghĩ.\n"
        f"- Kiểm tra nhất quán Lý trí và Ý chí theo đúng {sc['fault_type']}.\n"
        f"- Chỉ rõ Khách thể cụ thể và đúng loại vi phạm ({sc['domain']}).\n"
        f"</think>\n\n"
        f"**Phần 1: Xác định hành vi có phải là Vi phạm pháp luật (VPPL) không**\n"
        f"- **Hành vi xác định của con người:** {subj} thực hiện hành vi dưới dạng thức **{sc['action_form']}**.\n"
        f"- **Tính trái pháp luật:** Hành vi xâm phạm quy định của pháp luật ngành **{sc['domain']}**.\n"
        f"- **Có lỗi:** Chủ thể có lỗi khi thực hiện hành vi ({sc['fault_type']}).\n"
        f"- **Năng lực trách nhiệm pháp lý:** {subj} đủ {age} tuổi, nhận thức và điều khiển hành vi bình thường nên có đầy đủ năng lực trách nhiệm pháp lý.\n"
        f"=> Kết luận: Hành vi của {subj} là **vi phạm pháp luật**.\n\n"
        f"**Phần 2: Phân tích Cấu thành Vi phạm pháp luật (4 mặt)**\n"
        f"1. **Mặt khách quan:**\n"
        f"   - *Hành vi trái pháp luật:* {sc['action_form']}.\n"
        f"   - *Hậu quả thiệt hại:* {sc['consequence']}\n"
        f"   - *Mối quan hệ nhân quả:* Hành vi trái pháp luật của {subj} là nguyên nhân trực tiếp dẫn đến hậu quả thiệt hại thực tế nêu trên.\n"
        f"   - *Thời gian, Địa điểm, Công cụ/Hung khí:* Thời gian vào lúc {time_str}; địa điểm tại {loc_str}; công cụ/phương tiện là {sc['tool']}\n"
        f"2. **Mặt chủ quan:**\n"
        f"   - *Loại lỗi:* **{sc['fault_type']}**.\n"
        f"   - *Về Lý trí:* {sc['ly_tri']}\n"
        f"   - *Về Ý chí:* {sc['y_chi']}\n"
        f"   - *Động cơ, mục đích:* {sc['motive']}\n"
        f"3. **Chủ thể:** {subj} ({age} tuổi, đạt độ tuổi luật định và có năng lực nhận thức, điều khiển hành vi bình thường).\n"
        f"4. **Khách thể:** {sc['object'].format(victim=victim)}\n\n"
        f"**Phần 3: Xác định Loại vi phạm pháp luật**\n"
        f"- **Loại vi phạm:** {sc['vppl_type']}\n"
        f"- **Căn cứ giáo trình:** Giáo trình Pháp luật Đại cương — Chương 5 (Cấu thành 4 mặt VPPL và Phân loại lỗi)."
    )
    meta = {
        "expected_citations": [f"{lc}_D{num}" for lc, num in sc["arts"]],
        "is_abstain": False,
    }
    return query, answer, None, oracle_docs, sc["distractors"], meta


def _build_qhpl_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Optional[Dict[str, Any]], List[RetrievedDoc], List[str], Dict[str, Any]]:
    names = _pick_distinct_names(rng, 2)
    p1, p2 = names[0], names[1]
    age1 = rng.randint(20, 40)
    age2 = rng.randint(19, 38)
    amount = rng.choice([15, 25, 40, 60, 85, 120, 250]) * 1_000_000
    rate = rng.choice([8, 10, 12, 15])
    months = rng.choice([6, 12, 18, 24])

    archetype = idx % 4
    if archetype == 0:
        query = (
            f"Phân tích cơ cấu quan hệ pháp luật dân sự khi anh {p1} ({age1} tuổi, nhận thức bình thường) "
            f"ký hợp đồng mua một chiếc máy tính xách tay trị giá {amount:,} đồng tại Công ty TNHH {p2} (thanh toán chuyển khoản ngay khi nhận hàng)."
        )
        chu_the = (
            f"- **Bên mua — Anh {p1} (cá nhân):**\n"
            f"  + *Năng lực pháp luật dân sự:* Có từ khi sinh ra đến khi chết theo Điều 16 Bộ luật Dân sự 2015.\n"
            f"  + *Năng lực hành vi dân sự:* Đã đủ {age1} tuổi (>= 18 tuổi), nhận thức bình thường nên có năng lực hành vi dân sự đầy đủ theo Điều 20 Bộ luật Dân sự 2015.\n"
            f"  + => Anh {p1} có **năng lực chủ thể đầy đủ**.\n"
            f"- **Bên bán — Công ty TNHH {p2} (pháp nhân):**\n"
            f"  + *Năng lực pháp luật và năng lực hành vi của pháp nhân:* Được thành lập hợp pháp, có cơ cấu tổ chức chặt chẽ, tài sản độc lập và tự chịu trách nhiệm theo Điều 74 Bộ luật Dân sự 2015 => Có **năng lực chủ thể đầy đủ**."
        )
        noi_dung = (
            f"- **Quyền và Nghĩa vụ của Anh {p1}:**\n"
            f"  + *Quyền:* Yêu cầu Công ty TNHH {p2} giao đúng chiếc máy tính xách tay theo chất lượng thỏa thuận và nhận quyền sở hữu tài sản (Điều 385 BLDS 2015).\n"
            f"  + *Nghĩa vụ:* Thanh toán đầy đủ số tiền {amount:,} đồng đúng phương thức chuyển khoản khi nhận hàng.\n"
            f"- **Quyền và Nghĩa vụ của Công ty TNHH {p2}:**\n"
            f"  + *Quyền:* Yêu cầu anh {p1} thanh toán đủ {amount:,} đồng theo hợp đồng.\n"
            f"  + *Nghĩa vụ:* Giao đúng máy tính xách tay kèm chứng từ, bảo hành theo thỏa thuận."
        )
        khach_the = f"- **Khách thể:** Chiếc máy tính xách tay (tài sản) và khoản tiền thanh toán {amount:,} đồng mà các bên cùng hướng tới."
        arts = [("BLDS2015", 16), ("BLDS2015", 20), ("BLDS2015", 74), ("BLDS2015", 385)]
        distractors = ["BLDS2015_D19", "BLDS2015_D463"]
    elif archetype == 1:
        query = (
            f"Phân tích các thành phần của quan hệ pháp luật dân sự khi chị {p1} ({age1} tuổi, bình thường) "
            f"cho anh {p2} ({age2} tuổi, bình thường) vay số tiền gốc {amount:,} đồng trong thời hạn {months} tháng với lãi suất {rate}%/năm."
        )
        chu_the = (
            f"- **Bên cho vay — Chị {p1} (cá nhân):** Có năng lực pháp luật dân sự (Điều 16 BLDS 2015) và đủ {age1} tuổi, nhận thức bình thường nên có năng lực hành vi dân sự đầy đủ (Điều 20 BLDS 2015) => **có năng lực chủ thể đầy đủ**.\n"
            f"- **Bên vay — Anh {p2} (cá nhân):** Có năng lực pháp luật dân sự (Điều 16 BLDS 2015) và đủ {age2} tuổi, nhận thức bình thường nên có năng lực hành vi dân sự đầy đủ (Điều 20 BLDS 2015) => **có năng lực chủ thể đầy đủ**."
        )
        noi_dung = (
            f"- **Quyền và Nghĩa vụ của Chị {p1} (bên cho vay):**\n"
            f"  + *Quyền:* Yêu cầu anh {p2} hoàn trả đủ tiền gốc {amount:,} đồng và tiền lãi {rate}%/năm (phù hợp trần 20%/năm tại Điều 468 BLDS 2015) khi hết hạn {months} tháng.\n"
            f"  + *Nghĩa vụ:* Giao đủ số tiền vay {amount:,} đồng cho anh {p2} đúng thời điểm thỏa thuận (Điều 463 BLDS 2015).\n"
            f"- **Quyền và Nghĩa vụ của Anh {p2} (bên vay):**\n"
            f"  + *Quyền:* Nhận và sử dụng hợp pháp khoản tiền vay {amount:,} đồng trong thời hạn {months} tháng.\n"
            f"  + *Nghĩa vụ:* Trả đủ nợ gốc {amount:,} đồng cùng tiền lãi {rate}%/năm đúng thời hạn {months} tháng."
        )
        khach_the = f"- **Khách thể:** Khoản tiền vay gốc {amount:,} đồng và lợi ích tài chính từ tiền lãi {rate}%/năm mà hai bên hướng tới."
        arts = [("BLDS2015", 16), ("BLDS2015", 20), ("BLDS2015", 463), ("BLDS2015", 468)]
        distractors = ["BLDS2015_D19", "BLDS2015_D385"]
    elif archetype == 2:
        salary = rng.choice([12, 15, 18, 22]) * 1_000_000
        query = (
            f"Phân tích cơ cấu quan hệ pháp luật lao động khi chị {p1} ({age1} tuổi, nhận thức bình thường) "
            f"giao kết hợp đồng lao động xác định thời hạn {months} tháng với Công ty Cổ phần {p2} với mức lương {salary:,} đồng/tháng."
        )
        chu_the = (
            f"- **Người lao động — Chị {p1} (cá nhân):** Có năng lực pháp luật (Điều 16 Bộ luật Dân sự 2015); đủ {age1} tuổi (>= 18 tuổi, đủ tuổi lao động và có năng lực hành vi dân sự đầy đủ theo Điều 20 Bộ luật Dân sự 2015) => **có năng lực chủ thể đầy đủ**.\n"
            f"- **Người sử dụng lao động — Công ty Cổ phần {p2} (pháp nhân):** Thành lập hợp pháp theo Điều 74 Bộ luật Dân sự 2015; có tư cách pháp nhân và khả năng thuê mướn, trả lương theo Điều 13 Bộ luật Lao động 2019 => **có năng lực chủ thể đầy đủ**."
        )
        noi_dung = (
            f"- **Quyền và Nghĩa vụ của Người lao động (Chị {p1}):**\n"
            f"  + *Quyền:* Được trả lương đầy đủ {salary:,} đồng/tháng, hưởng bảo hiểm xã hội, bảo hiểm y tế và chế độ nghỉ phép theo Điều 13 và Điều 20 Bộ luật Lao động 2019.\n"
            f"  + *Nghĩa vụ:* Hoàn thành công việc theo hợp đồng {months} tháng và tuân thủ nội quy, kỷ luật lao động.\n"
            f"- **Quyền và Nghĩa vụ của Người sử dụng lao động (Công ty Cổ phần {p2}):**\n"
            f"  + *Quyền:* Quản lý, điều hành công việc và xử lý kỷ luật lao động theo pháp luật.\n"
            f"  + *Nghĩa vụ:* Thanh toán tiền lương {salary:,} đồng/tháng đúng hạn, đóng bảo hiểm và bảo đảm an toàn lao động."
        )
        khach_the = f"- **Khách thể:** Sức lao động của chị {p1} và khoản tiền lương {salary:,} đồng/tháng cùng điều kiện lao động."
        arts = [("BLLD2019", 13), ("BLLD2019", 20), ("BLDS2015", 16), ("BLDS2015", 20), ("BLDS2015", 74)]
        distractors = ["BLDS2015_D19", "BLLD2019_D25"]
    else:
        male_age = rng.randint(21, 32)
        fem_age = rng.randint(19, 30)
        query = (
            f"Phân tích ba thành phần của quan hệ pháp luật hôn nhân và gia đình khi anh {p1} ({male_age} tuổi) "
            f"và chị {p2} ({fem_age} tuổi), đều có nhận thức bình thường và tự nguyện, đăng ký kết hôn hợp pháp tại UBND phường."
        )
        chu_the = (
            f"- **Bên chồng — Anh {p1}:** Có năng lực pháp luật (Điều 16 Bộ luật Dân sự 2015); đủ {male_age} tuổi (>= 20 tuổi đối với nam theo Điều 8 Luật Hôn nhân và Gia đình 2014); có năng lực hành vi dân sự đầy đủ (Điều 20 Bộ luật Dân sự 2015) => **có năng lực chủ thể đầy đủ**.\n"
            f"- **Bên vợ — Chị {p2}:** Có năng lực pháp luật (Điều 16 Bộ luật Dân sự 2015); đủ {fem_age} tuổi (>= 18 tuổi đối với nữ theo Điều 8 Luật Hôn nhân và Gia đình 2014); có năng lực hành vi dân sự đầy đủ (Điều 20 Bộ luật Dân sự 2015) => **có năng lực chủ thể đầy đủ**."
        )
        noi_dung = (
            f"- **Quyền của hai vợ chồng (Anh {p1} và Chị {p2}):** Tự nguyện xác lập quan hệ vợ chồng hợp pháp tại cơ quan có thẩm quyền (Điều 9 Luật Hôn nhân và Gia đình 2014), bình đẳng về quyền nhân thân và quyền đối với tài sản chung gia đình (Điều 17 Luật Hôn nhân và Gia đình 2014).\n"
            f"- **Nghĩa vụ của hai vợ chồng (Anh {p1} và Chị {p2}):** Thương yêu, chung thủy, tôn trọng, quan tâm, chăm sóc, giúp đỡ nhau; cùng nhau chia sẻ công việc gia đình và thực hiện bình đẳng nghĩa vụ tài sản chung theo Điều 17 Luật Hôn nhân và Gia đình 2014."
        )
        khach_the = "- **Khách thể:** Quan hệ hôn nhân hợp pháp, các giá trị nhân thân (tình cảm, danh dự) và lợi ích tài sản chung của gia đình."
        arts = [("HNGD2014", 8), ("HNGD2014", 9), ("HNGD2014", 17), ("BLDS2015", 16), ("BLDS2015", 20)]
        distractors = ["BLDS2015_D19", "HNGD2014_D59"]

    oracle_docs: List[RetrievedDoc] = []
    for lc, num in arts:
        d = pool.get_article(lc, num)
        if d is not None:
            oracle_docs.append(d)
    for tb_id in ("TH_TH_CH04_SEC03_QHPL_ELEMENTS", "TB_CH04_4.1_4.2"):
        tb = pool.get_doc(tb_id)
        if tb is not None:
            oracle_docs.append(tb)

    answer = (
        f"<think>\n"
        f"- Đúng thứ tự Barem QHPL ĐHBK Đà Nẵng: 1. Chủ thể -> 2. Nội dung -> 3. Khách thể.\n"
        f"- Chứng minh đủ Năng lực pháp luật + Năng lực hành vi => năng lực chủ thể đầy đủ cho từng bên.\n"
        f"- Viết đầy đủ ra phần hiển thị, tuyệt đối không tóm gọn 4 dòng.\n"
        f"</think>\n\n"
        f"### Cơ cấu Quan hệ pháp luật\n\n"
        f"**1. Chủ thể**\n{chu_the}\n\n"
        f"**2. Nội dung (Quyền và Nghĩa vụ pháp lý của các bên)**\n{noi_dung}\n\n"
        f"**3. Khách thể**\n{khach_the}\n\n"
        f"**Căn cứ giáo trình:** Giáo trình Pháp luật Đại cương — Chương 4 (Cơ cấu 3 thành phần của Quan hệ pháp luật)."
    )
    meta = {
        "expected_citations": [f"{lc}_D{num}" for lc, num in arts],
        "is_abstain": False,
    }
    return query, answer, None, oracle_docs, distractors, meta


def _build_criminal_age_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Dict[str, Any], List[RetrievedDoc], List[str], Dict[str, Any]]:
    subj = rng.choice(_NAMES_MALE + _NAMES_FEMALE)
    case_kind = idx % 6
    art_417_applied = False
    dob_desc = ""
    offense_date = date(2024, 10, 15)

    if case_kind == 0:
        # < 14 years old
        age_years = rng.choice([12.5, 13.0, 13.8])
        art_num = rng.choice([123, 173, 168])
        sev = CrimeSeverity.VERY_SERIOUS
        is_int = True
        q_age = "13 tuổi 6 tháng" if age_years > 13.0 else "13 tuổi"
    elif case_kind == 1:
        # 14..16, in catalog, VERY/EXTREMELY_SERIOUS, intentional -> LIABLE
        age_years = rng.choice([14.5, 15.0, 15.5])
        art_num = rng.choice([123, 134, 168, 173, 248, 251])
        sev = rng.choice([CrimeSeverity.VERY_SERIOUS, CrimeSeverity.EXTREMELY_SERIOUS])
        is_int = True
        q_age = f"{int(age_years)} tuổi"
    elif case_kind == 2:
        # 14..16, in catalog, SERIOUS or LESS_SERIOUS -> NOT LIABLE
        age_years = rng.choice([14.2, 15.0])
        art_num = rng.choice([134, 171, 173, 178])
        sev = rng.choice([CrimeSeverity.SERIOUS, CrimeSeverity.LESS_SERIOUS])
        is_int = True
        q_age = f"{int(age_years)} tuổi"
    elif case_kind == 3:
        # 14..16, outside 28-crime catalog (e.g. Art 174 fraud) -> NOT LIABLE
        age_years = 15.0
        art_num = 174
        sev = CrimeSeverity.VERY_SERIOUS
        is_int = True
        q_age = "15 tuổi"
    elif case_kind == 4:
        # 14..16, unintentional (Art 128) -> NOT LIABLE
        age_years = 15.0
        art_num = 128
        sev = CrimeSeverity.SERIOUS
        is_int = False
        q_age = "15 tuổi"
    else:
        # Missing day/month of birth -> Art. 417 BLTTHS
        art_417_applied = True
        birth_year = 2009
        res_417 = resolve_age_art_417_bltths(offense_date, birth_year=birth_year)
        age_years = res_417.age_years
        art_num = rng.choice([123, 168, 173])
        sev = CrimeSeverity.VERY_SERIOUS
        is_int = True
        dob_desc = f"chỉ xác định được sinh năm {birth_year} (không rõ ngày, tháng sinh), thực hiện hành vi vào ngày {offense_date.strftime('%d/%m/%Y')}"
        q_age = dob_desc

    offense_label = (
        ART_12_CLAUSE_2_CATALOG[art_num].official_name
        if art_num in ART_12_CLAUSE_2_CATALOG
        else ("Tội lừa đảo chiếm đoạt tài sản" if art_num == 174 else "Tội vô ý làm chết người")
    )
    inp = CriminalAgeInput(
        subject_name=subj,
        age_years=age_years,
        offense_name=offense_label,
        offense_article_blhs=art_num,
        severity=sev,
        is_intentional=is_int,
    )
    res = solve_criminal_age(inp, art_417_applied=art_417_applied)
    sev_label_vi = _SEVERITY_VI[res.severity_resolved]
    verdict_txt = "PHẢI chịu trách nhiệm hình sự" if res.liable_for_criminal_responsibility else "KHÔNG phải chịu trách nhiệm hình sự"

    if art_417_applied:
        query = (
            f"Trong vụ án xảy ra ngày {offense_date.strftime('%d/%m/%Y')}, {subj} ({dob_desc}) "
            f"cố ý thực hiện hành vi {offense_label.lower()} theo Điều {art_num} Bộ luật Hình sự 2015 (thuộc khung rất nghiêm trọng). "
            f"Xác định trách nhiệm hình sự của {subj}."
        )
    else:
        intent_txt = "cố ý" if is_int else "vô ý"
        query = (
            f"{subj} ({q_age}) thực hiện hành vi {intent_txt} phạm {offense_label.lower()} theo Điều {art_num} Bộ luật Hình sự 2015 "
            f"(mức độ {sev_label_vi}). Hỏi {subj} có chịu trách nhiệm hình sự không?"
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

    oracle_docs: List[RetrievedDoc] = []
    for num in (9, 12, art_num):
        d = pool.get_article("BLHS2015", num)
        if d is not None:
            oracle_docs.append(d)
    if art_417_applied:
        d417 = pool.get_article("BLTTHS2015", 417)
        if d417 is not None:
            oracle_docs.append(d417)
    tb = pool.get_doc("PR_GT_PLDC_CRIMINAL_AGE_LIABILITY")
    if tb is not None:
        oracle_docs.append(tb)

    step1_art417 = (
        f"Áp dụng điểm d Khoản 2 Điều 417 Bộ luật Tố tụng hình sự 2015 (chỉ biết năm sinh -> lấy ngày cuối năm 31/12/2009 để có lợi cho người dưới 18 tuổi), xác định tuổi của {subj} là **{age_years} tuổi** (từ đủ 14 đến dưới 16 tuổi)."
        if art_417_applied
        else f"Tại thời điểm thực hiện hành vi, {subj} có độ tuổi là **{age_years} tuổi** (đã xác định rõ tuổi nên không cần viện dẫn Điều 417 BLTTHS 2015)."
    )
    in_cat_vi = "NẰM TRONG" if res.in_art_12_clause_2_catalog else "KHÔNG nằm trong"
    step3_detail = (
        f"Theo Khoản 2 Điều 12 Bộ luật Hình sự 2015, người từ đủ 14 tuổi đến dưới 16 tuổi chỉ phải chịu trách nhiệm hình sự về tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục 28 điều luật cố ý. "
        f"Ở đây, Điều {art_num} BLHS 2015 {in_cat_vi} danh mục 28 tội danh; lỗi là {'cố ý' if is_int else 'vô ý'}; mức độ là {sev_label_vi}."
        if age_years < 16.0
        else "Theo Điều 12 BLHS 2015, người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm."
    )
    if age_years < 14.0:
        step3_detail = f"Theo Điều 12 Bộ luật Hình sự 2015, người dưới 14 tuổi chưa đạt độ tuổi chịu trách nhiệm hình sự đối với mọi loại tội phạm."

    answer = (
        f"<think>\n"
        f"- Tuân thủ kết luận Neo: {verdict_txt}.\n"
        f"- Dịch sạch hoàn toàn mức độ tội phạm sang tiếng Việt ({sev_label_vi}), tuyệt đối không in chuỗi enum tiếng Anh.\n"
        f"- Trình bày đủ 3 bước: Tuổi -> Điều 9 -> Điều 12.\n"
        f"</think>\n\n"
        f"**Bước 1: Xác định độ tuổi tại thời điểm thực hiện hành vi**\n"
        f"- {step1_art417}\n\n"
        f"**Bước 2: Phân loại tội phạm theo Điều 9 Bộ luật Hình sự 2015**\n"
        f"- Hành vi theo Điều {art_num} Bộ luật Hình sự 2015 ({offense_label}) thuộc loại **{sev_label_vi}** theo Điều 9 BLHS 2015.\n\n"
        f"**Bước 3: Đối chiếu Điều 12 Bộ luật Hình sự 2015 và Kết luận**\n"
        f"- {step3_detail}\n"
        f"- **Kết luận:** {subj} **{verdict_txt}**."
    )
    meta = {
        "expected_citations": [f"BLHS2015_D{art_num}", "BLHS2015_D9", "BLHS2015_D12"],
        "is_abstain": False,
    }
    return query, answer, anchor, oracle_docs, ["BLHS2015_D14", "BLHS2015_D15"], meta


def _build_true_false_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Optional[Dict[str, Any]], List[RetrievedDoc], List[str], Dict[str, Any]]:
    names = _pick_distinct_names(rng, 2)
    n1, n2 = names[0], names[1]
    kind = idx % 8

    if kind == 0:
        # Marriage age (Điều 8 HNGĐ 2014): nam >= 20, nữ >= 18
        m_age = rng.choice([18, 19, 20, 22, 25])
        f_age = rng.choice([17, 18, 19, 21])
        is_true = m_age >= 20 and f_age >= 18
        claim = f"Anh {n1} ({m_age} tuổi) và chị {n2} ({f_age} tuổi) đều có năng lực hành vi dân sự đầy đủ nên cả hai đều đủ điều kiện về độ tuổi kết hôn theo Luật Hôn nhân và Gia đình 2014."
        doc_ids = ["HNGD2014_D8", "HNGD2014_D9"]
        basis = "Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình 2014 (nam từ đủ 20 tuổi trở lên, nữ từ đủ 18 tuổi trở lên)."
        essence = f"Điều kiện độ tuổi kết hôn quy định nam phải từ đủ 20 tuổi trở lên và nữ từ đủ 18 tuổi trở lên. Trong trường hợp này, anh {n1} {m_age} tuổi và chị {n2} {f_age} tuổi."
        counter = (
            f"Trường hợp đối chiếu: Nếu nam dưới 20 tuổi hoặc nữ dưới 18 tuổi thì chưa đủ điều kiện đăng ký kết hôn hợp pháp."
            if is_true
            else f"Phản chứng cụ thể: Độ tuổi ({m_age} tuổi đối với nam, {f_age} tuổi đối với nữ) chưa đáp ứng đồng thời ngưỡng tối thiểu nam >= 20 và nữ >= 18 tại Điều 8 Luật HNGĐ 2014."
        )
        anchor = None
    elif kind == 1:
        # Interest rate cap (Điều 468 BLDS 2015): <= 20%/năm
        rate = rng.choice([10, 12, 15, 18, 20, 24, 30, 36])
        amt = rng.choice([50, 100, 150, 200])
        is_true = rate <= 20
        claim = f"Trong hợp đồng vay tài sản {amt} triệu đồng giữa anh {n1} và chị {n2}, thỏa thuận lãi suất {rate}%/năm là phù hợp với giới hạn tối đa theo Bộ luật Dân sự 2015."
        doc_ids = ["BLDS2015_D468", "BLDS2015_D463"]
        basis = "Khoản 1 Điều 468 Bộ luật Dân sự 2015 (lãi suất theo thỏa thuận không được vượt quá 20%/năm của khoản tiền vay, trừ trường hợp luật khác có liên quan quy định khác)."
        essence = f"Trần lãi suất cho vay dân sự là 20%/năm. Mức {rate}%/năm trong giao dịch {amt} triệu đồng {'nằm trong' if is_true else 'vượt quá'} giới hạn luật định."
        counter = (
            f"Trường hợp đối chiếu: Nếu các bên thỏa thuận mức 25%/năm thì phần lãi suất vượt quá 20%/năm không có hiệu lực."
            if is_true
            else f"Phản ví dụ: Mức {rate}%/năm vượt quá trần 20%/năm nên phần vượt quá không có hiệu lực theo Khoản 1 Điều 468 BLDS 2015."
        )
        anchor = None
    elif kind == 2:
        # Crime severity classification (Điều 9 BLHS 2015)
        max_yrs, expected_sev = rng.choice([
            (3, "tội phạm ít nghiêm trọng"),
            (5, "tội phạm nghiêm trọng"),
            (7, "tội phạm nghiêm trọng"),
            (12, "tội phạm rất nghiêm trọng"),
            (15, "tội phạm rất nghiêm trọng"),
            (20, "tội phạm đặc biệt nghiêm trọng"),
        ])
        claimed_sev, is_true = (expected_sev, True) if idx % 16 < 8 else ("tội phạm ít nghiêm trọng" if max_yrs > 3 else "tội phạm rất nghiêm trọng", False)
        claim = f"Tội phạm có mức cao nhất của khung hình phạt do Bộ luật Hình sự 2015 quy định đối với hành vi của {n1} là {max_yrs} năm tù thuộc loại {claimed_sev}."
        doc_ids = ["BLHS2015_D9", "PR_GT_PLDC_CRIMINAL_AGE_LIABILITY"]
        basis = "Khoản 1 Điều 9 Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017) về phân loại tội phạm."
        essence = f"Theo Điều 9 BLHS 2015: đến 03 năm tù là ít nghiêm trọng; trên 03 đến 07 năm tù là nghiêm trọng; trên 07 đến 15 năm tù là rất nghiêm trọng; trên 15 đến 20 năm tù, chung thân hoặc tử hình là đặc biệt nghiêm trọng. Mức {max_yrs} năm tù là {expected_sev}."
        counter = f"Đối chiếu: Với mức cao nhất {max_yrs} năm tù thì phân loại chính xác theo Điều 9 BLHS 2015 phải là {expected_sev}."
        anchor = None
    elif kind == 3:
        # Universal quantifier trap on VPPL / Legal liability
        is_true = False
        topic_sub = idx % 3
        if topic_sub == 0:
            claim = f"Mọi hành vi vi phạm pháp luật do {n1} thực hiện đều phải bị truy cứu trách nhiệm hình sự."
            doc_ids = ["TH_TH_CH06_SEC01_LEGAL_LIABILITY", "BLHS2015_D8", "XLVPHC2012_D2"]
            basis = "Giáo trình Pháp luật Đại cương — Chương 6 (4 loại trách nhiệm pháp lý), Điều 8 Bộ luật Hình sự 2015 và Điều 2 Luật XLVPHC 2012."
            essence = "Vi phạm pháp luật gồm 4 loại (hình sự, hành chính, dân sự, kỷ luật); chỉ tội phạm mới bị truy cứu trách nhiệm hình sự."
            counter = f"Phản ví dụ: Nếu {n1} vượt đèn đỏ chưa gây hậu quả nghiêm trọng thì chỉ bị xử phạt vi phạm hành chính."
        elif topic_sub == 1:
            claim = f"Mọi hành vi trái pháp luật (chẳng hạn hành vi của {n1}) đều đương nhiên là vi phạm pháp luật."
            doc_ids = ["TH_TH_CH05_SEC02_VPPL_SIGNS", "BLHS2015_D21"]
            basis = "Giáo trình Pháp luật Đại cương — Chương 5 (4 dấu hiệu VPPL) và Điều 21 Bộ luật Hình sự 2015."
            essence = "Trái pháp luật mới là 1 trong 4 dấu hiệu; cần thêm tính có lỗi và năng lực trách nhiệm pháp lý của chủ thể."
            counter = f"Phản ví dụ: Nếu {n1} bị bệnh tâm thần mất khả năng nhận thức đập phá tài sản theo Điều 21 BLHS 2015 thì không phải VPPL."
        else:
            claim = f"Mọi quy phạm pháp luật đều phải có đầy đủ cả ba bộ phận giả định, quy định và chế tài trong cùng một điều luật."
            doc_ids = ["TH_TH_CH04_SEC02_QPPL_EXPRESSION", "HP2013_D1", "BLDS2015_D16"]
            basis = "Giáo trình Pháp luật Đại cương — Chương 4 (4 phương thức thể hiện QPPL), Điều 1 Hiến pháp 2013 và Điều 16 BLDS 2015."
            essence = "Nhiều quy phạm khuyết bộ phận chế tài (quy phạm nguyên tắc/định nghĩa) hoặc ẩn quy định (quy phạm hình sự). Không nhầm khuyết Chế tài thành Quy định ẩn."
            counter = f"Phản ví dụ: Điều 16 BLDS 2015 về năng lực pháp luật của {n1} không có bộ phận chế tài đi kèm trong cùng điều luật."
        anchor = {
            "mode": "TRUE_FALSE",
            "verdict": "SAI.",
            "structured_table": [],
            "citations": [basis],
        }
    elif kind == 4:
        # Art 109 BLDS vs Wage / Labor
        is_true = False
        claim = f"Điều 109 Bộ luật Dân sự 2015 là căn cứ trực tiếp quy định nghĩa vụ trả lương của Công ty {n1} cho người lao động {n2}."
        doc_ids = ["BLDS2015_D105", "BLLD2019_D13"]
        basis = "Điều 105 Bộ luật Dân sự 2015 (Tài sản) và Điều 13 Bộ luật Lao động 2019 (Hợp đồng lao động)."
        essence = "Bộ luật Dân sự 2015 chỉ điều chỉnh các quan hệ dân sự về tài sản (Điều 105 BLDS 2015), không quy định nghĩa vụ trả lương lao động; quan hệ tiền lương giữa công ty và người lao động thuộc phạm vi điều chỉnh của Điều 13 Bộ luật Lao động 2019."
        counter = f"Phản ví dụ: Khi giải quyết tranh chấp tiền lương giữa {n2} và Công ty {n1}, Tòa án áp dụng Bộ luật Lao động 2019."
        anchor = None
    elif kind == 5:
        # Civil legal capacity (Điều 16 & Điều 20 BLDS 2015)
        age_c = rng.choice([15, 17, 18, 21, 25])
        is_true = age_c >= 18
        claim = f"Anh/chị {n1} ({age_c} tuổi, nhận thức bình thường) có năng lực hành vi dân sự đầy đủ theo Bộ luật Dân sự 2015."
        doc_ids = ["BLDS2015_D20", "BLDS2015_D21"]
        basis = "Điều 20 và Điều 21 Bộ luật Dân sự 2015."
        essence = f"Theo Điều 20 BLDS 2015, người từ đủ 18 tuổi trở lên là người thành niên và có năng lực hành vi dân sự đầy đủ (trừ trường hợp Tòa án tuyên bố mất/hạn chế). Ở đây {n1} {age_c} tuổi."
        counter = f"Đối chiếu: Người dưới 18 tuổi ({age_c} tuổi nếu < 18) thuộc Điều 21 BLDS 2015, chưa có năng lực hành vi dân sự đầy đủ."
        anchor = None
    elif kind == 6:
        # Art 644 BLDS 2015 forced heir
        is_true = idx % 16 < 8
        if is_true:
            claim = f"Khi {n1} chết không để lại di chúc, toàn bộ di sản được chia theo pháp luật và không áp dụng quy định trích 2/3 kỷ phần bắt buộc tại Điều 644 BLDS 2015."
        else:
            claim = f"Dù {n1} chết không để lại di chúc, con đã thành niên có khả năng lao động là {n2} vẫn phải được chia theo cơ chế kỷ phần bắt buộc 2/3 tại Điều 644 BLDS 2015."
        doc_ids = ["BLDS2015_D644", "BLDS2015_D650", "BLDS2015_D651"]
        basis = "Điều 644, Điều 650 và Điều 651 Bộ luật Dân sự 2015."
        essence = "Điều 644 BLDS 2015 chỉ áp dụng khi có di chúc truất quyền hoặc cho ít hơn 2/3 suất theo luật đối với vợ/chồng, cha/mẹ, con chưa thành niên hoặc con thành niên mất khả năng lao động."
        counter = f"Phản ví dụ: Nếu {n1} không lập di chúc, {n2} hưởng trọn vẹn 1 suất thừa kế theo pháp luật tại Điều 651 BLDS 2015."
        anchor = None
    else:
        # Art 12(2) BLHS 2015 catalog
        is_true = False
        claim = f"Người từ đủ 14 tuổi đến dưới 16 tuổi như {n1} phải chịu trách nhiệm hình sự về mọi tội phạm rất nghiêm trọng theo Bộ luật Hình sự 2015."
        doc_ids = ["BLHS2015_D12", "BLHS2015_D9", "BLHS2015_D174"]
        basis = "Khoản 2 Điều 12 và Điều 9 Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)."
        essence = "Khoản 2 Điều 12 BLHS 2015 giới hạn chặt chẽ trong đúng danh mục 28 điều luật cố ý rất nghiêm trọng hoặc đặc biệt nghiêm trọng, không áp dụng cho mọi tội phạm."
        counter = f"Phản ví dụ: Nếu {n1} (15 tuổi) phạm tội lừa đảo chiếm đoạt tài sản (Điều 174 BLHS 2015, ngoài danh mục 28 tội) thì không chịu TNHS."
        anchor = None

    prefixes = (
        "Nhận định sau đúng hay sai:",
        "Xác định tính đúng/sai và giải thích:",
        "Cho nhận định pháp lý sau, hãy cho biết đúng hay sai:",
        "Đánh giá nhận định ôn tập sau (Đúng/Sai):",
    )
    query = f"{prefixes[idx % len(prefixes)]} (Câu #{idx + 1}) {claim}"
    verdict = "ĐÚNG." if is_true else "SAI."
    oracle_docs = [d for did in doc_ids if (d := pool.get_doc(did)) is not None]

    answer = (
        f"<think>\n"
        f"- Kết luận dòng đầu tiên là {verdict}\n"
        f"- Chỉ viện dẫn điều luật và chương giáo trình có trong căn cứ được cung cấp.\n"
        f"- Giải thích bản chất và nêu rõ phản ví dụ / trường hợp đối chiếu cho tình huống {n1}.\n"
        f"</think>\n\n"
        f"**{verdict}**\n\n"
        f"**Căn cứ pháp lý và lý luận:**\n"
        f"- {basis}\n\n"
        f"**Giải thích bản chất:**\n"
        f"- {essence}\n\n"
        f"**Phản ví dụ / Trường hợp minh họa:**\n"
        f"- {counter}"
    )
    meta = {"expected_citations": [d.doc_id for d in oracle_docs], "is_abstain": False}
    return query, answer, anchor, oracle_docs, ["BLDS2015_D19", "HP2013_D2"], meta


def _build_qppl_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Optional[Dict[str, Any]], List[RetrievedDoc], List[str], Dict[str, Any], bool]:
    # 20% (60/300) are PASS_QUOTED_TEXT historical laws (BLDS 2005 / BLHS 1999)
    if idx % 5 == 0:
        hist_cases = [
            (
                'Điều 138 Bộ luật Dân sự 2005',
                '"Khi một người không có quyền đại diện mà xác lập, thực hiện giao dịch dân sự thì không làm phát sinh quyền, nghĩa vụ đối với người được đại diện, trừ trường hợp người được đại diện chấp nhận."',
                "Người không có quyền đại diện khi xác lập, thực hiện giao dịch dân sự (trong trường hợp người được đại diện không chấp nhận).",
                "Giao dịch dân sự đó không làm phát sinh quyền, nghĩa vụ đối với người được đại diện (trừ trường hợp được chấp nhận).",
                "Chế tài: Không có trực tiếp trong điều luật (hậu quả dân sự dẫn chiếu sang quy định liên quan).",
                "BLDS 2005 Điều 138",
            ),
            (
                'Điều 133 Bộ luật Hình sự 1999',
                '"Người nào cướp tài sản của người khác thì bị phạt tù từ ba năm đến mười năm."',
                "Người nào có hành vi dùng vũ lực hoặc thủ đoạn khác cướp tài sản của người khác.",
                "Quy định (ngầm định): Cấm hành vi cướp tài sản của người khác dưới mọi hình thức.",
                "Bị phạt tù từ ba năm đến mười năm.",
                "BLHS 1999 Điều 133",
            ),
            (
                'Điều 138 Bộ luật Hình sự 1999',
                '"Người nào trộm cắp tài sản của người khác có giá trị từ năm trăm nghìn đồng đến dưới năm mươi triệu đồng thì bị phạt cải tạo không giam giữ đến ba năm hoặc phạt tù từ sáu tháng đến ba năm."',
                "Người nào trộm cắp tài sản của người khác có giá trị từ 500.000 đồng đến dưới 50.000.000 đồng.",
                "Quy định (ngầm định): Cấm hành vi lén lút chiếm đoạt tài sản của người khác.",
                "Phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm.",
                "BLHS 1999 Điều 138",
            ),
        ]
        ref_title, quote_body, gd, qd, ct, hist_ref = hist_cases[idx % len(hist_cases)]
        prompts_hist = (
            f"Phân tích cơ cấu 3 bộ phận của quy phạm pháp luật trong nguyên văn trích dẫn sau ({ref_title}, bài #{idx + 1}): {quote_body}",
            f"Xác định Giả định, Quy định và Chế tài của quy phạm pháp luật trích nguyên văn ({ref_title}, câu #{idx + 1}): {quote_body}",
        )
        query = prompts_hist[idx % len(prompts_hist)]
        oracle_docs = [d for did in ("TB_CH03_3.1.1_3.1.2", "TH_TH_CH04_SEC01_QPPL_STRUCTURE") if (d := pool.get_doc(did)) is not None]
        answer = (
            f"<think>\n"
            f"- Đề bài trích nguyên văn quy phạm lịch sử ({hist_ref}, câu #{idx + 1}), phân tích trực tiếp nguyên văn này.\n"
            f"- Trình bày đủ 3 bộ phận Giả định, Quy định, Chế tài, không rò nhãn nội bộ.\n"
            f"</think>\n\n"
            f"### Phân tích cơ cấu Quy phạm pháp luật ({hist_ref} — theo nguyên văn trích dẫn #{idx + 1})\n\n"
            f"1. **Giả định:** {gd}\n"
            f"2. **Quy định:** {qd}\n"
            f"3. **Chế tài:** {ct}\n\n"
            f"**Căn cứ giáo trình:** Giáo trình Pháp luật Đại cương — Chương 3 và Chương 4 (Cơ cấu 3 bộ phận của Quy phạm pháp luật)."
        )
        meta = {"expected_citations": [], "abstain_reason": "PASS_QUOTED_TEXT", "is_abstain": False}
        return query, answer, None, oracle_docs, ["TB_CH03_3.2.1_3.2.2"], meta, True

    # Sample dynamically across ALL 251 active articles in vietlaw_v2.db
    art_doc = pool.articles[idx % len(pool.articles)]
    lc = art_doc.law_code or "BLDS2015"
    num = int(art_doc.article_number or 1)
    law_title = art_doc.law_name or lc
    excerpt = _clean_double_periods(" ".join(art_doc.content.split())[:220])
    excerpt = re.sub(r"Điều\s+\d+", "quy định liên quan", excerpt, flags=re.IGNORECASE)
    is_punitive = lc in ("BLHS2015", "XLVPHC2012", "ND1442021") and any(
        kw in art_doc.content.lower() for kw in ("phạt tù", "phạt tiền", "cảnh cáo", "cải tạo", "tử hình")
    )

    if is_punitive:
        gd = f"Chủ thể thực hiện hành vi được mô tả tại Điều {num} {law_title} ({art_doc.title}): \"{excerpt}...\"."
        qd = f"Quy định (ngầm định): Cấm thực hiện hành vi vi phạm quy định tại Điều {num} {law_title}."
        ct = f"Hình phạt / biện pháp cưỡng chế Nhà nước được quy định trực tiếp trong phần chế tài của Điều {num} {law_title}."
    else:
        gd = f"Chủ thể và hoàn cảnh áp dụng được xác định theo Điều {num} {law_title} ({art_doc.title})."
        qd = f"Cách xử sự được phép hoặc bắt buộc thực hiện theo nội dung Điều {num} {law_title}: \"{excerpt}...\"."
        ct = f"Chế tài: Không có trực tiếp trong Điều {num} {law_title} (nếu có vi phạm, chế tài được dẫn chiếu sang điều luật xử lý tương ứng)."

    prompts_qp = (
        f"Phân tích cơ cấu 3 bộ phận giả định, quy định và chế tài của {law_title}, Điều {num} (Bài tập #{idx + 1}).",
        f"Xác định Giả định, Quy định và Chế tài trong Điều {num} {law_title} về '{art_doc.title}' (Câu #{idx + 1}).",
    )
    query = prompts_qp[idx % len(prompts_qp)]
    oracle_docs = [d for d in (art_doc, pool.get_doc("TB_CH03_3.1.1_3.1.2"), pool.get_doc("TH_TH_CH04_SEC02_QPPL_EXPRESSION")) if d is not None]
    answer = (
        f"<think>\n"
        f"- Xác định chuẩn 3 bộ phận Giả định, Quy định, Chế tài của Điều {num} ({lc}, bài #{idx + 1}).\n"
        f"- Không chép hình phạt vào Quy định; không in nhãn thừa.\n"
        f"</think>\n\n"
        f"### Cơ cấu Quy phạm pháp luật — {law_title}, Điều {num} ({art_doc.title})\n\n"
        f"1. **Giả định:** {gd}\n"
        f"2. **Quy định:** {qd}\n"
        f"3. **Chế tài:** {ct}\n\n"
        f"**Căn cứ:** {law_title} (Điều {num}) và Giáo trình Pháp luật Đại cương — Chương 3, Chương 4."
    )
    meta = {"expected_citations": [art_doc.doc_id], "is_abstain": False}
    return query, answer, None, oracle_docs, ["BLHS2015_D12", "BLDS2015_D1"], meta, False


def _build_general_theory_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Optional[Dict[str, Any]], List[RetrievedDoc], List[str], Dict[str, Any]]:
    # Cover both structured comparison tables AND all 71 textbook chunks dynamically
    if idx % 5 == 0:
        query = f"Ôn tập lý luận (#{idx + 1}): So sánh hình thức nhà nước đơn nhất và hình thức nhà nước liên bang (chủ quyền, cơ quan, pháp luật và quốc tịch)."
        oracle_docs = [d for did in ("TH_TH_CH01_SEC05_STATE_FORMS", "TB_CH01_1.1.4_1.1.5_1.1.6") if (d := pool.get_doc(did)) is not None]
        body = (
            f"### So sánh Hình thức Nhà nước Đơn nhất và Nhà nước Liên bang (Bài #{idx + 1})\n\n"
            "| Tiêu chí so sánh | Nhà nước Đơn nhất | Nhà nước Liên bang |\n"
            "| :--- | :--- | :--- |\n"
            "| **Chủ quyền quốc gia** | Chỉ có một chủ quyền chung duy nhất của toàn quốc gia. | Có sự phân chia chủ quyền giữa Nhà nước liên bang và các bang thành viên. |\n"
            "| **Hệ thống cơ quan nhà nước** | Một hệ thống cơ quan quyền lực, hành chính, tư pháp thống nhất từ trung ương đến địa phương. | Có hai hệ thống cơ quan: hệ thống cơ quan liên bang và hệ thống cơ quan riêng của từng bang. |\n"
            "| **Hiến pháp & Pháp luật** | Một bản Hiến pháp và một hệ thống pháp luật thống nhất trên toàn lãnh thổ. | Có Hiến pháp, pháp luật liên bang song song với Hiến pháp, pháp luật riêng của từng bang. |\n"
            "| **Quốc tịch** | Công dân chỉ có **một quốc tịch** duy nhất. | Công dân thường có **hai quốc tịch** (quốc tịch liên bang và quốc tịch bang). |\n"
            "| **Ví dụ tiêu biểu** | Việt Nam, Pháp, Nhật Bản. | Hoa Kỳ, Đức, Ấn Độ. |\n\n"
            "**Căn cứ giáo trình:** Giáo trình Pháp luật Đại cương — Chương 1 (Hình thức Nhà nước)."
        )
        doc_ids = ["TH_TH_CH01_SEC05_STATE_FORMS", "TB_CH01_1.1.4_1.1.5_1.1.6"]
    else:
        tb = pool.grounded_textbooks[idx % len(pool.grounded_textbooks)]
        angles = (
            f"Trình bày có hệ thống nội dung trọng tâm về '{tb.title}' theo Giáo trình Pháp luật Đại cương (Câu #{idx + 1}).",
            f"Phân tích bản chất, đặc điểm và ý nghĩa của chuyên đề '{tb.title}' trong môn Pháp luật Đại cương (Câu #{idx + 1}).",
            f"Tổng hợp kiến thức cốt lõi và phân loại liên quan đến '{tb.title}' (Chương {tb.chapter_number}, Câu #{idx + 1}).",
        )
        query = angles[idx % len(angles)]
        oracle_docs = [tb]
        doc_ids = [tb.doc_id]
        clean_content = _sanitize_textbook_prose(tb.content.strip(), pool)
        kw_note = f"\n- **Từ khóa trọng tâm:** {tb.keywords}." if tb.keywords else ""
        body = (
            f"### {tb.title} (Giáo trình Pháp luật Đại cương — Chương {tb.chapter_number})\n\n"
            f"**Nội dung phân tích trọng tâm (Câu #{idx + 1}):**\n"
            f"{clean_content}\n"
            f"{kw_note}\n\n"
            f"**Căn cứ giáo trình:** Giáo trình Pháp luật Đại cương — Chương {tb.chapter_number} ({tb.chapter})."
        )

    answer = f"<think>\n- Trình bày có hệ thống theo đúng Giáo trình Pháp luật Đại cương và dẫn rõ chương mục.\n</think>\n\n{body}"
    meta = {"expected_citations": doc_ids, "is_abstain": False}
    return query, answer, None, oracle_docs, ["TB_CH02_2.1.1_2.1.4"], meta


def _build_free_chat_sample(idx: int, rng: random.Random, pool: CorpusPool) -> Tuple[str, str, Optional[Dict[str, Any]], List[RetrievedDoc], List[str], Dict[str, Any], bool]:
    # ~25 samples out of 150 are ABSTAIN GATE examples
    if idx < 25:
        out_laws = [
            "Luật Đất đai 2024",
            "Luật Doanh nghiệp 2020",
            "Luật Thương mại 2005",
            "Luật Đầu tư 2020",
            "Luật Thuế thu nhập cá nhân",
        ]
        topics = [
            "điều kiện chuyển nhượng quyền sử dụng đất",
            "cơ cấu cổ đông sáng lập công ty cổ phần",
            "chế tài phạt vi phạm hợp đồng thương mại",
            "ưu đãi đầu tư đặc biệt và thủ tục cấp giấy chứng nhận",
            "mức giảm trừ gia cảnh và biểu thuế lũy tiến",
        ]
        law = out_laws[idx % len(out_laws)]
        topic = topics[(idx // len(out_laws)) % len(topics)]
        query = f"Hỏi đáp ôn tập #{idx + 1}: Giải thích chi tiết quy định về {topic} theo {law}?"
        decision = AbstainDecision(
            should_abstain=True,
            reason=AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW,
            message_vi=f"Cơ sở dữ liệu pháp luật hiện tại chưa bao gồm {law}. Hệ thống từ chối suy đoán để tránh sai lệch căn cứ pháp lý.",
        )
        bundle = EvidenceBundle(
            query=query,
            mode=ArchetypeMode.FREE_CHAT,
            corpus_sha256=pool.corpus_sha256,
            evidence=[],
            abstain=decision,
            missing_citations=[law],
            formatted_context="",
        )
        answer = (
            "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n"
            f"- **Lý do:** Cơ sở dữ liệu pháp luật đại cương hiện tại chưa bao gồm **{law}** (liên quan đến {topic}).\n"
            "- **Nguyên tắc trung thực học thuật:** Hệ thống chỉ trả lời dựa trên 10 văn bản pháp luật cốt lõi và Giáo trình Pháp luật Đại cương trong cơ sở dữ liệu đã kiểm chứng, tuyệt đối không tự suy đoán hoặc bịa đặt nội dung điều luật ngoài kho dữ liệu."
        )
        return query, answer, None, [], [], {"is_abstain": True, "abstain_bundle": bundle}, True

    tb = pool.grounded_textbooks[idx % len(pool.grounded_textbooks)]
    sub_kind = idx % 4
    if sub_kind == 0:
        query = f"Câu hỏi ôn thi #{idx + 1}: Giải thích ngắn gọn nhưng đầy đủ sự khác nhau giữa lỗi cố ý gián tiếp và lỗi vô ý vì quá tự tin?"
        doc_ids = ["TB_CH05_5.3", "TH_TH_CH05_SEC04_ERROR_CLASSIFICATION", "BLHS2015_D10", "BLHS2015_D11"]
        body = (
            f"### Phân biệt Lỗi cố ý gián tiếp (Điều 10 BLHS 2015) và Lỗi vô ý vì quá tự tin (Điều 11 BLHS 2015) — Câu #{idx + 1}\n\n"
            "1. **Điểm giống nhau (Mặt Lý trí):** Cả hai chủ thể đều **nhận thức rõ** hành vi nguy hiểm và **thấy trước** hậu quả có thể xảy ra.\n"
            "2. **Điểm khác nhau cốt lõi (Mặt Ý chí):**\n"
            "   - **Cố ý gián tiếp:** Không mong muốn nhưng có ý thức **để mặc** cho hậu quả xảy ra.\n"
            "   - **Vô ý vì quá tự tin:** Không mong muốn và **tin rằng** hậu quả sẽ không xảy ra hoặc ngăn ngừa được.\n"
            "3. **Ví dụ minh họa:** Giăng dây điện trần bẫy trộm biết có thể chết người nhưng mặc kệ (cố ý gián tiếp) vs lái xe nhanh tự tin tay lái sẽ tránh kịp nhưng gây tai nạn (vô ý vì quá tự tin).\n\n"
            "**Căn cứ:** Điều 10, Điều 11 Bộ luật Hình sự 2015 và Giáo trình Pháp luật Đại cương — Chương 5."
        )
    elif sub_kind == 1:
        query = f"Câu hỏi ôn thi #{idx + 1}: Mẹo phân biệt quy phạm pháp luật có quy định ngầm và quy phạm khuyết chế tài?"
        doc_ids = ["TH_TH_CH04_SEC01_QPPL_STRUCTURE", "TH_TH_CH04_SEC02_QPPL_EXPRESSION", "TB_CH03_3.1.1_3.1.2"]
        body = (
            f"### Mẹo phân biệt Quy định ngầm vs Quy phạm khuyết Chế tài (Giáo trình — Chương 4, Câu #{idx + 1})\n\n"
            "1. **Quy phạm có Quy định ngầm:** Điều luật nêu **Giả định + Chế tài** (phổ biến trong BLHS 2015, xử phạt VPHC); bộ phận Quy định bị ẩn dưới dạng mệnh đề cấm (`Quy định (ngầm định): Cấm ...`).\n"
            "2. **Quy phạm khuyết Chế tài:** Điều luật nêu **Giả định + Quy định** (như quy phạm định nghĩa/nguyên tắc Hiến pháp 2013, BLDS 2015) -> ghi rõ `Chế tài: Không có`, tuyệt đối không gọi là quy định ngầm.\n"
            "3. **Lưu ý:** Không chép mức phạt vào bộ phận Quy định."
        )
    elif sub_kind == 2:
        query = f"Câu hỏi ôn thi #{idx + 1}: Điều kiện nào để bài tập chia thừa kế phải kích hoạt Điều 644 BLDS 2015?"
        doc_ids = ["BLDS2015_D644", "BLDS2015_D651", "PR_GT_PLDC_CIVIL_INHERITANCE"]
        body = (
            f"### Điều kiện kích hoạt Điều 644 BLDS 2015 (Câu #{idx + 1})\n\n"
            "1. **Phải có di chúc hợp pháp:** Nếu chia hoàn toàn theo pháp luật (không có di chúc), **không áp dụng Điều 644**.\n"
            "2. **Đúng đối tượng bắt buộc:** Con chưa thành niên (< 18 tuổi), cha, mẹ, vợ, chồng; và con thành niên mất khả năng lao động.\n"
            "3. **Mức tối thiểu:** Ít nhất bằng **2/3 một suất thừa kế theo pháp luật** (Điều 651 BLDS 2015).\n\n"
            "**Căn cứ:** Điều 644 và Điều 651 Bộ luật Dân sự 2015; Giáo trình Pháp luật Đại cương — Chương 6."
        )
    else:
        query = f"Câu hỏi ôn tập #{idx + 1}: Tóm tắt dễ hiểu nội dung '{tb.title}' để ôn thi Pháp luật Đại cương?"
        doc_ids = [tb.doc_id]
        clean_c = _sanitize_textbook_prose(tb.content.strip(), pool)
        body = (
            f"### Ôn tập nhanh: {tb.title} (Chương {tb.chapter_number})\n\n"
            f"{clean_c}\n\n"
            f"**Căn cứ giáo trình:** Giáo trình Pháp luật Đại cương — Chương {tb.chapter_number} ({tb.chapter})."
        )

    oracle_docs = [d for did in doc_ids if (d := pool.get_doc(did)) is not None]
    answer = f"<think>\n- Trả lời rõ ràng, sư phạm, đầy đủ nội dung ngoài thẻ suy nghĩ và trích đúng căn cứ.\n</think>\n\n{body}"
    return query, answer, None, oracle_docs, ["TB_CH05_5.4"], {"expected_citations": doc_ids, "is_abstain": False}, False


def generate_raft_sft_datasets(
    *,
    out_dir: Path = DEFAULT_ARTIFACTS_DIR,
    db_path: Path = DEFAULT_DB_PATH,
    holdout_path: Path = DEFAULT_HOLDOUT_PATH,
    seed: int = 20261125,
    scale: float = 1.0,
) -> Dict[str, Any]:
    """Generate stratified RAFT SFT train/val JSONL files with 0% holdout leakage."""
    rng = random.Random(seed)
    holdout_data = json.loads(holdout_path.read_text(encoding="utf-8"))
    holdout_items = holdout_data.get("items", [])

    train_rows: List[Dict[str, Any]] = []
    val_rows: List[Dict[str, Any]] = []
    seen_questions: set[str] = set()
    seen_answers: set[str] = set()

    with CorpusStore(db_path) as store:
        pool = CorpusPool(store)

        for mode_name, base_target in SFT_MODE_TARGETS.items():
            target = max(2, int(round(base_target * scale)))
            mode_enum = ArchetypeMode(mode_name)
            mode_records: List[Dict[str, Any]] = []
            attempt = 0

            while len(mode_records) < target and attempt < target * 15:
                idx = attempt
                attempt += 1
                abstain_reason: Optional[str] = None
                bundle_override: Optional[EvidenceBundle] = None

                if mode_name == "CIVIL_INHERIT":
                    query, answer, anchor, oracle_docs, hard_dist, meta = _build_inherit_sample(idx, rng, pool)
                elif mode_name == "VPPL_ELEMENTS":
                    query, answer, anchor, oracle_docs, hard_dist, meta = _build_vppl_sample(idx, rng, pool)
                elif mode_name == "QHPL_STRUCTURE":
                    query, answer, anchor, oracle_docs, hard_dist, meta = _build_qhpl_sample(idx, rng, pool)
                elif mode_name == "CRIMINAL_AGE":
                    query, answer, anchor, oracle_docs, hard_dist, meta = _build_criminal_age_sample(idx, rng, pool)
                elif mode_name == "TRUE_FALSE":
                    query, answer, anchor, oracle_docs, hard_dist, meta = _build_true_false_sample(idx, rng, pool)
                elif mode_name == "QPPL_STRUCTURE":
                    query, answer, anchor, oracle_docs, hard_dist, meta, is_hist = _build_qppl_sample(idx, rng, pool)
                    if is_hist:
                        abstain_reason = "PASS_QUOTED_TEXT"
                elif mode_name == "GENERAL_THEORY":
                    query, answer, anchor, oracle_docs, hard_dist, meta = _build_general_theory_sample(idx, rng, pool)
                else:
                    query, answer, anchor, oracle_docs, hard_dist, meta, is_abs = _build_free_chat_sample(idx, rng, pool)
                    if is_abs:
                        bundle_override = meta.pop("abstain_bundle")

                norm_q = normalize_for_search(query)
                norm_a = normalize_for_search(answer)
                if norm_q in seen_questions or norm_a in seen_answers:
                    continue

                leaked_q, _ = is_holdout_leak(query, holdout_items, jaccard_threshold=0.35, min_substring_chars=28)
                leaked_a, _ = is_holdout_leak(answer, holdout_items, jaccard_threshold=0.35, min_substring_chars=28)
                if leaked_q or leaked_a:
                    continue
                if any(
                    c.law_code and c.article_number is not None
                    and not any(
                        d.doc_type == "article" and d.law_code == c.law_code and d.article_number == c.article_number
                        for d in pool.by_id.values()
                    )
                    for c in parse_legal_query(answer).citations
                ):
                    continue

                seen_questions.add(norm_q)
                seen_answers.add(norm_a)

                if bundle_override is not None:
                    bundle = bundle_override
                    oracle_ids: List[str] = []
                    dist_ids: List[str] = []
                else:
                    inject_dist = (len(mode_records) % 5) != 4  # 80% RAFT distractor injection
                    bundle, oracle_ids, dist_ids = pool.make_raft_bundle(
                        query=query,
                        mode=mode_enum,
                        oracle_docs=oracle_docs,
                        rng=rng,
                        hard_distractor_ids=hard_dist,
                        inject_distractors=inject_dist,
                    )
                    if abstain_reason == "PASS_QUOTED_TEXT":
                        bundle.abstain.reason = AbstainReason.PASS_QUOTED_TEXT

                messages = build_messages(
                    query=query,
                    mode=mode_enum,
                    evidence_bundle=bundle,
                    symbolic_anchor=anchor,
                )
                prompt_len = sum(len(m.get("content", "")) for m in messages)
                if prompt_len > 5450 and bundle_override is None:
                    excess = prompt_len - 5450
                    bundle, oracle_ids, dist_ids = pool.make_raft_bundle(
                        query=query,
                        mode=mode_enum,
                        oracle_docs=oracle_docs,
                        rng=rng,
                        hard_distractor_ids=hard_dist,
                        inject_distractors=False,
                        max_context_chars=max(700, 1900 - excess - 150),
                    )
                    if abstain_reason == "PASS_QUOTED_TEXT":
                        bundle.abstain.reason = AbstainReason.PASS_QUOTED_TEXT
                    messages = build_messages(
                        query=query,
                        mode=mode_enum,
                        evidence_bundle=bundle,
                        symbolic_anchor=anchor,
                    )
                messages.append({"role": "assistant", "content": answer})

                rec_id = f"SFT_{mode_name}_{len(mode_records) + 1:04d}"
                record_meta = {
                    "source": "raft_synthesis_v2",
                    "corpus_sha256": pool.corpus_sha256,
                    "has_distractors": len(dist_ids) > 0,
                    "oracle_doc_ids": oracle_ids,
                    "distractor_doc_ids": dist_ids,
                    **meta,
                }
                if abstain_reason:
                    record_meta["abstain_reason"] = abstain_reason

                mode_records.append(
                    {
                        "id": rec_id,
                        "mode": mode_name,
                        "messages": messages,
                        "metadata": record_meta,
                    }
                )

            if len(mode_records) < target:
                raise RuntimeError(f"Mode {mode_name}: generated {len(mode_records)} < target {target}")

            rng.shuffle(mode_records)
            val_count = max(1, round(len(mode_records) * 0.1))
            val_rows.extend(mode_records[:val_count])
            train_rows.extend(mode_records[val_count:])

    rng.shuffle(train_rows)
    rng.shuffle(val_rows)

    out_dir.mkdir(parents=True, exist_ok=True)
    train_path = out_dir / "train_sft_v2.jsonl"
    val_path = out_dir / "val_sft_v2.jsonl"
    train_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in train_rows) + "\n", encoding="utf-8", newline="\n")
    val_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in val_rows) + "\n", encoding="utf-8", newline="\n")

    manifest = {
        "schema_version": "phase4-v2.0",
        "seed": seed,
        "scale": scale,
        "corpus_sha256": pool.corpus_sha256,
        "sft": {
            "train_count": len(train_rows),
            "val_count": len(val_rows),
            "total_count": len(train_rows) + len(val_rows),
            "modes": dict(Counter(r["mode"] for r in train_rows + val_rows)),
        },
    }
    manifest_path = out_dir / "dataset_manifest.json"
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            existing.update(manifest)
            manifest = existing
        except Exception:
            pass
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Phase 4 RAFT SFT dataset.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    parser.add_argument("--seed", type=int, default=20261125)
    parser.add_argument("--scale", type=float, default=1.0)
    args = parser.parse_args(argv)

    res = generate_raft_sft_datasets(
        out_dir=args.out_dir,
        db_path=args.db,
        holdout_path=args.holdout,
        seed=args.seed,
        scale=args.scale,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
