import { TrendingUp } from "lucide-react";
import type { AdminDashboardData } from "@/api/ops";
import { formatVnd } from "./AdminHelpers";

interface AdminAnalyticsSectionProps {
  data: AdminDashboardData;
  usdRate: number;
}

export function AdminAnalyticsSection({ data, usdRate }: AdminAnalyticsSectionProps) {
  return (
    <>
      <section className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="admin-surface p-3">
          <div className="sub text-xs">Lượt hỏi hôm nay / Trần</div>
          <div className="mt-1 text-xl font-semibold">
            {data.today.queries} / {data.config.global_day_limit}
          </div>
        </div>
        <div className="admin-surface p-3">
          <div className="sub text-xs">Ước tính GPU hôm nay</div>
          <div className="mt-1 text-xl font-semibold">${data.today.estimated_gpu_usd.toFixed(3)}</div>
        </div>
        <div className="admin-surface p-3">
          <div className="sub text-xs">Tài khoản / Tổng số dư ví</div>
          <div className="mt-1 text-xl font-semibold">
            {data.user_summary.total_users} TK · {data.user_summary.total_credits_remaining} lượt
          </div>
        </div>
        <div className="admin-surface p-3">
          <div className="sub text-xs">Lượt bị giới hạn / Lỗi hệ thống hôm nay</div>
          <div className="mt-1 text-xl font-semibold">
            {data.today.errors_429} / {data.today.errors_500}
          </div>
        </div>
      </section>

      {data.business_analytics && (
        <section className="admin-surface space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 font-semibold">
              <TrendingUp size={16} /> Thống kê Doanh thu &amp; Chi phí vận hành
            </h2>
            <span className="sub text-xs">
              Tỷ giá quy đổi: {formatVnd(usdRate)}/USD · Đơn chờ duyệt:{" "}
              <strong>{data.business_analytics.orders_summary.pending}</strong>
            </span>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="admin-inset border-0 p-3">
              <div className="sub text-xs">Doanh thu định kỳ tháng / Tổng thu</div>
              <div className="mt-1 text-lg font-semibold tone-emerald">
                {formatVnd(data.business_analytics.mrr_vnd)}
              </div>
              <div className="sub text-xs">
                Tổng thu: {formatVnd(data.business_analytics.total_revenue_vnd)} · TB mỗi người dùng: {formatVnd(data.business_analytics.arpu_vnd)}
              </div>
            </div>
            <div className="admin-inset border-0 p-3">
              <div className="sub text-xs">Chi phí GPU vs Lợi nhuận gộp</div>
              <div className="mt-1 text-lg font-semibold">
                {formatVnd(data.business_analytics.gross_profit_vnd)} ({data.business_analytics.gross_margin_pct.toFixed(1)}%)
              </div>
              <div className="sub text-xs">
                GPU L4: ${data.business_analytics.estimated_gpu_usd.toFixed(3)} (~{formatVnd(data.business_analytics.estimated_gpu_vnd)})
              </div>
            </div>
            <div className="admin-inset border-0 p-3">
              <div className="sub text-xs">Phân bổ người dùng ({data.business_analytics.paying_users} trả phí)</div>
              <div className="mt-1 text-sm font-semibold">
                FREE: {data.business_analytics.plan_distribution.FREE} · PLUS: {data.business_analytics.plan_distribution.PLUS} · PRO:{" "}
                {data.business_analytics.plan_distribution.PRO}
              </div>
              <div className="sub text-xs">
                Đơn: {data.business_analytics.orders_summary.approved} duyệt · {data.business_analytics.orders_summary.rejected} từ chối
              </div>
            </div>
            <div className="admin-inset border-0 p-3">
              <div className="sub text-xs">Tỷ lệ sử dụng mô hình ({data.business_analytics.model_usage.total} lượt)</div>
              <div className="mt-1 text-sm font-semibold">
                7B: {data.business_analytics.model_usage.pct_7b}% · 14B: {data.business_analytics.model_usage.pct_14b}% · So sánh:{" "}
                {data.business_analytics.model_usage.pct_compare}%
              </div>
              <div className="sub text-xs">
                ({data.business_analytics.model_usage["7b"]} / {data.business_analytics.model_usage["14b"]} /{" "}
                {data.business_analytics.model_usage.compare} lượt)
              </div>
            </div>
          </div>
        </section>
      )}
    </>
  );
}
