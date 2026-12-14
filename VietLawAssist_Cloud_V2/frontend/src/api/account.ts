import { checkCitations, type Catalog, type BookTrace } from "../context/textbook";
import { requestJson } from "./client";
import type { SymbolicAnchor, Telemetry, Provenance } from "./types";

export interface Profile {
  username: string;
  role: "admin" | "student";
  retention_days: number;
  idle_expiry_days?: number | null;
  storage_backend?: string;
}
export interface Recent {
  id: number;
  session_id: string;
  title: string;
  updated_at: string;
  expires_at: string;
  last_turn_id?: number;
}
interface StoredTurn {
  query: string;
  request_id?: string;
  answer?: string;
  mode?: string;
  telemetry?: Telemetry;
  provenance?: Provenance;
  symbolic_proof?: SymbolicAnchor;
  warnings?: string[];
  as_of?: string;
}
export interface Detail extends Recent {
  turns: StoredTurn[];
}
type Observation = { title: string; status: string; description: string };
interface AdminData {
  textbook298?: Catalog;
  accounts: { id: string; username: string; locked: boolean }[];
  stats: {
    requests: number;
    evidence_only?: number;
    errors: number;
    warnings: number;
    p95_ms: number | null;
    scope?: string;
    articles: number;
    textbooks: number;
  };
  research: Observation[];
  experiments: Observation[];
  reports: {
    id: number;
    created_at: string;
    message: string;
    query?: string;
    answer?: string;
    textbook298?: BookTrace;
  }[];
}
export type Operation = "lock" | "unlock" | "revoke";
const get = <T>(route: string, opts: RequestInit = {}) =>
  requestJson<T>("/api/v1/" + route, {
    mode: "same-origin",
    credentials: "same-origin",
    redirect: "error",
    cache: "no-store",
    ...opts,
  });
async function write(route: string, body?: object) {
  const result = await get<{ ok: boolean }>(
    route,
    body ? { method: "POST", body: JSON.stringify(body) } : { method: "DELETE" },
  );
  if (result.ok !== true) throw Error("Máy chủ chưa xác nhận thay đổi.");
}
const invalid = () => Error("Thông tin tài khoản trả về chưa đầy đủ. Hãy tải lại.");
function conversationPath(id: number) {
  if (!Number.isSafeInteger(id) || id <= 0) throw invalid();
  return "conversations/" + id;
}
export const accounts = {
  async profile() {
    const user = await get<Profile>("me");
    if (!user.username || !["admin", "student"].includes(user.role)) throw invalid();
    return user;
  },
  async recent(signal?: AbortSignal) {
    const data = await get<{ items: Recent[] }>("conversations", { signal });
    if (!Array.isArray(data.items)) throw invalid();
    return data.items;
  },
  async detail(id: number, signal?: AbortSignal) {
    const data = await get<Detail>(conversationPath(id), { signal });
    if (data.id !== id || !data.session_id || !Array.isArray(data.turns) || !data.turns.length)
      throw invalid();
    await Promise.all(
      data.turns.map((t) =>
        checkCitations(t.telemetry?.final_provenance ?? t.provenance, t.answer),
      ),
    );
    return data;
  },
  remove: (id: number) => write(conversationPath(id)),
  async admin() {
    const data = await get<AdminData>("admin/overview");
    await Promise.all((data.reports ?? []).map((r) => checkCitations(r, r.answer)));
    return data;
  },
  operate: (id: string, action: Operation) =>
    write("admin/accounts/" + encodeURIComponent(id) + "/" + action, {}),
  async report(
    sid: string,
    turnId: number,
    query: string,
    answer: string,
    message: string,
    share: boolean,
  ) {
    const existing = (await accounts.recent()).find((item) => item.session_id === sid);
    if (!existing) throw Error("Chưa tìm thấy bài đã lưu. Hãy mở lại từ Tổng quan.");
    const record = await accounts.detail(existing.id);
    const index = record.turns.findIndex(
      (t) => t.telemetry?.turn_id === turnId && t.query === query && t.answer === answer,
    );
    if (index < 0 || sid !== record.session_id || !record.last_turn_id || !turnId)
      throw Error("Nội dung lượt đã thay đổi. Hãy mở lại bài trước khi báo lỗi.");
    await write("feedback", {
      conversation_id: record.id,
      turn_index: index,
      turn_id: turnId,
      last_turn_id: record.last_turn_id,
      message: message.trim().slice(0, 1500),
      share_content: share,
    });
  },
};
export function localDate(value?: string) {
  if (!value || !Number.isFinite(Date.parse(value))) return "Chưa có thời hạn";
  return new Date(value).toLocaleDateString("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}
