"""Domain-general legal concept expansion for narrative Vietnamese queries."""

from __future__ import annotations

import re
from typing import List

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery

_CONCEPT_RULES: tuple[tuple[str, str], ...] = (
    # Civil capacity & legal personality
    (r"\b(?:nang luc phap luat dan su|du nang luc hanh vi|nhan thuc binh thuong|thanh nien|nlhvds|18 tuoi|20 tuoi|nguoi thanh nien)\b", "năng lực pháp luật dân sự năng lực hành vi dân sự của cá nhân Điều 16 Điều 20 Điều 385"),
    (r"\b(?:duoi 15|tu du 6|chua thanh nien|chua du 18|hoc sinh|14 tuoi|15 tuoi)\b.*\b(?:mua|ban|giao dich|tien|xe|dien thoai|hop dong)\b", "người chưa thành niên giao dịch dân sự do người chưa thành niên xác lập Điều 21 Điều 125"),
    (r"\b(?:mat nang luc hanh vi|giam ho)\b", "mất năng lực hành vi dân sự Điều 22"),
    (r"\b(?:cong ty|doanh nghiep|phap nhan)\b", "pháp nhân Điều 74"),
    # Civil contracts, torts & personality rights
    (r"\b(?:hop dong|mua ban|giao dich)\b", "hợp đồng dân sự Điều 385 quyền sở hữu Điều 192"),
    (r"\b(?:cho .* vay|vay tien|vay tai san|lai suat)\b", "hợp đồng vay tài sản lãi suất Điều 463 Điều 468"),
    (r"\b(?:tang cho|quyen so huu)\b", "quyền sở hữu tặng cho tài sản Điều 192"),
    (r"\b(?:boi thuong thiet hai|ngoai hop dong|gay thiet hai|lam vo|lam hong|vo kinh|lam hong tai san)\b", "căn cứ phát sinh trách nhiệm bồi thường thiệt hại ngoài hợp đồng Điều 584 Điều 589"),
    (r"\b(?:danh du|nhan pham|uy tin|vu khong|xuc pham)\b", "bảo vệ danh dự nhân phẩm uy tín thiệt hại do danh dự nhân phẩm uy tín bị xâm phạm Điều 34 Điều 592"),
    # Labor & Marriage
    (r"\b(?:hop dong lao dong|nghi viec|sa thai|ky luat lao dong|nhan vien)\b", "hợp đồng lao động kỷ luật lao động sa thải Điều 13 Điều 20 Điều 122 Điều 125"),
    (r"\b(?:ket hon|hon nhan)\b", "điều kiện kết hôn đăng ký kết hôn"),
    (r"\b(?:tai san rieng|truoc khi ket hon)\b", "tài sản riêng của vợ chồng Điều 43"),
    # Administrative & Constitutional
    (r"\b(?:csgt|xu phat|vi pham hanh chinh|bien ban|on ao|karaoke|bao luc gia dinh|ubnd|khong phep|treo bang ron|trat tu cong cong|gay roi)\b", "nguyên tắc xử phạt vi phạm hành chính đối tượng bị xử phạt vi phạm hành chính Điều 2 Điều 3 Điều 5"),
    (r"\b(?:toa an|xet xu|chinh quyen dia phuong|ubnd)\b", "Tòa án nhân dân chính quyền địa phương"),
    # Criminal fault, exclusions & offenses
    (r"\b(?:co y|chu dong|biet .* co the|mong muon|de mac)\b", "cố ý phạm tội Điều 10"),
    (r"\b(?:vo y|chu quan|khong kiem tra|thay truoc .* nhung tin)\b", "vô ý phạm tội Điều 11"),
    (r"\b(?:tai nan giao thong|ruou bia|vuot den do|nong do con|lai xe)\b.*\b(?:thuong tat|gay chan|chet|thiet mang|gay tai nan)\b", "vi phạm quy định về tham gia giao thông đường bộ Điều 260"),
    (r"\b(?:tam than|mat kha nang nhan thuc|giam dinh phap y)\b", "tình trạng không có năng lực trách nhiệm hình sự"),
    (r"\b(?:phong ve|chong tra|bao ve tinh mang|cuop|xong vao|tan cong|de doa)\b", "phòng vệ chính đáng tình thế cấp thiết Điều 22"),
    (r"\b(?:gay thuong tich|danh .* gay|ton thuong)\b", "cố ý gây thương tích"),
    (r"\b(?:chet nguoi|tu vong|thiet mang|qua doi|tiem|y te)\b", "tội giết người vô ý làm chết người vi phạm quy định về khám bệnh Điều 123 Điều 129"),
    (r"\b(?:trom cap|len lut lay|lay trom)\b", "trộm cắp tài sản"),
    (r"\b(?:cuop giat)\b", "cướp giật tài sản"),
    (r"\b(?:muon .* chiem doat|lam dung tin nhiem|mang di ban)\b", "lạm dụng tín nhiệm chiếm đoạt tài sản"),
    (r"\b(?:khong cuu giup|tai nan .* bo di|nguy hiem den tinh mang)\b", "không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng"),
    (r"\b(?:tham o|chung tu khong|loi dung chuc vu|ke toan)\b", "tham ô tài sản phòng chống tham nhũng"),
    (r"\b(?:vu khong|bia dat|mang xa hoi)\b", "tội vu khống"),
    (r"\b(?:dot|chay|huy hoai|hu hong tai san)\b", "hủy hoại hoặc cố ý làm hư hỏng tài sản"),
    # General theory, sources of law, legal norms & implementation
    (r"\b(?:ban chat nha nuoc|tinh giai cap|tinh xa hoi)\b", "bản chất nhà nước tính giai cấp tính xã hội"),
    (r"\b(?:hinh thuc nha nuoc|chinh the|cau truc nha nuoc|che do chinh tri)\b", "hình thức nhà nước hình thức chính thể cấu trúc nhà nước"),
    (r"\b(?:thuoc tinh .* phap luat|quy pham pho bien|tinh xac dinh chat che|dam bao thuc hien)\b", "thuộc tính cơ bản của pháp luật tính quy phạm phổ biến"),
    (r"\b(?:nguon phap luat|nguon cua phap luat|tien le phap|an le|tap quan phap)\b", "nguồn pháp luật văn bản quy phạm pháp luật án lệ tập quán pháp"),
    (r"\b(?:thuc hien phap luat|ap dung phap luat|tuan thu phap luat|thi hanh phap luat|su dung phap luat)\b", "thực hiện pháp luật áp dụng pháp luật"),
    (r"\b(?:quy pham phap luat|gia dinh|quy dinh|che tai|co cau)\b", "cơ cấu của quy phạm pháp luật giả định quy định chế tài"),
    (r"\b(?:trach nhiem phap ly|can cu truy cuu|phan loai trach nhiem)\b", "trách nhiệm pháp lý phân loại trách nhiệm pháp lý"),
    (r"\b(?:hieu luc tro ve truoc|hoi to|luat ban hanh van ban quy pham phap luat)\b", "hiệu lực trở về trước của văn bản quy phạm pháp luật Điều 58"),
    (r"\b(?:tham nhung|hanh vi tham nhung|phong chong tham nhung)\b", "các hành vi tham nhũng Luật Phòng chống tham nhũng Điều 2"),
    (r"\b(?:nguoi lap di chuc|khong phu thuoc vao noi dung di chuc|di chuc)\b", "quyền của người lập di chúc người thừa kế không phụ thuộc vào nội dung của di chúc Điều 626 Điều 644"),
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
        ArchetypeMode.FREE_CHAT,
    }:
        return ""

    text = parsed.normalized_ascii
    terms: List[str] = []
    for pattern, expansion in _CONCEPT_RULES:
        if re.search(pattern, text):
            terms.append(expansion)
    return " ".join(terms).strip()
