export const ROLE_LABELS: Record<string, string> = {
  student: "Học viên",
  reviewer: "Giảng viên đánh giá",
  team_member: "Thành viên nhóm",
  super_admin: "Quản trị viên",
};

export function roleLabel(role?: string | null): string {
  if (!role) return "Học viên";
  return Object.prototype.hasOwnProperty.call(ROLE_LABELS, role)
    ? ROLE_LABELS[role]
    : "Học viên";
}

export const ORDER_STATUS_LABELS: Record<string, string> = {
  PENDING: "Đang chờ duyệt",
  APPROVED: "Đã duyệt",
  REJECTED: "Đã từ chối",
  CANCELLED: "Đã hủy",
  EXPIRED: "Đã hết hạn",
};

export function orderStatusLabel(status?: string | null): string {
  if (!status) return "Đang xử lý";
  return Object.prototype.hasOwnProperty.call(ORDER_STATUS_LABELS, status)
    ? ORDER_STATUS_LABELS[status]
    : "Đang xử lý";
}

export const APPROVAL_SOURCE_LABELS: Record<string, string> = {
  sepay_webhook: "Tự động SePay",
  sepay_test_webhook: "Test Webhook SePay",
  admin_manual: "Admin duyệt tay",
};

export function approvalSourceLabel(source?: string | null): string {
  if (!source) return "—";
  return Object.prototype.hasOwnProperty.call(APPROVAL_SOURCE_LABELS, source)
    ? APPROVAL_SOURCE_LABELS[source]
    : source;
}

export const PROMPT_FORMAT_LABELS: Record<string, string> = {
  xml_context_4part: "Chuẩn 4 mục (nhóm PBL6)",
  vietlaw_barem: "Chuẩn barem VietLaw",
  custom_system: "Hướng dẫn tùy chỉnh",
  raw: "Mặc định (không chỉnh sửa)",
};

export function promptFormatLabel(fmt?: string | null): string {
  if (!fmt) return "Chuẩn barem VietLaw";
  return Object.prototype.hasOwnProperty.call(PROMPT_FORMAT_LABELS, fmt)
    ? PROMPT_FORMAT_LABELS[fmt]
    : "Chuẩn barem VietLaw";
}

export const VISIBILITY_LABELS: Record<string, string> = {
  pro_admin: "Gói PRO & Quản trị",
  admin_only: "Chỉ quản trị",
  all: "Tất cả tài khoản",
};

export function visibilityLabel(vis?: string | null): string {
  if (!vis) return "Gói PRO & Quản trị";
  return Object.prototype.hasOwnProperty.call(VISIBILITY_LABELS, vis)
    ? VISIBILITY_LABELS[vis]
    : "Gói PRO & Quản trị";
}

export const SYMBOLIC_STATUS_LABELS: Record<string, string> = {
  VERIFIED: "Đã kiểm chứng số liệu",
  CONDITIONAL: "Kết quả có điều kiện",
  PARTIAL_EXTRACTION: "Xác định một phần",
};

export function symbolicStatusLabel(st?: string | null): string {
  if (!st) return "Đã kiểm tra";
  return Object.prototype.hasOwnProperty.call(SYMBOLIC_STATUS_LABELS, st)
    ? SYMBOLIC_STATUS_LABELS[st]
    : "Đã kiểm tra";
}

export const PLAN_NAME_LABELS: Record<string, string> = {
  FREE: "Miễn phí (FREE)",
  PLUS: "Nâng cao (PLUS)",
  PRO: "Chuyên sâu (PRO)",
};

export function planLabel(plan?: string | null): string {
  if (!plan) return "Miễn phí (FREE)";
  return Object.prototype.hasOwnProperty.call(PLAN_NAME_LABELS, plan)
    ? PLAN_NAME_LABELS[plan]
    : "Miễn phí (FREE)";
}

export const PLAN_SHORT_LABELS: Record<string, string> = {
  FREE: "Miễn phí",
  PLUS: "Nâng cao",
  PRO: "Chuyên sâu",
};

export function planShortLabel(plan?: string | null): string {
  if (!plan) return "Miễn phí";
  return Object.prototype.hasOwnProperty.call(PLAN_SHORT_LABELS, plan)
    ? PLAN_SHORT_LABELS[plan]
    : "Miễn phí";
}

export const MODE_LABELS: Record<string, string> = {
  AUTO: "Tự động nhận diện",
  TRUE_FALSE: "Đúng / Sai",
  GENERAL_THEORY: "Lý thuyết",
  QHPL_STRUCTURE: "Quan hệ pháp luật",
  VPPL_ELEMENTS: "Vi phạm pháp luật",
  QPPL_STRUCTURE: "Quy phạm pháp luật",
  CIVIL_INHERIT: "Chia thừa kế",
  CRIMINAL_AGE: "Tuổi chịu TNHS",
  FREE_CHAT: "Hỏi đáp tự do",
  COMPARE: "So sánh",
  EXPLAIN: "Giải thích",
  STATUTE_LOOKUP: "Tra cứu điều luật",
};

