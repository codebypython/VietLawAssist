import { CheckCircle2, Crown, XCircle } from "lucide-react";
import type { UpgradeOrder } from "@/api/ops";
import { formatVnd } from "./AdminHelpers";

interface AdminOrdersSectionProps {
  orders: UpgradeOrder[];
  orderFilter: "ALL" | "PENDING" | "APPROVED" | "REJECTED";
  onOrderFilterChange: (filter: "ALL" | "PENDING" | "APPROVED" | "REJECTED") => void;
  busy: boolean;
  onReviewOrder: (orderId: string, action: "approve" | "reject") => void;
}

export function AdminOrdersSection({
  orders,
  orderFilter,
  onOrderFilterChange,
  busy,
  onReviewOrder,
}: AdminOrdersSectionProps) {
  const filtered = orders.filter((o) => orderFilter === "ALL" || o.status === orderFilter);

  return (
    <section className="admin-surface space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Crown size={16} /> Hàng đợi Duyệt đơn Nâng cấp ({orders.filter((o) => o.status === "PENDING").length} chờ duyệt)
        </h2>
        <div className="flex gap-1.5 text-xs">
          {(["ALL", "PENDING", "APPROVED", "REJECTED"] as const).map((st) => (
            <button
              key={st}
              type="button"
              className={orderFilter === st ? "primary small" : "soft small"}
              onClick={() => onOrderFilterChange(st)}
            >
              {st === "ALL" ? "Tất cả" : st === "PENDING" ? "Chờ duyệt" : st === "APPROVED" ? "Đã duyệt" : "Từ chối"}
            </button>
          ))}
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="border-b opacity-80">
              <th className="py-2 pr-3">Mã đơn</th>
              <th className="py-2 pr-3">Tài khoản</th>
              <th className="py-2 pr-3">Nâng cấp</th>
              <th className="py-2 pr-3">Số tiền / Lượt</th>
              <th className="py-2 pr-3">Nội dung CK</th>
              <th className="py-2 pr-3">Trạng thái</th>
              <th className="py-2">Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, 30).map((o) => (
              <tr key={o.order_id} className="border-b border-[var(--line)] last:border-0">
                <td className="py-2 pr-3 font-mono text-xs">{o.order_id}</td>
                <td className="py-2 pr-3 font-medium">{o.username}</td>
                <td className="py-2 pr-3">
                  {o.from_plan} → <strong>{o.target_plan}</strong>
                </td>
                <td className="py-2 pr-3">
                  {formatVnd(o.amount_vnd)} (+{o.credits_grant})
                </td>
                <td className="py-2 pr-3 font-mono text-xs">{o.transfer_note}</td>
                <td className="py-2 pr-3 text-xs">
                  <span
                    className={
                      o.status === "APPROVED"
                        ? "tone-emerald"
                        : o.status === "PENDING"
                          ? "tone-bronze"
                          : "tone-burgundy"
                    }
                  >
                    {o.status === "PENDING" ? "Chờ duyệt" : o.status === "APPROVED" ? "Đã duyệt" : "Từ chối"}
                  </span>
                </td>
                <td className="flex flex-wrap gap-1.5 py-2">
                  {o.status === "PENDING" ? (
                    <>
                      <button
                        type="button"
                        className="primary small"
                        onClick={() => onReviewOrder(o.order_id, "approve")}
                        disabled={busy}
                      >
                        <CheckCircle2 size={13} /> Duyệt
                      </button>
                      <button
                        type="button"
                        className="quiet small"
                        onClick={() => onReviewOrder(o.order_id, "reject")}
                        disabled={busy}
                      >
                        <XCircle size={13} /> Từ chối
                      </button>
                    </>
                  ) : (
                    <span className="sub text-xs">{o.reviewed_at ? o.reviewed_at.slice(0, 16) : "—"}</span>
                  )}
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={7} className="py-4 text-center opacity-70">
                  Không có đơn nâng cấp nào trong mục này.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
