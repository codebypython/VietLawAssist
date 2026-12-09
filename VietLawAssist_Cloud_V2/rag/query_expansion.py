"""Domain-general legal concept expansion for narrative Vietnamese queries."""

from __future__ import annotations

import re
from typing import List

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery

_CONCEPT_RULES: tuple[tuple[str, str], ...] = (
    # Civil capacity & legal personality
    (r"\b(?:du nang luc hanh vi|nhan thuc binh thuong|thanh nien|nlhvds)\b", "năng lực pháp luật dân sự năng lực hành vi dân sự Điều 16 Điều 20"),
    (r"\b(?:duoi 15|tu du 6|chua thanh nien)\b.*\b(?:mua|ban|giao dich|tien)\b", "người chưa thành niên giao dịch dân sự Điều 21 Điều 125"),
    (r"\b(?:mat nang luc hanh vi|giam ho)\b", "mất năng lực hành vi dân sự Điều 22"),
    (r"\b(?:cong ty|doanh nghiep|phap nhan)\b", "pháp nhân Điều 74"),
    # Civil contracts, torts & personality rights
    (r"\b(?:hop dong|mua ban|giao dich)\b", "hợp đồng dân sự Điều 385"),
    (r"\b(?:cho .* vay|vay tien|vay tai san|lai suat)\b", "hợp đồng vay tài sản lãi suất Điều 463 Điều 468"),
    (r"\b(?:tang cho|quyen so huu)\b", "quyền sở hữu tặng cho tài sản Điều 192"),
    (r"\b(?:boi thuong thiet hai|ngoai hop dong|gay thiet hai)\b", "bồi thường thiệt hại ngoài hợp đồng Điều 584 Điều 586 Điều 589"),
    (r"\b(?:danh du|nhan pham|uy tin|vu khong|xuc pham)\b", "bảo vệ danh dự nhân phẩm uy tín bồi thường Điều 34 Điều 592"),
    # Labor & Marriage
    (r"\b(?:hop dong lao dong|nghi viec|sa thai|ky luat lao dong|nhan vien)\b", "hợp đồng lao động kỷ luật lao động sa thải Điều 13 Điều 20 Điều 122 Điều 125"),
    (r"\b(?:ket hon|hon nhan|vo chong)\b", "điều kiện kết hôn đăng ký kết hôn quyền nghĩa vụ vợ chồng Điều 8 Điều 9 Điều 17"),
    # Administrative & Constitutional
    (r"\b(?:csgt|xu phat|vi pham hanh chinh|bien ban|on ao|karaoke|bao luc gia dinh|ubnd)\b", "xử phạt vi phạm hành chính nguyên tắc đối tượng Điều 2 Điều 3 Điều 5 Nghị định 282"),
    (r"\b(?:toa an|xet xu|chinh quyen dia phuong|ubnd)\b", "Hiến pháp Tòa án nhân dân chính quyền địa phương Điều 102 Điều 114"),
    # Criminal fault, exclusions & offenses
    (r"\b(?:co y|chu dong|biet .* co the|mong muon|de mac)\b", "cố ý phạm tội Điều 10"),
    (r"\b(?:vo y|chu quan|khong kiem tra|thay truoc .* nhung tin)\b", "vô ý phạm tội Điều 11"),
    (r"\b(?:tam than|mat kha nang nhan thuc|giam dinh phap y)\b", "tình trạng không có năng lực trách nhiệm hình sự Điều 21"),
    (r"\b(?:phong ve|chong tra|bao ve tinh mang|cuop)\b", "phòng vệ chính đáng Điều 22"),
    (r"\b(?:gay thuong tich|danh .* gay|ton thuong)\b", "cố ý gây thương tích Điều 134"),
    (r"\b(?:chet nguoi|tu vong|thiet mang|qua doi|tiem|y te)\b", "giết người vô ý làm chết người vi phạm quy định khám bệnh Điều 123 Điều 129"),
    (r"\b(?:trom cap|len lut lay|lay trom)\b", "trộm cắp tài sản Điều 173"),
    (r"\b(?:cuop giat)\b", "cướp giật tài sản Điều 171"),
    (r"\b(?:muon .* chiem doat|lam dung tin nhiem|mang di ban)\b", "lạm dụng tín nhiệm chiếm đoạt tài sản Điều 175"),
    (r"\b(?:khong cuu giup|tai nan .* bo di|nguy hiem den tinh mang)\b", "không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng Điều 132"),
    (r"\b(?:tham o|chung tu khong|loi dung chuc vu|ke toan)\b", "tham ô tài sản Điều 353 phòng chống tham nhũng"),
    (r"\b(?:vu khong|bia dat|mang xa hoi)\b", "tội vu khống Điều 156"),
    (r"\b(?:dot|chay|huy hoai|hu hong tai san)\b", "hủy hoại hoặc cố ý làm hư hỏng tài sản Điều 178"),
)


def expand_legal_concepts(parsed: ParsedQuery) -> str:
    """Extract concise legal terminology for narrative queries without overriding explicit citations."""
    if parsed.out_of_corpus_law_mentioned or parsed.historical_laws:
        return ""
    if parsed.mode not in {
        ArchetypeMode.QHPL_STRUCTURE,
        ArchetypeMode.VPPL_ELEMENTS,
        ArchetypeMode.TRUE_FALSE,
        ArchetypeMode.GENERAL_THEORY,
    }:
        return ""

    text = parsed.normalized_ascii
    terms: List[str] = []
    for pattern, expansion in _CONCEPT_RULES:
        if re.search(pattern, text):
            terms.append(expansion)
    return " ".join(terms).strip()