export function modeLabel(mode?: string | null): string {
  if (!mode) return "Pháp luật đại cương";
  return Object.prototype.hasOwnProperty.call(MODE_LABELS, mode)
    ? MODE_LABELS[mode]
    : "Pháp luật đại cương";
}

export function stripInlineMarkdown(text?: string | null): string {
  if (!text) return "";
  return text
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^>\s+/gm, "")
    .replace(/^[-*+]\s+/gm, "")
    .replace(/\*\*(.*?)\*\*/g, "$1")
    .replace(/__(.*?)__/g, "$1")
    .replace(/\*(.*?)\*/g, "$1")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

export function formatChapterSelectLabel(chapterNumber: number, chapterTitle: string): string {
  const cleanTitle = (chapterTitle || "").trim();
  if (/^chương\b/i.test(cleanTitle)) {
    return cleanTitle;
  }
  return `Chương ${chapterNumber} · ${cleanTitle}`;
}

export function formatLawOptionLabel(lawName: string, count: number, maxLen = 64): string {
  const clean = (lawName || "").trim();
  if (clean.length <= maxLen) return `${clean} (${count})`;
  const cut = clean.slice(0, maxLen - 1).replace(/\s+\S*$/, "").trimEnd();
  return `${cut || clean.slice(0, maxLen - 1)}… (${count})`;
}

export const MODEL_DISPLAY_LABELS: Record<string, string> = {
  "team-pbl6e-3b": "VietLaw 3B - beta",
  "team-thanh-7b": "VietLaw 7B - beta",
  "vietlaw-7b": "VietLaw 7B - Tiêu chuẩn",
  "vietlaw-14b": "VietLaw 14B - Chuyên sâu",
};

const LEGACY_MODEL_LABEL_MAP: Record<string, string> = {
  "nhóm 3b (pbl6e)": "VietLaw 3B - beta",
  "nhóm 7b (thanh)": "VietLaw 7B - beta",
  "vietlaw 7b tiêu chuẩn (m4-v2)": "VietLaw 7B - Tiêu chuẩn",
  "vietlaw 7b tiêu chuẩn": "VietLaw 7B - Tiêu chuẩn",
  "vietlaw 14b chuyên sâu (m5)": "VietLaw 14B - Chuyên sâu",
  "vietlaw 14b chuyên sâu": "VietLaw 14B - Chuyên sâu",
};

export function modelDisplayLabel(modelId?: string | null, fallbackLabel?: string | null): string {
  const id = (modelId ?? "").trim().toLowerCase();
  if (id && Object.prototype.hasOwnProperty.call(MODEL_DISPLAY_LABELS, id)) {
    return MODEL_DISPLAY_LABELS[id];
  }
  const fb = (fallbackLabel ?? "").trim();
  if (fb) {
    const norm = fb.toLowerCase();
    if (Object.prototype.hasOwnProperty.call(LEGACY_MODEL_LABEL_MAP, norm)) {
      return LEGACY_MODEL_LABEL_MAP[norm];
    }
    return fb;
  }
  return id || "VietLaw AI";
}

export function sanitizeDisplayText(
  value?: string | null,
  fallback = "Chưa có thông tin",
): string {
  const raw = (value ?? "").trim();
  if (!raw) return fallback;
  if (/^[a-z0-9]+(_[a-z0-9]+)+$/i.test(raw)) return fallback;
  return raw;
}

export type CorpusTier = "core" | "supplement" | "historical";

export interface CorpusLawClassification {
  tier: CorpusTier;
  tierLabel: string;
  countLabel: string;
  isExpired: boolean;
}

const CORE_LAW_CODES = new Set([
  "BLDS2015",
  "BLHS2015",
  "HP2013",
  "BLLD2019",
  "HNGD2014",
  "XLVPHC2012",
]);

export function classifyCorpusLaw(
  lawCode: string,
  lawName: string,
  articleCount: number,
): CorpusLawClassification {
  const codeNorm = (lawCode ?? "").trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
  const nameNorm = (lawName ?? "").toLowerCase();
  if (nameNorm.includes("hết hiệu lực")) {
    return {
      tier: "historical",
      tierLabel: "Văn bản hết hiệu lực (đối chiếu đề cũ)",
      countLabel: `${articleCount} điều · Hết hiệu lực`,
      isExpired: true,
    };
  }
  if (CORE_LAW_CODES.has(codeNorm)) {
    return {
      tier: "core",
      tierLabel: "Văn bản trọng tâm môn PLĐC",
      countLabel: `${articleCount} điều`,
      isExpired: false,
    };
  }
  return {
    tier: "supplement",
    tierLabel: "Điều luật trích dẫn bổ trợ đề thi",
    countLabel: `${articleCount} điều trọng tâm`,
    isExpired: false,
  };
}
