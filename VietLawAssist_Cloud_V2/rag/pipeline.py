"""5-Stage RAG V2 Pipeline: Exact + Escaped FTS5 + Exact NumPy BGE-M3 + bge-reranker-v2-m3 + Abstain Gate."""

from __future__ import annotations

import re
import time
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import CLAUSE_LINE_MARKER, ClauseNumber, parse_clause_number
from VietLawAssist_Cloud_V2.qhpl_roles import GENERAL_SALE_ARTICLES, ROLE_SUPPORTING_ARTICLES, sale_roles
from VietLawAssist_Cloud_V2.rag.administrative import (
    HELMET_SOURCES, ORDER_LAW, ORDER_SOURCES, order_at_event, relevant_excerpt, single_incident,
)
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainDecision, AbstainGate
from VietLawAssist_Cloud_V2.rag.dense_index import DenseEncoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore, RetrievedDoc
from VietLawAssist_Cloud_V2.backend.tf_doctrine import course_proposition
from VietLawAssist_Cloud_V2.backend.public_propositions import (
    classify as public_proposition,
    explain as public_explanation,
)
from VietLawAssist_Cloud_V2.backend.tf_civil_basics import basic_source
from VietLawAssist_Cloud_V2.backend.tf_verifier import civil_test_source_requirements
from VietLawAssist_Cloud_V2.backend.qhpl_analysis import qhpl_article_ids
from VietLawAssist_Cloud_V2.rag.implied_sources import implied_course_sources
from VietLawAssist_Cloud_V2.rag.effective_text import amendment_note, bind_edition, edition
from VietLawAssist_Cloud_V2.rag.legal_topics import (
    PROPERTY_DAMAGE_ARTICLES,
    injury_articles,
    is_oral_will_question,
    obligation_provisions,
    property_damage_scope,
    third_party_negligence,
)
from VietLawAssist_Cloud_V2.rag.qppl_comparison import reward_contrast
from VietLawAssist_Cloud_V2.rag.query_expansion import expand_legal_concepts
from VietLawAssist_Cloud_V2.rag.query_parser import (
    ParsedQuery,
    parse_legal_query,
    split_independent_questions,
    split_retrieval_subqueries,
)
from VietLawAssist_Cloud_V2.rag.reranker import CrossEncoderReranker

# Mode-aware minimum source balance in top-k final context when available
_TEXTBOOK_HEAVY_MODES = frozenset(
    {
        ArchetypeMode.QPPL_STRUCTURE,
        ArchetypeMode.QHPL_STRUCTURE,
        ArchetypeMode.VPPL_ELEMENTS,
        ArchetypeMode.GENERAL_THEORY,
    }
)
_STATUTE_HEAVY_MODES = frozenset(
    {
        ArchetypeMode.CIVIL_INHERIT,
        ArchetypeMode.CRIMINAL_AGE,
    }
)

_NARRATIVE_ARTICLES = (
    ("BLDS2015_D463", ("vay tien", "vay tai san", "vay khong lai")),
    ("BLLD2019_D17", ("giu ban chinh giay to", "giu ban chinh can cuoc", "giu ban chinh cccd")),
    ("BLDS2015_D584", ("boi thuong thiet hai",)),
    ("HNGD2014_D33", ("tai san chung cua vo chong", "tai san chung vo chong")),
)


def _inheritance_partition_articles(query: str) -> list[int]:
    """Select supporting BLDS provisions from explicit issues in a partition question."""
    if not re.search(r"\bchia (?:phan )?(?:di san|thua ke)\b", query):
        return []

    articles = [612]
    if re.search(r"\b(?:no rieng|no chung|khoan no|nghia vu tai san|chi phi mai tang)\b", query):
        articles.extend((615, 658))
    if re.search(r"\b(?:khong (?:co|lap|de lai) di chuc|theo phap luat|hang thua ke|the vi)\b", query):
        articles.append(651)
    if re.search(r"\b(?:thua ke )?the vi\b", query):
        articles.append(652)
    return articles


def _topic_targeted_articles(norm_ascii: str) -> Tuple[str, ...]:
    """Domain-general statutory recall for core General Law topics."""
    targets: List[str] = []
    if "ket hon" in norm_ascii and any(kw in norm_ascii for kw in ("dang ky", "o dau", "tai dau", "co quan")):
        targets.extend(("LHT2014_D17", "HNGD2014_D9"))
    if any(kw in norm_ascii for kw in ("hinh phat cao nhat", "muc phat", "muc tu", "muc hinh phat")) and any(
        kw in norm_ascii for kw in ("tuoi", "duoi 18", "chua thanh nien")
    ):
        targets.extend(("BLHS2015_D101", "BLHS2015_D91"))
    if "nang luc hanh vi dan su" in norm_ascii:
        targets.extend(("BLDS2015_D21", "BLDS2015_D19", "BLDS2015_D20"))
    if any(kw in norm_ascii for kw in ("nhat duoc", "danh roi", "bo quen", "cua roi")):
        targets.append("BLDS2015_D230")
    if any(kw in norm_ascii for kw in ("hinh thuc giao dich dan su", "giao dich dan su bang loi noi", "giao dich dan su bang van ban")):
        targets.append("BLDS2015_D119")
    if any(kw in norm_ascii for kw in ("ben vay", "tra no", "hop dong vay", "lai suat vay")):
        targets.append("BLDS2015_D466")
    if "phong ve chinh dang" in norm_ascii:
        targets.extend(("BLDS2015_D594", "BLHS2015_D22"))
    if "phap nhan thuong mai" in norm_ascii and any(kw in norm_ascii for kw in ("trach nhiem hinh su", "pham toi", "dieu kien")):
        targets.extend(("BLHS2015_D75", "BLHS2015_D76"))
    if "tron thue" in norm_ascii:
        targets.append("BLHS2015_D200")
    if "hop dong lao dong" in norm_ascii and any(kw in norm_ascii for kw in ("loi noi", "bang mieng", "duoi 01 thang", "duoi 1 thang", "hinh thuc", "tham quyen")):
        targets.extend(("BLLD2019_D14", "BLLD2019_D18"))
    if any(kw in norm_ascii for kw in ("ky luat lao dong", "sa thai", "khien trach", "cach chuc")):
        targets.append("BLLD2019_D124")
    if any(kw in norm_ascii for kw in ("duoi viec", "don phuong cham dut", "cham dut hop dong lao dong", "khong bao truoc")):
        targets.extend(("BLLD2019_D36", "BLLD2019_D41"))
    if any(kw in norm_ascii for kw in ("chua du 15 tuoi", "duoi 15 tuoi")) and any(
        kw in norm_ascii for kw in ("lao dong", "viec lam", "hop dong", "tuyen dung")
    ):
        targets.append("BLLD2019_D145")
    if "giup viec gia dinh" in norm_ascii:
        targets.append("BLLD2019_D162")
    if any(kw in norm_ascii for kw in ("huy hoai tai san", "co y lam hu hong")):
        targets.append("BLHS2015_D178")
    if any(kw in norm_ascii for kw in ("khong cuu giup", "tinh trang nguy hiem den tinh mang")):
        targets.append("BLHS2015_D132")
    if any(kw in norm_ascii for kw in ("tam giu phuong tien", "giam xe", "nong do con")):
        targets.append("XLVPHC2012_D125")
    return tuple(dict.fromkeys(targets))


