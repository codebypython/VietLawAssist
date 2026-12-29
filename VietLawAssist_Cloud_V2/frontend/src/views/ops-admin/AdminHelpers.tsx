import type { AdminDashboardData } from "@/api/ops";

export function formatVnd(amount: number): string {
  return `${Math.round(amount).toLocaleString("vi-VN")}đ`;
}

export function workerStateLabel(state?: "sleeping" | "warming" | "ready", sec = 0): string {
  if (state === "ready") return "Sẵn sàng";
  if (state === "warming") return sec > 0 ? `Đang khởi động (${sec}s)` : "Đang khởi động…";
  return "Đang nghỉ (0đ)";
}

export function formatCountdown(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}p ${String(s).padStart(2, "0")}s`;
}

export function DailyBarChart({ series }: { series: AdminDashboardData["daily_series"] }) {
  const maxQ = Math.max(10, ...series.map((d) => d.queries));
  return (
    <div className="mt-3 overflow-x-auto">
      <svg viewBox="0 0 560 150" className="w-full max-w-2xl" role="img" aria-label="Biểu đồ lượt hỏi 14 ngày">
        {series.map((d, i) => {
          const barH = Math.max(2, Math.round((d.queries / maxQ) * 105));
          const x = 12 + i * 39;
          const y = 120 - barH;
          return (
            <g key={d.date}>
              <rect
                x={x}
                y={y}
                width={26}
                height={barH}
                rx={4}
                fill={d.queries > 0 ? "var(--blue)" : "rgb(var(--color-frost-muted) / 0.25)"}
              />
              <text x={x + 13} y={y - 4} textAnchor="middle" fontSize="9" fill="currentColor">
                {d.queries || ""}
              </text>
              <text x={x + 13} y={138} textAnchor="middle" fontSize="8.5" fill="currentColor" opacity={0.7}>
                {d.date.slice(5)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
