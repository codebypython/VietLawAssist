export function formatLogTimestamp(iso?: string | null): string {
  const raw = (iso ?? "").trim();
  if (!raw) return "—";
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(raw);
  if (m) {
    return `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}`;
  }
  return raw;
}

export function formatVietnameseErrorDetail(status: number, detail?: string | null): string {
  const raw = (detail ?? "").trim();
  const low = raw.toLowerCase();
  if (!raw) {
    if (status === 429) return "Vượt giới hạn tốc độ truy cập";
    if (status === 401 || status === 403) return "Không có quyền truy cập hoặc chưa đăng nhập";
    return "Lỗi xử lý yêu cầu";
  }
  if (low.includes("unhandled errors in a taskgroup") || low.includes("taskgroup")) {
    return "Lỗi xử lý đồng thời trên máy chủ";
  }
  if (low.includes("readtimeout") || low.includes("connecttimeout") || low.includes("timed out")) {
    return "Hết thời gian phản hồi từ máy chủ AI";
  }
  if (low.includes("connection refused") || low.includes("connecterror") || low.includes("failed to establish")) {
    return "Không kết nối được tới máy chủ mô hình";
  }
  if (low.includes("rate limit") || low.includes("too many requests")) {
    return "Vượt giới hạn tốc độ truy cập";
  }
  if (low.includes("unauthorized")) {
    return "Chưa đăng nhập hoặc phiên hết hạn";
  }
  if (low.includes("forbidden")) {
    return "Không đủ quyền thực hiện thao tác";
  }
  if (low.includes("bad gateway")) {
    return "Cổng kết nối máy chủ AI gặp sự cố";
  }
  if (low.includes("service unavailable")) {
    return "Máy chủ AI tạm thời quá tải hoặc đang khởi động";
  }
  return raw.length > 140 ? `${raw.slice(0, 137)}…` : raw;
}

export function errorStatusMeta(status: number): { label: string; toneClass: string } {
  if (status >= 500) {
    return {
      label: `${status} · Lỗi hệ thống`,
      toneClass: "bg-rose-100 text-rose-800 border border-rose-300",
    };
  }
  if (status === 429) {
    return {
      label: "429 · Giới hạn tốc độ",
      toneClass: "bg-amber-100 text-amber-900 border border-amber-300",
    };
  }
  if (status === 401 || status === 403) {
    return {
      label: `${status} · Từ chối quyền`,
      toneClass: "bg-slate-200 text-slate-800 border border-slate-300",
    };
  }
  return {
    label: `${status} · Cảnh báo`,
    toneClass: "bg-slate-100 text-slate-800 border border-slate-300",
  };
}
