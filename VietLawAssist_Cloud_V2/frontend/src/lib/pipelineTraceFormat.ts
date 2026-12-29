import type { PipelineTraceIssue, PipelineTraceRepairAction } from "@/api/ops";

export interface RichRoyalBadgeMeta {
  label: string;
  badgeClass: string;
}

export function issueSeverityMeta(severity: PipelineTraceIssue["severity"] | string): RichRoyalBadgeMeta {
  if (severity === "error") {
    return {
      label: "Lỗi nghiêm trọng",
      badgeClass: "bg-[#7F1D1D] text-white border-0",
    };
  }
  return {
    label: "Cảnh báo",
    badgeClass: "bg-[#92400E] text-white border-0",
  };
}

export function issueCategoryLabel(category: string): string {
  switch (category) {
    case "unverified_citation":
      return "Trích dẫn chưa xác minh";
    case "cjk_leak":
      return "Lẫn ký tự CJK";
    case "repetition_loop":
      return "Lặp cụm từ";
    case "too_short":
      return "Quá ngắn";
    case "missing_barem":
      return "Thiếu mục barem";
    case "missing_citation":
      return "Thiếu trích dẫn";
    case "symbolic_mismatch":
      return "Sai lệch bộ giải";
    case "abstain_gate":
      return "Cổng phạm vi";
    case "missing_corpus_citations":
      return "Thiếu điều luật trong kho";
    case "symbolic_conditional":
      return "Bộ giải có điều kiện";
    default:
      return "Lưu ý kiểm tra";
  }
}

export function repairStageMeta(stage: PipelineTraceRepairAction["stage"] | string): RichRoyalBadgeMeta {
  if (stage === "llm_self_repair") {
    return {
      label: "LLM tự sửa",
      badgeClass: "bg-[#3B0764] text-white border-0",
    };
  }
  if (stage === "deterministic_sanitize") {
    return {
      label: "Bộ lọc tất định",
      badgeClass: "bg-[#1B2A4A] text-white border-0",
    };
  }
  return {
    label: stage || "Xử lý",
    badgeClass: "bg-[#1F2937] text-white border-0",
  };
}

export function repairStatusMeta(status: PipelineTraceRepairAction["status"] | string): RichRoyalBadgeMeta {
  switch (status) {
    case "applied":
      return {
        label: "Đã áp dụng",
        badgeClass: "bg-[#14532D] text-white border-0",
      };
    case "rejected":
      return {
        label: "Bị từ chối",
        badgeClass: "bg-[#92400E] text-white border-0",
      };
    case "error":
      return {
        label: "Lỗi",
        badgeClass: "bg-[#7F1D1D] text-white border-0",
      };
    case "noop":
    default:
      return {
        label: "Không đổi",
        badgeClass: "bg-[#1F2937] text-white border-0",
      };
  }
}
