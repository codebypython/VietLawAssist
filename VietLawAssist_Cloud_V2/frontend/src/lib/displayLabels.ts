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
};

export function orderStatusLabel(status?: string | null): string {
  if (!status) return "Đang xử lý";
  return Object.prototype.hasOwnProperty.call(ORDER_STATUS_LABELS, status)
    ? ORDER_STATUS_LABELS[status]
    : "Đang xử lý";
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

export function sanitizeDisplayText(
  value?: string | null,
  fallback = "Chưa có thông tin",
): string {
  const raw = (value ?? "").trim();
  if (!raw) return fallback;
  if (/^[a-z0-9]+(_[a-z0-9]+)+$/i.test(raw)) return fallback;
  return raw;
}
