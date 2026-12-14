"""Build the isolated campus writer input and record how the final answer was obtained."""

from VietLawAssist_Cloud_V2.backend.inheritance_assumptions import verified_assumptions
from VietLawAssist_Cloud_V2.backend.source_provenance import applicability
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


def reference_bundle(bundle, evidence, required_ids, budget=6500):
    """Prefer the checked sources over unrelated FTS hits. Never send chat or account state."""
    selected = [d for d in evidence if d.doc_id in required_ids]
    if not selected:
        return bundle
    # Retain every header and a fair share of each provision when texts are long.
    context = RAGPipelineV2._format_context(selected)
    if len(context) > budget:
        blocks = [RAGPipelineV2._format_context([d]).split("] ", 1)[-1] for d in selected]
        room = budget - 16 * len(blocks)
        bounded = {}
        for i in sorted(range(len(blocks)), key=lambda i: len(blocks[i])):
            width = max(0, room // (len(blocks) - len(bounded)))
            block = blocks[i]
            bounded[i] = block if len(block) <= width else block[:max(0, width - 2)] + " …"
            room -= len(bounded[i])
        context = "\n\n---\n\n".join(f"[{i+1}] {bounded[i]}" for i in range(len(blocks)))
    return bundle.model_copy(update={
        "formatted_context": context,
        "evidence": selected,
    })


def writer_anchor(anchor):
    if not anchor:
        return None
    # All student-supplied names remain in the delimited, untrusted data block.
    keys = ("mode", "status", "verdict", "citations", "state_escheat_622_vnd",
            "age_requirement_met", "criminal_liability_determined", "assessment_scope", "severity_resolved",
            "estate_settlement", "exact_net_estate_vnd", "penalty_classification", "representation_steps")
    output = {k: anchor[k] for k in keys if k in anchor}
    if anchor.get("mode") == "CIVIL_INHERIT" and (terms := verified_assumptions(anchor)):
        output["assumptions"] = list(terms)
    if anchor.get("structured_table") and anchor.get("mode") == "CIVIL_INHERIT":
        output["structured_table"] = [
            {k: row[k] for k in ("heir_name", "amount_vnd", "exact_fraction", "forced_heir_644_topup_vnd") if k in row}
            for row in anchor["structured_table"]
        ]
    return output


WRITER_GUIDANCE = (
    "\nSoạn lời giải hoàn chỉnh, ngắn gọn bằng tiếng Việt. Dữ kiện đối chiếu là kết quả kiểm tra "
    "từ bộ giải. Giữ nguyên kết luận, căn cứ, số tiền. Nêu đủ giả định trước Bước 1. "
    "Chỉ dùng căn cứ đã cung cấp. Không đổi chủ thể hoặc đảo phủ định trong câu kết. "
    "Không nhắc đến quy trình nội bộ. Trình bày đủ các phần theo dạng bài, không lặp đoạn. "
    "Với thừa kế, ghi đủ Bước 1 đến Bước 5, bảng cuối ghi nguyên tên từng người và số tiền đầy đủ "
    "bằng đồng, không rút gọn. Bảng Markdown gồm Người hưởng | Tỷ lệ di sản | Số tiền (đồng). "
    "Nếu có làm tròn, chép cả cột Số tiền chính xác (đồng) và Phân bổ làm tròn (đồng) "
    "từ lời giải bộ giải. Nếu có mục estate_settlement, giữ nguyên đoạn này trong Bước 1. "
    "Nếu có representation_steps, ghi nguyên các câu này trong Bước 4. "
    "Không tự suy ra quan hệ cha mẹ, tình trạng sống hoặc người hưởng thế vị. "

    "Với tuổi chịu TNHS nêu chính xác tuổi và tháng đã tính, loại tội, kết luận rõ đáp ứng hoặc "
    "không đáp ứng điều kiện tuổi. Không kết luận có tội. Khi dữ kiện có phần đối chiếu hình phạt bổ sung, "
    "nêu khoản và điều đã kiểm chứng, phân biệt với mức cao nhất của khung hình phạt chính. "
    "Với Đúng/Sai, kết luận ở dòng đầu, "
    "tiếp đến căn cứ, lý giải và một ví dụ hoặc phản ví dụ. Dẫn đủ từng điều đã đối chiếu, "
    "nhắc lại từ Điều trước mỗi số, ghi rõ tên luật và năm. Khi hỏi tiếp, giải thích trực tiếp "
    "điều người học thắc mắc dựa trên dữ kiện đã xác minh, giữ cấu trúc của bài đã tính."
)


def source_review(audit, evidence, date, *, required_ids):
    cited = {c["article_id"] for c in audit["citations"] if c.get("verified") and c.get("article_id")}
    supplied = {d.doc_id: d for d in evidence if d.doc_type == "article"}
    missing = required_ids - cited
    if missing:
        titles = [f"Điều {d.article_number} {d.law_code}" for d in evidence if d.doc_id in missing]
        return "Bổ sung đúng căn cứ còn thiếu " + ", ".join(titles)
    if cited - supplied.keys():
        return "Chỉ được viện dẫn các điều đã cấp trong ngữ cảnh."
    if date and any(applicability(supplied[k], date) != "active_in_snapshot" for k in cited):
        return "Cần nguồn đã kiểm chứng, còn hiệu lực ở thời điểm áp dụng."
    return None


def failure_reason(error, status):
    code = (error or {}).get("code", "")
    if "TIMEOUT" in code or "DEADLINE" in code:
        return "timeout"
    if "INCOMPLETE" in code or status == "truncated":
        return "incomplete"
    if error:
        return "unavailable"
    if status == "empty":
        return "empty"
    return "rejected"
