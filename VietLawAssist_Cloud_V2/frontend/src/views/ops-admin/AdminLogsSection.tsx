import type { AdminDashboardData } from "@/api/ops";
import { DailyBarChart } from "./AdminHelpers";
import {
  errorStatusMeta,
  formatLogTimestamp,
  formatVietnameseErrorDetail,
} from "./admin-log-format";

interface AdminLogsSectionProps {
  data: AdminDashboardData;
  logTab: "errors" | "txns";
  onLogTabChange: (tab: "errors" | "txns") => void;
}

export function AdminLogsSection({ data, logTab, onLogTabChange }: AdminLogsSectionProps) {
  return (
    <section className="grid gap-4 md:grid-cols-2">
      <div className="admin-surface p-4">
        <h2 className="font-semibold">Lượt hỏi 14 ngày gần nhất</h2>
        <DailyBarChart series={data.daily_series} />
      </div>
      <div className="admin-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">Nhật ký hệ thống & Giao dịch</h2>
          <div className="flex gap-1.5 text-xs">
            <button
              type="button"
              className={logTab === "errors" ? "primary small" : "soft small"}
              onClick={() => onLogTabChange("errors")}
            >
              Sự cố &amp; Giới hạn tốc độ ({data.recent_errors.length})
            </button>
            <button
              type="button"
              className={logTab === "txns" ? "primary small" : "soft small"}
              onClick={() => onLogTabChange("txns")}
            >
              Lịch sử nạp / trừ lượt ({data.recent_txns.length})
            </button>
          </div>
        </div>
        <div className="mt-2 max-h-48 space-y-1.5 overflow-y-auto text-xs">
          {logTab === "errors" ? (
            <>
              {data.recent_errors.slice(0, 15).map((e, idx) => {
                const meta = errorStatusMeta(e.status);
                return (
                  <div key={idx} className="border-b border-[var(--line)] py-1.5 space-y-0.5 last:border-b-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={`inline-flex items-center gap-1.5 text-[11px] ${meta.toneClass}`}>
                        <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
                        {meta.label}
                      </span>
                      <span className="sub">· {formatLogTimestamp(e.ts)}</span>
                      <span className="font-medium">· {e.username}</span>
                    </div>
                    <div className="text-[var(--ink)]">{formatVietnameseErrorDetail(e.status, e.detail)}</div>
                  </div>
                );
              })}
              {data.recent_errors.length === 0 && <p className="sub">Chưa ghi nhận sự cố nào.</p>}
            </>
          ) : (
            <>
              {data.recent_txns.slice(0, 20).map((t, idx) => (
                <div key={idx} className="border-b border-[var(--line)] py-1.5 last:border-b-0">
                  <span className={`font-mono font-semibold ${t.delta >= 0 ? "tone-emerald" : "tone-bronze"}`}>
                    {t.delta >= 0 ? `+${t.delta}` : t.delta}
                  </span>{" "}
                  · <strong>{t.username ?? "—"}</strong> (còn {t.balance_after} lượt) · {formatLogTimestamp(t.ts)} — {t.note}
                </div>
              ))}
              {data.recent_txns.length === 0 && <p className="sub">Chưa có giao dịch nạp/trừ lượt nào.</p>}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