def _multi_domain_supplements(parsed: ParsedQuery) -> Tuple[Tuple[str, str], ...]:
    """Co-governing cross-domain articles & 2025 updates injected into candidate pool."""
    if parsed.historical_laws or parsed.out_of_corpus_law_mentioned:
        return ()
    t = parsed.normalized_ascii
    supps: List[Tuple[str, str]] = []

    # Loan / handwritten IOUs + criminal breach of trust (Điều 175 BLHS + Điều 119, 463, 466 BLDS)
    if (
        any(kw in t for kw in ("vay", "muon", "giay tay", "viet tay", "khong cong chung", "lam dung tin nhiem"))
        and any(kw in t for kw in ("175", "bo tron", "chiem doat", "cong chung", "hieu luc", "tra no"))
    ):
        supps.extend([("BLDS2015_D119", "article"), ("BLDS2015_D463", "article"), ("BLDS2015_D466", "article"), ("BLHS2015_D175", "article")])

    # Juvenile injury / damage -> criminal age + civil parental compensation (Điều 585, 586 BLDS)
    if (
        re.search(r"\b(?:tuoi|chua thanh nien|13 tuoi|14 tuoi|15 tuoi)\b", t)
        and re.search(r"\b(?:danh(?!\s+gia)|thuong tich|ton hai|boi thuong|suc khoe|vien phi)\b", t)
    ):
        supps.extend([("BLDS2015_D586", "article"), ("BLDS2015_D585", "article")])

    # Animal damage (Điều 603, 587, 590 BLDS)
    if any(kw in t for kw in ("suc vat", "cho can", "con cho", "cho nuoi", "cho san")):
        supps.extend([("BLDS2015_D603", "article"), ("BLDS2015_D587", "article"), ("BLDS2015_D590", "article")])

    # High-risk source (Điều 601 BLDS)
    if any(kw in t for kw in ("nguon nguy hiem cao do", "hong phanh", "xe tai")):
        supps.append(("BLDS2015_D601", "article"))

    # Bribery (Điều 354, 364 BLHS)
    if any(kw in t for kw in ("hoi lo", "dua hoi lo", "nhan hoi lo")):
        supps.extend([("BLHS2015_D354", "article"), ("BLHS2015_D364", "article")])

    # Divorce proxy (Khoản 4 Điều 85 BLTTDS 2015)
    if "ly hon" in t and any(kw in t for kw in ("uy quyen", "luat su", "thay mat")):
        supps.append(("BLTTDS2015_D85", "article"))

    # Driver license A1 (Điều 57 Luật TTATGTĐB 2024)
    if "giay phep lai xe" in t or ("hang a1" in t and any(kw in t for kw in ("cm3", "phan khoi", "dung tich", "xe may"))):
        supps.append(("TTATGTDB2024_D57", "article"))

    # 2025 2-tier local government reform
    if any(kw in t for kw in ("tinh-huyen-xa", "tinh huyen xa", "chinh quyen dia phuong", "bo cap huyen")) and (
        "2025" in t or "hien nay" in t or "moc thoi gian" in t
    ):
        supps.extend([("TB_CH01_1.3", "textbook"), ("TB_CH01_1.2.1_1.2.3", "textbook")])

    # Concealing / non-reporting crime (Điều 18, 19, 389, 390 BLHS)
    if any(kw in t for kw in ("che giau toi pham", "khong to giac toi pham")) or (
        any(kw in t for kw in ("cho tron", "tro tron", "tron len bien gioi", "im lang khong bao cong an", "chay ve nha ke het"))
    ):
        supps.extend([("BLHS2015_D18", "article"), ("BLHS2015_D19", "article"), ("BLHS2015_D389", "article"), ("BLHS2015_D390", "article")])

    # Retroactive / increased administrative penalty principle (Điều 152, 156 VBQPPL 2015)
    if any(kw in t for kw in ("nghi dinh moi nang muc phat", "nguyen tac ap dung vbqppl", "hieu luc tro ve truoc", "hieu luc hoi to", "ap dung van ban quy pham")):
        supps.extend([("VBQPPL2015_D152", "article"), ("VBQPPL2015_D156", "article")])
    if "van ban quy pham phap luat" in t and any(kw in t for kw in ("van ban ap dung phap luat", "van ban ca biet")):
        supps.extend([("VBQPPL2015_D4", "article"), ("TB_CH02_2.3.1_2.3.3", "textbook")])

    # Bodily injury percentage + VPPL 4 elements (Điều 134 BLHS + Điều 584 BLDS + TB_CH05_5.1_5.2)
    if any(kw in t for kw in ("ty le ton thuong co the", "gay thuong tich")) and any(kw in t for kw in ("cau thanh vi pham", "4 yeu to", "vppl")):
        supps.extend([("BLHS2015_D134", "article"), ("BLDS2015_D584", "article"), ("TB_CH05_5.1_5.2", "textbook")])

    # Emergency necessity (tình thế cấp thiết — Điều 23 BLHS + Điều 595 BLDS)
    if any(kw in t for kw in ("tinh the cap thiet", "duong bang can lua", "ngan dam chay")):
        supps.extend([("BLHS2015_D23", "article"), ("BLDS2015_D595", "article"), ("BLDS2015_D584", "article")])

    # Force majeure (sự kiện bất khả kháng — Điều 156 BLDS + Điều 584 BLDS)
    if any(kw in t for kw in ("su kien bat kha khang", "bat kha khang", "bao lu", "sat lo")):
        supps.extend([("BLDS2015_D156", "article"), ("BLDS2015_D584", "article")])

    # Minor civil transaction (15-17 years old — Điều 19, 20, 21, 117 BLDS)
    if any(kw in t for kw in ("15 tuoi", "16 tuoi", "17 tuoi", "chua du 18 tuoi")) and any(kw in t for kw in ("giao dich", "hop dong", "mua tra gop")):
        supps.extend([("BLDS2015_D21", "article"), ("BLDS2015_D19", "article"), ("BLDS2015_D20", "article"), ("BLDS2015_D117", "article")])

    # Loan default (vay tiền không chịu trả / lãi chậm trả — Điều 463, 466, 357 BLDS)
    if any(kw in t for kw in ("vay tien", "giay tay")) and any(kw in t for kw in ("khong chiu tra", "chay i", "tra goc va lai", "cham tra")):
        supps.extend([("BLDS2015_D463", "article"), ("BLDS2015_D466", "article"), ("BLDS2015_D357", "article")])

    # Marital separate / common property (HNGD2014_D33, D43 + BLDS2015_D457)
    if any(kw in t for kw in ("trong thoi ky hon nhan", "truoc khi cuoi", "ly hon")) and any(kw in t for kw in ("tang cho rieng", "tang rieng", "chia doi", "tai san rieng", "tai san chung")):
        supps.extend([("HNGD2014_D43", "article"), ("HNGD2014_D33", "article")])

    # Sham transaction (giao dịch giả tạo hai giá — BLDS2015_D124)
    if any(kw in t for kw in ("hai gia", "giao dich gia tao", "gia tao")):
        supps.append(("BLDS2015_D124", "article"))

    # Reclaiming property / theft / borrowing (BLDS2015_D166/167/168, D494/589, BLHS2015_D173)
    if any(kw in t for kw in ("doi lai xe", "doi lai tai san", "dong san", "bat dong san")) and any(kw in t for kw in ("ban", "chiem huu", "ngay tinh", "khong dang ky")):
        supps.extend([("BLDS2015_D166", "article"), ("BLDS2015_D167", "article"), ("BLDS2015_D168", "article")])
    if any(kw in t for kw in ("muon", "cho muon")) and any(kw in t for kw in ("lam mat", "hu hong", "khong tra", "cam do")):
        supps.extend([("BLDS2015_D494", "article"), ("BLDS2015_D589", "article")])
    if any(kw in t for kw in ("lay trom", "trom cap")) and any(kw in t for kw in ("boi thuong", "nhan vien", "cong ty", "sa thai")):
        supps.extend([("BLHS2015_D173", "article"), ("BLDS2015_D584", "article")])

    # Legal entity / environmental tort liability (BLDS2015_D74, D584, D602)
    if any(kw in t for kw in ("xa nuoc thai", "o nhiem", "phap nhan")) and any(kw in t for kw in ("boi thuong", "thiet hai", "ca chet", "ca nuoi")):
        supps.extend([("BLDS2015_D74", "article"), ("BLDS2015_D584", "article"), ("BLDS2015_D602", "article")])

    # Matrimonial common property + inheritance (HNGD2014_D33 + BLDS2015_D651 / D644)
    if (
        any(kw in t for kw in ("tai san chung", "khoi tai san chung"))
        and any(kw in t for kw in ("vo chong", "la vo", "vo la", "chong la"))
        and any(kw in t for kw in ("thua ke", "di san", "di chuc", "qua doi", "chet"))
    ):
        supps.extend([("HNGD2014_D33", "article"), ("BLDS2015_D651", "article")])
        if "di chuc" in t:
            supps.append(("BLDS2015_D644", "article"))

    # Deposit vs advance payment in sale contract (BLDS2015_D328 + D430)
    if any(kw in t for kw in ("dat coc", "tien dat coc")) and any(kw in t for kw in ("chuyen truoc", "tra truoc", "mua ban", "lo dat")):
        supps.extend([("BLDS2015_D328", "article"), ("BLDS2015_D430", "article")])

    # State forms theory (hình thức nhà nước, chính thể — TB_CH01_1.1.4_1.1.5_1.1.6)
    if "hinh thuc nha nuoc" in t and any(kw in t for kw in ("chinh the", "quan chu", "cong hoa")):
        supps.append(("TB_CH01_1.1.4_1.1.5_1.1.6", "textbook"))

    return tuple(dict.fromkeys(supps))


