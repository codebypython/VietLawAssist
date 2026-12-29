import { CheckCircle2, Crown, FlaskConical, XCircle } from "lucide-react";
import type { UpgradeOrder } from "@/api/ops";
import { approvalSourceLabel, orderStatusLabel } from "@/lib/displayLabels";
import { formatVnd } from "./AdminHelpers";

export type AdminOrderFilter = "ALL" | "PENDING" | "APPROVED" | "REJECTED" | "EXPIRED";

interface AdminOrdersSectionProps {
  orders: UpgradeOrder[];
  orderFilter: AdminOrderFilter;
  onOrderFilterChange: (filter: AdminOrderFilter) => void;
  busy: boolean;
  canTestSepayWebhook?: boolean;
  onReviewOrder: (orderId: string, action: "approve" | "reject") => void;
  onTestSepayWebhook?: (orderId: string) => void;
}

export function AdminOrdersSection({
  orders,
  orderFilter,
  onOrderFilterChange,
  busy,
  canTestSepayWebhook = false,
  onReviewOrder,
  onTestSepayWebhook,
}: AdminOrdersSectionProps) {
  const filtered = orders.filter((o) => orderFilter === "ALL" || o.status === orderFilter);

  return (
    <section className="admin-surface space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Crown size={16} /> Hàng đợi Duyệt đơn Nâng cấp ({orders.filter((o) => o.status === "PENDING").length} chờ duyệt)
        </h2>
        <div className="flex flex-wrap gap-1.5 text-xs">
          {(["ALL", "PENDING", "APPROVED", "EXPIRED", "REJECTED"] as const).map((st) => (
            <button
              key={st}
              type="button"
              className={orderFilter === st ? "primary small" : "soft small"}
              onClick={() => onOrderFilterChange(st)}
            >
              {st === "ALL"
                ? "Tất cả"
                : st === "PENDING"
                  ? "Chờ duyệt"
                  : st === "APPROVED"
                    ? "Đã duyệt"
                    : st === "EXPIRED"
                      ? "Hết hạn"
                      : "Từ chối"}
            </button>
          ))}
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="border-b border-[var(--line)] opacity-80">
              <th className="py-2 pr-3">Mã đơn</th>
              <th className="py-2 pr-3">Tài khoản</th>
              <th className="py-2 pr-3">Nâng cấp</th>
              <th className="py-2 pr-3">Số tiền / Lượt</th>
              <th className="py-2 pr-3">Nội dung CK</th>
              <th className="py-2 pr-3">Trạng thái &amp; Đối soát</th>
              <th className="py-2">Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, 30).map((o) => {
              const statusTone =
                o.status === "APPROVED"
                  ? "tone-emerald"
                  : o.status === "PENDING"
                    ? "tone-bronze"
                    : o.status === "REJECTED"
                      ? "tone-burgundy"
                      : "tone-charcoal";
              return (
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
                    <span className={`inline-flex items-center gap-1.5 ${statusTone}`}>
                      <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
                      {orderStatusLabel(o.status)}
                    </span>
                    {o.approval_source && (
                      <div className="sub text-[11px]">{approvalSourceLabel(o.approval_source)}</div>
                    )}
                    {o.external_txn_id && (
                      <div className="font-mono text-[10px] opacity-75">GD: {o.external_txn_id}</div>
                    )}
                    {o.admin_note && o.admin_note.includes("thiếu") && (
                      <div className="tone-bronze text-[11px]">{o.admin_note}</div>
                    )}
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
                        {canTestSepayWebhook && onTestSepayWebhook && (
                          <button
                            type="button"
                            className="soft small"
                            onClick={() => onTestSepayWebhook(o.order_id)}
                            disabled={busy}
                            title="Giả lập Webhook SePay khớp đơn này để kiểm thử luồng tự động"
                          >
                            <FlaskConical size={13} /> Test Webhook SePay
                          </button>
                        )}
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
              );
            })}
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