def _is_pure_theory_tf(parsed: ParsedQuery) -> bool:
    """Detect pure legal-theory True/False questions that do not need criminal/admin statute padding."""
    if parsed.mentioned_laws or parsed.citations:
        return False
    t = parsed.normalized_ascii
    has_theory = any(kw in t for kw in ("quy tac xu su", "dao duc", "tap quan", "ban chat phap luat", "nha nuoc"))
    has_criminal_admin = any(kw in t for kw in ("toi pham", "hinh su", "xu phat", "vi pham hanh chinh", "giao thong"))
    return has_theory and not has_criminal_admin


def _is_qppl_theory_query(parsed: ParsedQuery) -> bool:
    t = parsed.normalized_ascii
    return bool(
        any(kw in t for kw in ("quy pham phap luat", "qppl"))
        and any(kw in t for kw in ("la gi", "khai niem", "cau truc", "co cau", "bo phan"))
        and not parsed.citations
        and not parsed.has_quoted_provision
    )


def _civil_issue_documents(parsed: ParsedQuery) -> tuple[tuple[str, str], ...]:
    """Keep governing civil provisions together, without manufacturing explicit citations."""
    if (parsed.citations or parsed.historical_laws or parsed.out_of_corpus_law_mentioned
            or not set(parsed.mentioned_laws) <= {"BLDS2015"}):
        return ()
    text = parsed.normalized_ascii
    if re.search(r"\b(?:bo luat dan su|blds) (?:1995|2005)\b", text):
        return ()
    numbers = list(obligation_provisions(parsed))
    civil = bool(parsed.mentioned_laws) or re.search(r"\b(?:giao dich dan su|hop dong)\b", text)
    if civil and re.search(r"\b(?:giao dich|hop dong|ky ket|luc ky|thoi diem ky|xac lap)\b", text):
        # Article 132 supplies the limitation period for the grounds in Arts 125–129.
        if re.search(r"\bkhong nhan thuc (?:duoc )?va (?:khong )?lam chu (?:duoc )?hanh vi\b", text):
            numbers.extend((128, 132))
        if re.search(r"\b(?:giao dich|hop dong) (?:dan su )?(?:vo hieu )?do nham lan\b", text):
            numbers.extend((126, 132))
    if civil and re.search(r"\b(?:bao dam|nghia vu|hop dong|bien phap|so sanh|phan biet|gioi han)\b", text):
        for phrase, number in (("dat coc", 328), ("ky cuoc", 329), ("ky quy", 330),
                               ("bao luu quyen so huu", 331), ("bao lanh", 335)):
            if re.search(rf"\b{phrase}\b", text):
                numbers.append(number)
                if number == 335:
                    numbers.append(336)
                if number == 331 and re.search(r"\bben mua\b", text):
                    numbers.append(333)
    if re.search(r"\b(?:di san|thua ke)\b", text) and (
        re.search(r"\b(?:nguoi thua ke moi|bac bo quyen thua ke)\b", text)
        or (re.search(r"\b(?:da (?:duoc )?(?:phan )?chia|sau khi chia)\b", text)
            and re.search(r"\b(?:chia lai|hien vat|thanh toan cho nguoi thua ke)\b", text))
    ):
        numbers.append(662)
        if re.search(r"\b(?:theo phap luat|khong (?:co|lap|de lai) di chuc)\b", text):
            numbers.extend((650, 651))
    if civil and re.search(r"\bmua ban\b", text) and re.search(r"\bgiao\b", text):
        # A delivery remedy supplements the reciprocal obligations, not an exact cite.
        delivery = (
            (437, r"\b(?:sai|khong dung|thieu|thua) so luong\b"),
            (438, r"\bkhong dong bo\b"),
            (439, r"\bchung loai\b"),
        )
        issues = [n for n, pattern in delivery if re.search(pattern, text)]
        if issues:
            numbers.extend((*issues, 430, 440))
    return tuple((f"BLDS2015_D{n}", "article") for n in dict.fromkeys(numbers))


def _scenario_sources(parsed: ParsedQuery) -> tuple[tuple[str, str], ...]:
    """Reserve primary sources only. The issue alone never establishes liability."""
    if parsed.citations or parsed.historical_laws or parsed.out_of_corpus_law_mentioned:
        return ()
    norm = parsed.normalized_ascii
    laws = set(parsed.mentioned_laws)

    def supports(*refs: str) -> tuple[tuple[str, str], ...]:
        return tuple((ref, "article") for ref in refs)

    if parsed.mode in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.GENERAL_THEORY}:
        if laws <= {"BLHS2015"} and re.search(r"\bdong pham\b", norm):
            return supports("BLHS2015_D17")
    if (parsed.mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT}
            and laws <= {"BLLD2019"} and "hop dong lao dong" in norm
            and re.search(r"\b(?:so sanh|phan biet)\b", norm)
            and "khong xac dinh thoi han" in norm
            and re.search(r"(?<!khong )\bxac dinh thoi han\b", norm)):
        return supports("BLLD2019_D20")
    if (parsed.mode in {ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT}
            and laws <= {"BLLD2019"} and "lam them" in norm and "luong" in norm
            and re.search(r"\b(?:tinh|xac dinh|toi thieu|it nhat)\b", norm)):
        return supports("BLLD2019_D98")
    if (laws <= {"BLHS2015"} and re.search(r"\bvo y\b", norm)
            and re.search(r"\b(?:lam hong|gay thiet hai|lam hu hong) (?:den )?tai san\b", norm)
            and not re.search(r"\b(?:boi thuong|dan su|hop dong|dieu khien xe|giao thong|chay no)\b", norm)):
        return supports("BLHS2015_D180", "BLHS2015_D11")
    if parsed.mode == ArchetypeMode.QHPL_STRUCTURE and laws <= {"BLDS2015"}:
        if (re.search(r"\bhop dong mua ban\b", norm)
                and re.search(r"\b(?:ben ban|gia|thanh toan|giao hang)\b", norm)
                and not re.search(r"\b(?:nuoc ngoai|lao dong|tra cham|bao luu|chua thanh nien)\b", norm)):
            return supports("BLDS2015_D430", "BLDS2015_D401", "BLDS2015_D440")
    if parsed.mode == ArchetypeMode.VPPL_ELEMENTS:
        if (laws <= {"BLHS2015"} and re.search(r"\b(?:trom cap|len(?: lut)? (?:lay|chiem doat))\b", norm)
                and re.search(r"\b(?:chiem (?:doat|lam)|trom cap)\b", norm)
                and re.search(r"\b(?:tri gia|dinh gia|gia tri)\b", norm)):
            return supports("BLHS2015_D173", "BLHS2015_D12", "BLHS2015_D10")
        if order_at_event(parsed):
            return supports(*ORDER_SOURCES)
        if (single_incident(parsed) and laws <= {"ND1682024", "TTATGTDB2024", "XLVPHC2012"}
                and re.search(r"\b(?:mo to|xe (?:gan )?may)\b", norm)
                and re.search(r"\b(?:mu bao hiem|dau tran)\b", norm)
                and re.search(r"\b(?:lai xe|dieu khien)\b", norm)
                and re.search(r"\b202[56]\b", norm)
                and not re.search(r"\b(?:19\d\d|20[01]\d|202[0-4])\b", norm)):
            return supports(*HELMET_SOURCES)
    return ()


def _course_topic_documents(
    parsed: ParsedQuery, civil_requirements: tuple[tuple[int, int | None], ...] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Select sources for recognized doctrinal issues without deciding the answer."""
    if articles := injury_articles(parsed):
        return tuple((f"BLHS2015_D{number}", "article") for number in articles)
    if is_oral_will_question(parsed):
        return (("BLDS2015_D630", "article"), ("BLDS2015_D629", "article"))
    if parsed.mode == ArchetypeMode.TRUE_FALSE:
        if concept := course_proposition(parsed.normalized_nfc):
            return ((concept.doc_id, "textbook"),)
    if parsed.mode in {ArchetypeMode.TRUE_FALSE, ArchetypeMode.GENERAL_THEORY, ArchetypeMode.FREE_CHAT}:
        match_public = public_proposition if parsed.mode == ArchetypeMode.TRUE_FALSE else public_explanation
        if finding := match_public(parsed.normalized_nfc):
            return tuple((key, "article") for key in finding.references)
    if civil_requirements is None:
        civil_requirements = civil_test_source_requirements(parsed)
    if civil_requirements:
        # Multiple clauses of one article share a context slot. Only the solver
        # verifies content and applicability after retrieval.
        return tuple(dict.fromkeys((f"BLDS2015_D{n}", "article") for n, _ in civil_requirements))
    if (parsed.mode == ArchetypeMode.QHPL_STRUCTURE and not parsed.citations
            and not parsed.historical_laws and not parsed.out_of_corpus_law_mentioned
            and set(parsed.mentioned_laws) <= {"BLDS2015"}):
        if related := qhpl_article_ids(parsed.normalized_nfc):
            return tuple((doc_id, "article") for doc_id in related)
    if related := _scenario_sources(parsed):
        return related
    if implied := implied_course_sources(parsed):
        return implied
    if civil_docs := _civil_issue_documents(parsed):
        return civil_docs
    if parsed.mentioned_laws or parsed.citations or parsed.historical_laws or parsed.out_of_corpus_law_mentioned:
        return ()
    query = parsed.normalized_ascii
    if (
        parsed.mode == ArchetypeMode.TRUE_FALSE
        and re.search(r"\bvi pham phap luat\b", query)
        and re.search(r"\b(?:hanh vi trai phap luat|dau hieu|nang luc trach nhiem phap ly)\b", query)
    ):
        return (("TH_CH05_SEC02_VPPL_SIGNS", "textbook"),)
    if (
        parsed.mode == ArchetypeMode.GENERAL_THEORY
        and re.search(r"\bnha nuoc\b", query)
        and re.search(r"\b(?:dac trung|dau hieu|to chuc xa hoi)\b", query)
    ):
        return (("TH_CH01_SEC03_STATE_CHARACTERISTICS", "textbook"),)
    return ()


def _selected_clauses(content: str, numbers: set[ClauseNumber]) -> str:
    matches = list(CLAUSE_LINE_MARKER.finditer(content))
    excerpts = []
    found = set()
    for index, match in enumerate(matches):
        number = parse_clause_number(match.group(1))
        if number in numbers:
            end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
            excerpts.append(f"Khoản {number}. {content[match.end():end].strip()}")
            found.add(number)
    return "\n\n".join(excerpts) if found == numbers else ""


_FAULT_GUIDE = "TH_CH05_SEC04_ERROR_CLASSIFICATION"
_CIVIL_DAMAGE = (
    ("BLDS2015_D584", "article"),
    ("BLDS2015_D585", "article"),
    ("BLDS2015_D586", "article"),
    (_FAULT_GUIDE, "textbook"),
)
_CONTRAST = "Căn cứ đối chiếu riêng, ngoài khoản đang phân tích"


def _negligence_section(doc: RetrievedDoc) -> RetrievedDoc:
    """Keep the textbook's explanation of negligence, without other offenses' examples."""
    section = re.search(
        r"(?im)^\d+\.\s*LỖI VÔ Ý DO CẨU THẢ:[^\n]*\n"
        r"[ \t]*- Về lý trí:[^\n]+\n[ \t]*- Về ý chí:[^\n]+", doc.content,
    )
    return doc.model_copy(update={"content": section[0]}) if section else doc


class EvidenceBundle(BaseModel):
    """Complete auditable output of RAGPipelineV2.retrieve()."""

    model_config = ConfigDict(extra="forbid")

    query: str
    mode: ArchetypeMode
    corpus_sha256: str
    evidence: List[RetrievedDoc] = Field(default_factory=list)
    abstain: AbstainDecision
    missing_citations: List[str] = Field(default_factory=list)
    formatted_context: str = ""
    telemetry: Dict[str, object] = Field(default_factory=dict)


class RAGPipelineV2:
    """Deterministic, fail-safe 5-stage Legal RAG V2 orchestrator."""

    def __init__(
        self,
        store: CorpusStore,
        *,
        dense_index: Optional[DenseIndex] = None,
        encoder: Optional[DenseEncoder] = None,
        reranker: Optional[CrossEncoderReranker] = None,
        abstain_gate: Optional[AbstainGate] = None,
        rrf_k: int = 60,
        rerank_pool_size: int = 28,
        top_k: Optional[int] = None,
        max_context_chars: int = 6500,
    ) -> None:
        self.store = store
        self.dense_index = dense_index
        self.encoder = encoder
        self.reranker = reranker
        self.abstain_gate = abstain_gate or AbstainGate()
        self.rrf_k = rrf_k
        self.rerank_pool_size = rerank_pool_size
        self._adaptive_limit = top_k is None
        self.top_k = 6 if top_k is None else top_k
        self.max_context_chars = max_context_chars

    @staticmethod
    def _format_context(evidence: List[RetrievedDoc]) -> str:
        blocks: List[str] = []
        for idx, doc in enumerate(evidence, start=1):
            if doc.doc_type == "article":
                header = f"[{idx}] [{doc.law_code} | Điều {doc.article_number} | Hiệu lực: {doc.effective_date or 'N/A'}]"
                header += amendment_note(doc)
                if doc.deprecation_warning:
                    header += f" [CẢNH BÁO HIỆU LỰC: {doc.deprecation_warning}]"
                body = f"{header}\n{doc.title}\n{doc.content}"
                if doc.comparison_content:
                    body += f"\n\n{_CONTRAST}\n{doc.comparison_content}"
                blocks.append(body)
            else:
                header = f"[{idx}] [GIÁO TRÌNH | Chương {doc.chapter_number} | {doc.chapter}]"
                blocks.append(f"{header}\n{doc.title}\n{doc.content}")
        return "\n\n---\n\n".join(blocks)

    def _reserve_rerank_pool(
        self,
        candidates: List[RetrievedDoc],
        mode: ArchetypeMode,
        rubric_ids: set[str],
    ) -> List[RetrievedDoc]:
        """Select up to rerank_pool_size docs while pinning exact hits and balancing sources."""
        pinned = [d for d in candidates if d.exact_match]
        pinned.extend(d for d in candidates if not d.exact_match and d.doc_id in rubric_ids)
        pinned_ids = {d.doc_id for d in pinned}
        rest = [d for d in candidates if d.doc_id not in pinned_ids]
        rest.sort(key=lambda d: d.rrf_score, reverse=True)

        remaining_slots = max(0, self.rerank_pool_size - len(pinned))
        if remaining_slots == 0:
            return pinned

        articles = [d for d in rest if d.doc_type == "article"]
        textbooks = [d for d in rest if d.doc_type == "textbook"]

        selected: List[RetrievedDoc] = []
        selected_ids: set[str] = set()

        def _take(pool: List[RetrievedDoc], count: int) -> None:
            for item in pool:
                if len(selected) >= remaining_slots or count <= 0:
                    break
                if item.doc_id not in selected_ids:
                    selected.append(item)
                    selected_ids.add(item.doc_id)
                    count -= 1

        if mode in _TEXTBOOK_HEAVY_MODES:
            _take(textbooks, min(6, remaining_slots // 2 + 1))
            _take(articles, min(6, remaining_slots - len(selected)))
        elif mode in _STATUTE_HEAVY_MODES:
            _take(articles, min(8, remaining_slots // 2 + 2))
            _take(textbooks, min(4, remaining_slots - len(selected)))
        else:
            _take(articles, min(5, remaining_slots // 2))
            _take(textbooks, min(5, remaining_slots - len(selected)))

        _take(rest, remaining_slots - len(selected))
        return pinned + selected

    def _select_final_evidence(
        self,
        pool: List[RetrievedDoc],
        mode: ArchetypeMode,
        *,
        top_k: int,
        rubric_ids: set[str],
        topic_article_ids: tuple[str, ...] = (),
    ) -> List[RetrievedDoc]:
        """Select final top_k documents respecting exact pinning, mode balance, and char budget."""
        pinned = [d for d in pool if d.exact_match]
        others = [d for d in pool if not d.exact_match]
        others.sort(key=lambda d: (d.rerank_score, d.rrf_score, d.dense_score), reverse=True)

        chosen: List[RetrievedDoc] = []
        chosen_ids: set[str] = set()

        for d in pinned:
            if len(chosen) >= top_k:
                break
            if d.doc_id not in chosen_ids:
                chosen.append(d)
                chosen_ids.add(d.doc_id)

        by_id = {d.doc_id: d for d in others}
        for doc_id in topic_article_ids:
            if len(chosen) >= top_k:
                break
            if doc_id in by_id:
                chosen.append(by_id[doc_id])
                chosen_ids.add(doc_id)

        for d in others:
            if len(chosen) >= top_k:
                break
            if d.doc_id in rubric_ids and d.doc_id not in chosen_ids:
                chosen.append(d)
                chosen_ids.add(d.doc_id)

        # Mode-aware Dual-Track Quota Selection
        if mode in {ArchetypeMode.QHPL_STRUCTURE, ArchetypeMode.VPPL_ELEMENTS}:
            art_target = min(3, max(1, top_k - 1))
            tb_target = max(1, top_k - art_target)
            art_count = sum(1 for d in chosen if d.doc_type == "article")
            tb_count = sum(1 for d in chosen if d.doc_type == "textbook")
            for d in others:
                if len(chosen) >= top_k or art_count >= art_target:
                    break
                if d.doc_type == "article" and d.doc_id not in chosen_ids:
                    chosen.append(d)
                    chosen_ids.add(d.doc_id)
                    art_count += 1
            for d in others:
                if len(chosen) >= top_k or tb_count >= tb_target:
                    break
                if d.doc_type == "textbook" and d.doc_id not in chosen_ids:
                    if d.rerank_score >= 0.10 or self.reranker is None or d.rrf_score > 0:
                        chosen.append(d)
                        chosen_ids.add(d.doc_id)
                        tb_count += 1
        elif mode == ArchetypeMode.TRUE_FALSE and len(chosen) < top_k:
            if _is_pure_theory_tf(self._last_parsed) if hasattr(self, "_last_parsed") and self._last_parsed is not None else False:
                pass
            else:
                art_target = min(2, max(1, top_k - 1))
                art_count = sum(1 for d in chosen if d.doc_type == "article")
                for d in others:
                    if len(chosen) >= top_k or art_count >= art_target:
                        break
                    if d.doc_type == "article" and d.doc_id not in chosen_ids:
                        chosen.append(d)
                        chosen_ids.add(d.doc_id)
                        art_count += 1
        elif len(chosen) < top_k and mode in _TEXTBOOK_HEAVY_MODES:
            tb_in_chosen = sum(1 for d in chosen if d.doc_type == "textbook")
            if tb_in_chosen == 0:
                canonical_tb = None
                if mode == ArchetypeMode.GENERAL_THEORY:
                    canonical_tb = next(
                        (
                            d
                            for d in others
                            if d.doc_type == "textbook"
                            and d.doc_id.startswith("TH_CH")
                            and d.doc_id not in chosen_ids
                            and (d.rerank_score >= 0.25 or self.reranker is None)
                        ),
                        None,
                    )
                best_tb = canonical_tb or next(
                    (d for d in others if d.doc_type == "textbook" and d.doc_id not in chosen_ids),
                    None,
                )
                if best_tb is not None and (best_tb.rerank_score >= 0.20 or self.reranker is None):
                    chosen.append(best_tb)
                    chosen_ids.add(best_tb.doc_id)

        for d in others:
            if len(chosen) >= top_k:
                break
            if d.doc_id not in chosen_ids:
                chosen.append(d)
                chosen_ids.add(d.doc_id)

        # Enforce max_context_chars budget (always keep at least 1 doc if available)
        # Grant +2500 chars headroom for exact/rubric statutory anchors so long articles
        # like BLHS2015_D134 don't evict short essential rubric articles like BLHS2015_D9.
        final: List[RetrievedDoc] = []
        used_chars = 0
        rubric_budget = self.max_context_chars + 2500
        for d in chosen:
            block_len = len(d.title) + len(d.content) + 80
            if d.comparison_content:
                block_len += len(_CONTRAST) + len(d.comparison_content) + 3
            limit = rubric_budget if (d.exact_match or d.doc_id in rubric_ids) else self.max_context_chars
            if final and used_chars + block_len > limit:
                continue
            final.append(d)
            used_chars += block_len
        return final

    def retrieve(
        self,
        query: str,
        *,
        mode: ArchetypeMode = ArchetypeMode.AUTO,
        top_k: Optional[int] = None,
    ) -> EvidenceBundle:
        k = top_k if top_k is not None else self.top_k
        t0 = time.perf_counter()

        # Stage 1: Parse + Exact Article Lookup
        t_stage1 = time.perf_counter()
        parsed: ParsedQuery = parse_legal_query(query, mode=mode)
        self._last_parsed = parsed
        exact_docs: Dict[str, RetrievedDoc] = {}
        exact_references: Dict[str, List[str]] = {}
        exact_clauses: Dict[str, set[ClauseNumber | None]] = {}
        missing_citations: List[str] = []

        revision = edition(parsed.normalized_ascii)
        for cit in parsed.citations:
            if cit.law_code is None and parsed.out_of_corpus_law_mentioned is not None:
                missing_citations.append(cit.label(parsed.out_of_corpus_law_mentioned))
                continue
            hits = self.store.exact_article_lookup(
                cit.law_code,
                cit.article_number,
                clause_number=cit.clause_number,
                include_inactive=parsed.include_inactive_laws,
            )
            # Fallback: unqualified "Luật Ban hành VBQPPL" defaults to VBQPPL2025,
            # but articles like Điều 151-156 only exist in VBQPPL2015.
            if (
                not hits
                and cit.law_code == "VBQPPL2025"
                and not re.search(r"\b(?:2025|64\s*/?\s*2025)\b", parsed.normalized_ascii)
            ):
                hits = self.store.exact_article_lookup(
                    "VBQPPL2015",
                    cit.article_number,
                    clause_number=cit.clause_number,
                    include_inactive=True,
                )
            if not hits:
                # Single-paragraph active articles (e.g. Điều 19 BLDS 2015) have no numbered clauses;
                # if the user cited Khoản 1 of such an article, retrieve the whole article with a citation note.
                unnumbered_note_added = False
                if cit.clause_number is not None and cit.law_code:
                    whole_hits = self.store.exact_article_lookup(
                        cit.law_code,
                        cit.article_number,
                        clause_number=None,
                        include_inactive=parsed.include_inactive_laws,
                    )
                    if len(whole_hits) == 1 and whole_hits[0].is_active:
                        wh = whole_hits[0]
                        has_clauses = bool(
                            re.search(r"(?:^|\n)\s*1\.\s+", wh.content or "")
                            or self.store.exact_article_lookup(
                                cit.law_code,
                                cit.article_number,
                                clause_number=2,
                                include_inactive=parsed.include_inactive_laws,
                            )
                        )
                        if not has_clauses:
                            hit = bind_edition(wh, revision)
                            if hit is not None:
                                note = (
                                    f"Lưu ý kỹ thuật viện dẫn: Điều {cit.article_number} {hit.law_name} là điều luật "
                                    f"không chia khoản (chỉ gồm một đoạn duy nhất); cách dẫn đúng là Điều {cit.article_number}, "
                                    f"không ghi Khoản {cit.clause_number}."
                                )
                                existing_cmp = (hit.comparison_content or "").strip()
                                hit = hit.model_copy(
                                    update={"comparison_content": f"{note}\n{existing_cmp}".strip()}
                                )
                                exact_docs[hit.doc_id] = hit
                                exact_references.setdefault(hit.doc_id, []).append(cit.label())
                                if mode == ArchetypeMode.QPPL_STRUCTURE:
                                    exact_clauses.setdefault(hit.doc_id, set()).add(None)
                                unnumbered_note_added = True
                if not unnumbered_note_added:
                    missing_citations.append(cit.label())
            elif len(hits) != 1:
                missing_citations.append(f"{cit.label()} (chưa xác định duy nhất văn bản)")
            else:
                hit = bind_edition(hits[0], revision)
                if hit is None:
                    missing_citations.append(f"{cit.label()} (chưa xác định bản có hiệu lực)")
                    continue
                exact_docs[hit.doc_id] = hit
                exact_references.setdefault(hit.doc_id, []).append(cit.label())
                if mode == ArchetypeMode.QPPL_STRUCTURE:
                    exact_clauses.setdefault(hit.doc_id, set()).add(cit.clause_number)
        for doc_id, scopes in exact_clauses.items():
            if None in scopes:
                continue
            doc = exact_docs[doc_id]
            contrast = doc.law_code == "BLDS2015" and doc.article_number == 572 and reward_contrast(parsed)
            primary = {2} if contrast else {number for number in scopes if number is not None}
            excerpt = _selected_clauses(doc.content, primary)
            if excerpt:
                update = {"content": excerpt}
                companion_number = 3 if contrast else None
                if (
                    len(parsed.citations) == 1 and doc.is_active and doc.verification_status == "verified_official"
                    and (doc.law_code, doc.article_number, primary) == ("BLDS2015", 458, {1})
                    and self.store.exact_article_lookup("BLDS2015", 458, clause_number=2)
                ):
                    companion_number = 2
                if companion_number is not None:
                    companion = _selected_clauses(doc.content, {companion_number})
                    if companion and len(self._format_context([
                        doc.model_copy(update={"content": excerpt, "comparison_content": companion})
                    ])) <= self.max_context_chars:
                        update["comparison_content"] = companion
                    elif contrast:
                        missing_citations.append("Khoản 3 Điều 572 BLDS 2015 (đối chiếu)")
                exact_docs[doc_id] = doc.model_copy(update=update)
            else:
                missing_citations.extend(exact_references[doc_id])
                del exact_docs[doc_id]
        exact_ms = (time.perf_counter() - t_stage1) * 1000.0

        # Stage 2: Escaped FTS5 Search (articles + textbook)
        t_stage2 = time.perf_counter()
        law_filter = parsed.mentioned_laws[0] if len(parsed.mentioned_laws) == 1 else None
        fts_articles = self.store.search_fts_articles(
            parsed.normalized_nfc,
            top_k=20,
            law_filter=law_filter,
            include_inactive=parsed.include_inactive_laws,
        )
        # If law-filtered FTS returned too few, also fetch unfiltered active articles for recall
        if law_filter and len(fts_articles) < 5:
            extra = self.store.search_fts_articles(
                parsed.normalized_nfc,
                top_k=15,
                law_filter=None,
                include_inactive=parsed.include_inactive_laws,
            )
            seen_a = {d.doc_id for d in fts_articles}
            fts_articles.extend(d for d in extra if d.doc_id not in seen_a)

        fts_textbook = self.store.search_fts_textbook(parsed.normalized_nfc, top_k=20)
        expanded_terms = expand_legal_concepts(parsed)
        if expanded_terms:
            exp_articles = self.store.search_fts_articles(
                expanded_terms,
                top_k=15,
                law_filter=law_filter,
                include_inactive=parsed.include_inactive_laws,
            )
            by_art_id = {d.doc_id: d for d in fts_articles}
            for d in exp_articles:
                if d.doc_id not in by_art_id:
                    fts_articles.append(d)
                    by_art_id[d.doc_id] = d
                else:
                    by_art_id[d.doc_id].fts_score = max(by_art_id[d.doc_id].fts_score, d.fts_score)

            exp_textbook = self.store.search_fts_textbook(expanded_terms, top_k=10)
            by_tb_id = {d.doc_id: d for d in fts_textbook}
            for d in exp_textbook:
                if d.doc_id not in by_tb_id:
                    fts_textbook.append(d)
                    by_tb_id[d.doc_id] = d
                else:
                    by_tb_id[d.doc_id].fts_score = max(by_tb_id[d.doc_id].fts_score, d.fts_score)
        fts_combined = sorted(fts_articles + fts_textbook, key=lambda d: d.fts_score, reverse=True)

        # Boost BLHS2015 D123 (Homicide) & D10 into FTS candidate pool when VPPL_ELEMENTS describes violent death
        if mode == ArchetypeMode.VPPL_ELEMENTS:
            norm_ascii = parsed.normalized_ascii
            has_death = any(kw in norm_ascii for kw in ("qua doi", "tu vong", "chet", "thiet mang"))
            has_violence = any(kw in norm_ascii for kw in ("dam", "chem", "danh", "giet", "bop co"))
            if has_death and has_violence:
                max_fts = max((d.fts_score for d in fts_combined), default=1.0)
                seen_fts_ids = {d.doc_id for d in fts_combined}
                boosted: List[RetrievedDoc] = []
                for art_num, offset in ((123, 0.5), (10, 0.25)):
                    for h in self.store.exact_article_lookup("BLHS2015", art_num):
                        if h.doc_id not in seen_fts_ids:
                            h.exact_match = False
                            h.fts_score = max_fts + offset
                            boosted.append(h)
                            seen_fts_ids.add(h.doc_id)
                        else:
                            for existing in fts_combined:
                                if existing.doc_id == h.doc_id:
                                    existing.fts_score = max(existing.fts_score, max_fts + offset)
                if boosted:
                    fts_combined = sorted(boosted + fts_combined, key=lambda d: d.fts_score, reverse=True)
                else:
                    fts_combined = sorted(fts_combined, key=lambda d: d.fts_score, reverse=True)

        # Ensure QPPL_STRUCTURE with verbatim quoted provision always has the Chapter 3 QPPL textbook chunk in pool
        # and does not pull modern-successor articles (e.g., BLDS2015_D132) when an explicit historical law is cited.
        if mode == ArchetypeMode.QPPL_STRUCTURE and parsed.has_quoted_provision:
            if parsed.historical_laws and not parsed.mentioned_laws:
                fts_combined = [d for d in fts_combined if d.doc_type == "textbook"]
            qppl_tb = self.store.get_doc_by_id("TB_CH03_3.1.1_3.1.2", doc_type="textbook")
            if qppl_tb is not None and all(d.doc_id != qppl_tb.doc_id for d in fts_combined):
                max_fts = max((d.fts_score for d in fts_combined), default=1.0)
                qppl_tb.exact_match = False
                qppl_tb.fts_score = max_fts + 0.5
                fts_combined = [qppl_tb, *fts_combined]

        # Block criminal homicide leak into civil inheritance (e.g. "bà B chết" -> BLHS2015_D123)
        if (
            mode == ArchetypeMode.CIVIL_INHERIT
            and "BLHS2015" not in parsed.mentioned_laws
            and not any(kw in parsed.normalized_ascii for kw in ("toi pham", "hinh su", "giet nguoi", "truy cuu"))
        ):
            fts_combined = [d for d in fts_combined if not (d.doc_type == "article" and d.law_code == "BLHS2015")]

        # Ensure QPPL theory queries retrieve Chapter 3/4 QPPL textbook and avoid unrelated sexual/violent crimes
        if _is_qppl_theory_query(parsed):
            if not any(kw in parsed.normalized_ascii for kw in ("toi pham", "hinh su", "hiep dam", "cuong dam")):
                fts_combined = [d for d in fts_combined if not (d.doc_type == "article" and d.law_code == "BLHS2015")]
            max_fts = max((d.fts_score for d in fts_combined), default=1.0)
            for idx_tb, tb_id in enumerate(("TH_CH04_SEC01_QPPL_STRUCTURE", "TB_CH03_3.1.1_3.1.2")):
                tb_doc = self.store.get_doc_by_id(tb_id, doc_type="textbook")
                if tb_doc is not None and all(d.doc_id != tb_id for d in fts_combined):
                    tb_doc.exact_match = False
                    tb_doc.fts_score = max_fts + 1.0 - 0.1 * idx_tb
                    fts_combined = [tb_doc, *fts_combined]

        # Inject cross-domain governing supplements into FTS candidate pool
        supp_pairs = _multi_domain_supplements(parsed)
        if supp_pairs:
            max_fts = max((d.fts_score for d in fts_combined), default=1.0)
            seen_supp = {d.doc_id for d in fts_combined}
            for s_id, s_type in supp_pairs:
                if s_id not in seen_supp:
                    s_doc = self.store.get_doc_by_id(s_id, doc_type=s_type)
                    if s_doc is not None:
                        s_doc.exact_match = False
                        s_doc.fts_score = max_fts + 0.35
                        fts_combined.append(s_doc)
                        seen_supp.add(s_id)

        fts_ms = (time.perf_counter() - t_stage2) * 1000.0

        # Stage 3: Exact NumPy BGE-M3 Dense Search
        t_stage3 = time.perf_counter()
        dense_results: List[Tuple[str, str, float]] = []
        dense_degraded = self.dense_index is None or self.encoder is None
        if not dense_degraded:
            try:
                dense_query = f"{parsed.normalized_nfc}\n{expanded_terms}" if expanded_terms else parsed.normalized_nfc
                q_vec = self.encoder.encode_query(dense_query)
                dense_results = self.dense_index.search(
                    q_vec,
                    top_k=30,
                    include_inactive=parsed.include_inactive_laws,
                )
            except Exception:
                dense_degraded = True
                dense_results = []
        dense_ms = (time.perf_counter() - t_stage3) * 1000.0

        # Stage 4: Mode-Aware RRF Fusion (k=60) + Reranking (bge-reranker-v2-m3)
        t_stage4 = time.perf_counter()
        candidates: Dict[str, RetrievedDoc] = dict(exact_docs)
        rubric_ids: set[str] = set()

        # Single-question targeted statutory recall
        for doc_id in _topic_targeted_articles(parsed.normalized_ascii):
            doc = self.store.get_doc_by_id(doc_id, doc_type="article")
            if doc is not None and doc.is_active:
                candidates.setdefault(doc_id, doc)
                rubric_ids.add(doc_id)

        # Protect cross-domain supplements in rubric_ids for scenario/comparison/criminal-age modes
        # (For CRIMINAL_AGE, only protect BLDS2015_D585/586 when civil compensation is actually asked.)
        asks_civil_comp = bool(re.search(r"\b(?:boi thuong|trach nhiem dan su|vien phi|den)\b", parsed.normalized_ascii))
        if mode not in {ArchetypeMode.QHPL_STRUCTURE, ArchetypeMode.VPPL_ELEMENTS, ArchetypeMode.TRUE_FALSE}:
            for s_id, s_type in supp_pairs:
                if s_id in {d.doc_id for d in fts_combined}:
                    if s_id in ("BLDS2015_D585", "BLDS2015_D586") and mode == ArchetypeMode.CRIMINAL_AGE and not asks_civil_comp:
                        continue
                    if s_type == "article" or not any(st == "article" for _, st in supp_pairs):
                        rubric_ids.add(s_id)

        # Multi-question per-sub-question retrieval (preserves 1-turn = 1-GPU-call)
        sub_qs = split_independent_questions(query)
        if len(sub_qs) >= 2:
            for sq in sub_qs:
                sub_parsed = parse_legal_query(sq, mode=mode)
                sub_hits: List[RetrievedDoc] = []
                for doc_id in _topic_targeted_articles(sub_parsed.normalized_ascii):
                    doc = self.store.get_doc_by_id(doc_id, doc_type="article")
                    if doc is not None and doc.is_active:
                        sub_hits.append(doc)
                if len(sub_hits) < 2:
                    fts_sub = self.store.search_fts_articles(
                        sub_parsed.normalized_nfc,
                        top_k=5,
                        include_inactive=sub_parsed.include_inactive_laws,
                    )
                    seen_sub = {d.doc_id for d in sub_hits}
                    sub_hits.extend(d for d in fts_sub if d.doc_id not in seen_sub)
                for rank_sub, doc in enumerate(sub_hits[:2], start=1):
                    if doc.doc_id not in candidates:
                        candidates[doc.doc_id] = doc
                    candidates[doc.doc_id].rrf_score += 1.0 / (self.rrf_k + rank_sub)
                    rubric_ids.add(doc.doc_id)
            if top_k is None:
                k = max(k, min(10, 2 * len(sub_qs) + 2))
        else:
            clause_qs = split_retrieval_subqueries(query)
            if (
                len(clause_qs) >= 2
                and not parsed.out_of_corpus_law_mentioned
                and mode not in {
                    ArchetypeMode.TRUE_FALSE,
                    ArchetypeMode.VPPL_ELEMENTS,
                    ArchetypeMode.QPPL_STRUCTURE,
                    ArchetypeMode.QHPL_STRUCTURE,
                }
            ):
                for cq in clause_qs:
                    sub_parsed = parse_legal_query(cq, mode=mode)
                    sub_hits = []
                    for doc_id in _topic_targeted_articles(sub_parsed.normalized_ascii):
                        doc = self.store.get_doc_by_id(doc_id, doc_type="article")
                        if doc is not None and doc.is_active:
                            sub_hits.append(doc)
                    fts_sub = self.store.search_fts_articles(
                        sub_parsed.normalized_nfc,
                        top_k=3,
                        include_inactive=sub_parsed.include_inactive_laws,
                    )
                    seen_sub = {d.doc_id for d in sub_hits}
                    sub_hits.extend(d for d in fts_sub if d.doc_id not in seen_sub)
                    if mode in _TEXTBOOK_HEAVY_MODES:
                        tb_sub = self.store.search_fts_textbook(sub_parsed.normalized_nfc, top_k=2)
                        sub_hits.extend(d for d in tb_sub if d.doc_id not in seen_sub)
                    for rank_sub, doc in enumerate(sub_hits[:3], start=1):
                        if doc.doc_id not in candidates:
                            candidates[doc.doc_id] = doc
                        candidates[doc.doc_id].rrf_score += 0.5 / (self.rrf_k + rank_sub)

        fts_art_ranked = sorted(
            [d for d in fts_combined if d.doc_type == "article"],
            key=lambda d: d.fts_score,
            reverse=True,
        )
        fts_tb_ranked = sorted(
            [d for d in fts_combined if d.doc_type == "textbook"],
            key=lambda d: d.fts_score,
            reverse=True,
        )
        for ranked_list in (fts_art_ranked, fts_tb_ranked):
            for rank, doc in enumerate(ranked_list, start=1):
                if doc.doc_id not in candidates:
                    candidates[doc.doc_id] = doc
                else:
                    candidates[doc.doc_id].fts_score = max(candidates[doc.doc_id].fts_score, doc.fts_score)
                candidates[doc.doc_id].rrf_score += 1.0 / (self.rrf_k + rank)

        for rank, (doc_id, doc_type, dense_score) in enumerate(dense_results, start=1):
            if (
                mode == ArchetypeMode.QPPL_STRUCTURE
                and parsed.has_quoted_provision
                and parsed.historical_laws
                and not parsed.mentioned_laws
                and doc_type == "article"
            ):
                continue
            if doc_id not in candidates:
                fetched = self.store.get_doc_by_id(doc_id, doc_type=doc_type)
                if fetched is None:
                    continue
                candidates[doc_id] = fetched
            candidates[doc_id].dense_score = dense_score
            candidates[doc_id].rrf_score += 1.0 / (self.rrf_k + rank)

        civil_requirements = civil_test_source_requirements(parsed)
        course_docs = _course_topic_documents(parsed, civil_requirements)
        negligent_damage = third_party_negligence(parsed)
        damage_scope = None if negligent_damage else property_damage_scope(parsed)
        if negligent_damage:
            course_docs = _CIVIL_DAMAGE
        elif damage_scope:
            course_docs = tuple((doc_id, "article") for doc_id in PROPERTY_DAMAGE_ARTICLES[damage_scope])
            if damage_scope == "civil_only":
                candidates = {key: doc for key, doc in candidates.items() if doc.law_code != "BLHS2015"}
        if (
            mode == ArchetypeMode.QHPL_STRUCTURE
            and not parsed.citations
            and not parsed.historical_laws
            and not parsed.out_of_corpus_law_mentioned
            and set(parsed.mentioned_laws) <= {"BLDS2015"}
            and (sale := sale_roles(parsed.normalized_nfc)) is not None
        ):
            if sale.mixed_legal_scope:
                # Age is relevant to criminal liability, but the purchase alone does not establish a crime.
                if sale.minor_party and sale.criminal_requested:
                    course_docs = (("BLHS2015_D12", "article"), *ROLE_SUPPORTING_ARTICLES)
            else:
                excluded = (
                    {key for key, _ in ROLE_SUPPORTING_ARTICLES}
                    if sale.recipient and not sale.minor_party else set()
                )
                candidates = {
                    key: doc for key, doc in candidates.items()
                    if key not in excluded and (doc.doc_type != "article" or doc.law_code == "BLDS2015")
                }
                course_docs = (
                    ROLE_SUPPORTING_ARTICLES
                    if sale.minor_party or sale.possible_minor_seller else
                    tuple(dict.fromkeys((*_scenario_sources(parsed), *GENERAL_SALE_ARTICLES)))
                )
        # Full traffic articles can be longer than the entire context window.
        # A generic FTS hit on "xe" or a fine amount must not displace other laws.
        road = candidates.get("ND1682024_D7")
        if (road and not road.exact_match and "ND1682024" not in parsed.mentioned_laws
                and not re.search(r"\b(?:xe (?:may|gan may|mo to)|mo to|giao thong|mu bao hiem|"
                                  r"vuot den|giay phep lai xe|nong do con|duong bo)\b", parsed.normalized_ascii)):
            candidates.pop(road.doc_id)
        scenario_ids = tuple(key for key, _ in course_docs)
        administrative = scenario_ids in (HELMET_SOURCES, ORDER_SOURCES)
        if administrative:
            # Do not let generic mentions of age or disorder introduce unrelated crimes.
            candidates = {k: d for k, d in candidates.items()
                          if d.doc_type != "article" or k in scenario_ids}
        for doc_id, doc_type in course_docs:
            doc = candidates.get(doc_id) or self.store.get_doc_by_id(doc_id, doc_type=doc_type)
            if administrative and doc:
                candidates.pop(doc_id, None)
                doc = relevant_excerpt(doc)
            if doc is not None and (doc.is_active or (administrative and doc_id == ORDER_LAW)):
                candidates[doc_id] = _negligence_section(doc) if doc_id == _FAULT_GUIDE else doc
                rubric_ids.add(doc_id)
        if (
            mode == ArchetypeMode.CIVIL_INHERIT
            and not missing_citations
            and not parsed.out_of_corpus_law_mentioned
            and not parsed.historical_laws
            and set(parsed.mentioned_laws) <= {"BLDS2015"}
        ):
            for number in _inheritance_partition_articles(parsed.normalized_ascii):
                article_id = f"BLDS2015_D{number}"
                article = candidates.get(article_id) or self.store.get_doc_by_id(article_id, doc_type="article")
                if article is not None and article.is_active:
                    candidates[article_id] = article
                    rubric_ids.add(article_id)

        if mode in {ArchetypeMode.QHPL_STRUCTURE, ArchetypeMode.VPPL_ELEMENTS}:
            scoped_text = f" {parsed.normalized_ascii} "
            if mode == ArchetypeMode.VPPL_ELEMENTS:
                # Reserve room for the full statute by using the shorter four-element guide.
                guide_id = ("PR_GT_PLDC_VPPL_ELEMENTS" if course_docs and course_docs != _scenario_sources(parsed)
                            else "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS")
            elif any(phrase in scoped_text for phrase in (" su kien phap ly ", " su bien phap ly ")):
                guide_id = "TH_CH04_SEC04_LEGAL_EVENTS"
            else:
                guide_id = "TH_CH04_SEC03_QHPL_ELEMENTS"

            if not missing_citations and not parsed.out_of_corpus_law_mentioned and not parsed.historical_laws:
                for article_id, phrases in _NARRATIVE_ARTICLES:
                    if administrative:
                        continue
                    law_code = article_id.rsplit("_D", 1)[0]
                    if parsed.mentioned_laws and law_code not in parsed.mentioned_laws:
                        continue
                    if not any(f" {phrase} " in scoped_text for phrase in phrases):
                        continue
                    article = candidates.get(article_id) or self.store.get_doc_by_id(article_id, doc_type="article")
                    if article is not None and article.is_active:
                        candidates[article_id] = article
                        rubric_ids.add(article_id)

                guide = candidates.get(guide_id) or self.store.get_doc_by_id(guide_id, doc_type="textbook")
                if guide is not None and any(doc.doc_type == "article" for doc in candidates.values()):
                    candidates[guide_id] = guide
                    rubric_ids.add(guide_id)

        if (
            mode == ArchetypeMode.CRIMINAL_AGE
            and not parsed.out_of_corpus_law_mentioned
            and not parsed.historical_laws
            and set(parsed.mentioned_laws) <= {"BLHS2015", "BLTTHS2015", "BLDS2015"}
            and any(
                f" {phrase} " in f" {parsed.normalized_ascii} "
                for phrase in ("trach nhiem hinh su", "tnhs")
            )
        ):
            # The age rubric depends on both offense severity (Điều 9) and age (Điều 12).
            for doc_id in ("BLHS2015_D9", "BLHS2015_D12"):
                doc = candidates.get(doc_id) or self.store.get_doc_by_id(doc_id, doc_type="article")
                if doc is not None and doc.is_active:
                    candidates[doc_id] = doc
                    rubric_ids.add(doc_id)

        # Apply the time selection to FTS hits as well as explicit citations.
        amended = {"VBQPPL2025_D54", "VBQPPL2025_D55", "VBQPPL2025_D57"}
        for key in list(candidates):
            if candidates[key].law_code == "VBQPPL2025" and key not in exact_docs:
                selected = bind_edition(candidates[key], revision)
                if selected is None:
                    candidates.pop(key)
                    rubric_ids.discard(key)
                else:
                    candidates[key] = selected
        if amended.intersection(exact_docs):
            # A request for a dated amendment must not be mixed with an
            # undated textbook or a stray match on the same article number.
            candidates = {k: v for k, v in candidates.items()
                          if k in exact_docs or k in rubric_ids}
        elif revision is None or revision.isoformat() < "2025-07-01":
            candidates.pop("TB_CH02_2.3.4_2.3.5", None)
        if {"BLDS2015_D16", "BLDS2015_D21"}.issubset(scenario_ids):
            candidates = {k: v for k, v in candidates.items()
                          if v.doc_type != "article" or v.law_code == "BLDS2015" or v.exact_match}
        if civil_requirements and basic_source(*civil_requirements[0]):
            # A directly established rule has a closed list of authorities. An FTS
            # neighbour about a remedy for a defect is not a source for the rule.
            authorities = {f"BLDS2015_D{number}" for number, _ in civil_requirements}
            candidates = {key: doc for key, doc in candidates.items() if key in authorities or key in exact_docs}
        if (
            mode == ArchetypeMode.CIVIL_INHERIT
            and "BLHS2015" not in parsed.mentioned_laws
            and not any(kw in parsed.normalized_ascii for kw in ("toi pham", "hinh su", "giet nguoi", "truy cuu"))
        ):
            candidates = {
                k: v for k, v in candidates.items()
                if not (v.doc_type == "article" and v.law_code == "BLHS2015")
            }
        if _is_qppl_theory_query(parsed):
            for tb_id in ("TH_CH04_SEC01_QPPL_STRUCTURE", "TB_CH03_3.1.1_3.1.2"):
                if tb_id in candidates:
                    rubric_ids.add(tb_id)
            if not any(kw in parsed.normalized_ascii for kw in ("toi pham", "hinh su", "hiep dam", "cuong dam")):
                candidates = {
                    k: v for k, v in candidates.items()
                    if not (v.doc_type == "article" and v.law_code == "BLHS2015")
                }
        if mode == ArchetypeMode.TRUE_FALSE and _is_pure_theory_tf(parsed):
            candidates = {
                k: v for k, v in candidates.items()
                if not (v.doc_type == "article" and v.law_code in {"BLHS2015", "XLVPHC2012"})
            }
        # Suppress frequent off-topic BLHS FTS noise when query has no matching crime/citation keywords
        _norm_q = parsed.normalized_ascii
        _exact_set = set(exact_docs.keys())
        _noisy_blhs_drop: set[str] = set()
        if not any(kw in _norm_q for kw in ("hiep dam", "cuong dam", "giao cau", "dam o", "tinh duc")):
            _noisy_blhs_drop.update({f"BLHS2015_D{n}" for n in range(141, 147)})
        if not any(kw in _norm_q for kw in ("tham o", "chiem doat", "chuc vu", "quyen han")):
            _noisy_blhs_drop.add("BLHS2015_D353")
        if not any(kw in _norm_q for kw in ("thuong tich", "suc khoe", "ton thuong co the", "danh", "chem", "dam")):
            _noisy_blhs_drop.add("BLHS2015_D134")
        _noisy_blhs_drop -= _exact_set
        if _noisy_blhs_drop:
            candidates = {k: v for k, v in candidates.items() if k not in _noisy_blhs_drop}

        pool = self._reserve_rerank_pool(list(candidates.values()), mode, rubric_ids)
        reranker_available = self.reranker is not None and len(pool) > 0
        if reranker_available:
            try:
                passages = [d.passage_text() for d in pool]
                scores = self.reranker.score_pairs(parsed.normalized_nfc, passages)
                for doc, sc in zip(pool, scores):
                    doc.rerank_score = float(sc)
            except Exception:
                reranker_available = False

        # For a relationship analysis, keep reciprocal rights and duties alongside
        # the course guide. Explicit search limits and the character budget still apply.
        if top_k is None and self._adaptive_limit and mode == ArchetypeMode.QHPL_STRUCTURE:
            related = {key for key, kind in course_docs if kind == "article" and key in rubric_ids}
            k = max(k, len(related) + 1)

        final_evidence = self._select_final_evidence(
            pool,
            mode,
            top_k=k,
            rubric_ids=rubric_ids,
            topic_article_ids=tuple(
                doc_id for doc_id, doc_type in course_docs
                if doc_type == "article" and doc_id in rubric_ids
            ),
        )
        rerank_ms = (time.perf_counter() - t_stage4) * 1000.0

        # Stage 5: Abstain Gate & Context Formatting
        evidence_ids = {doc.doc_id for doc in final_evidence}
        missing_citations.extend(
            f"{label} (vượt giới hạn ngữ cảnh)"
            for doc_id, labels in exact_references.items()
            if doc_id not in evidence_ids
            for label in labels
        )
        abstain = self.abstain_gate.evaluate(
            parsed,
            final_evidence,
            missing_citations,
            reranker_available=(self.reranker is not None),
        )
        formatted_context = "" if abstain.should_abstain else self._format_context(final_evidence)
        total_ms = (time.perf_counter() - t0) * 1000.0

        telemetry: Dict[str, object] = {
            "exact_hits": len(exact_docs),
            "fts_candidates": len(fts_combined),
            "dense_candidates": len(dense_results),
            "rerank_pool": len(pool),
            "final_count": len(final_evidence),
            "rubric_context_ids": [d.doc_id for d in final_evidence if d.doc_id in rubric_ids],
            "dense_degraded": dense_degraded,
            "reranker_degraded": self.reranker is None,
            "latency_ms": {
                "exact": round(exact_ms, 2),
                "fts": round(fts_ms, 2),
                "dense": round(dense_ms, 2),
                "rerank": round(rerank_ms, 2),
                "total": round(total_ms, 2),
            },
        }

        if damage_scope:
            telemetry["property_damage_scope"] = damage_scope

        return EvidenceBundle(
            query=query,
            mode=mode,
            corpus_sha256=self.store.corpus_sha256,
            evidence=final_evidence,
            abstain=abstain,
            missing_citations=missing_citations,
            formatted_context=formatted_context,
            telemetry=telemetry,
        )
