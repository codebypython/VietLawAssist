import { useEffect, useId, useRef, useState } from "react";
import { Calendar, Check, Clock, Coins, Crown, Lock, Sparkles, X } from "lucide-react";
import type { OpsUser, PlanId } from "@/api/ops";
import { planLabel, planShortLabel, roleLabel } from "@/lib/displayLabels";

function formatShortDate(iso?: string | null): string {
  if (!iso) return "Chưa ghi nhận";
  const datePart = iso.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(datePart)) return "Chưa ghi nhận";
  return datePart.split("-").reverse().join("/");
}

export default function SubscriptionInfoPopover({
  user,
  onOpenUpgrade,
}: {
  user: OpsUser;
  onOpenUpgrade: () => void;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const plan: PlanId = (user.plan as PlanId) || "FREE";
  const caps = user.plan_capabilities;
  const latestInvoice = user.invoices && user.invoices.length > 0 ? user.invoices[user.invoices.length - 1] : null;
  const registeredDate = formatShortDate(latestInvoice?.issued_at ?? user.created_at);
  const expiresDate =
    plan === "FREE" || !user.plan_expires_iso
      ? "Không giới hạn"
      : formatShortDate(user.plan_expires_iso);

  const totalPool = Math.max(1, (user.credits ?? 0) + (user.total_used ?? 0));
  const remainPct = Math.min(100, Math.max(0, Math.round(((user.credits ?? 0) / totalPool) * 100)));

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        className="soft inline-flex items-center gap-1 px-2 py-1"
        title="Xem thông tin gói đăng ký & số dư lượt hỏi"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen((v) => !v)}
      >
        <Crown size={13} />
        <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] font-semibold">
          {planShortLabel(plan)}
        </span>
        <strong>{user.username}</strong> · {user.credits} lượt
      </button>

      {open && (
        <div
          id={panelId}
          role="dialog"
          aria-label="Thông tin gói đăng ký"
          className="vl-sub-popover"
        >
          <div className="vl-sub-popover-head">
            <div>
              <div className="flex items-center gap-1.5 font-semibold text-sm">
                <Crown size={14} className="text-amber-400" />
                <span>{planLabel(plan)}</span>
              </div>
              <div className="sub text-[11px]">
                {user.username}
                {user.role && user.role !== "student" ? ` · ${roleLabel(user.role)}` : ""}
              </div>
            </div>
            <button
              type="button"
              className="icon"
              aria-label="Đóng thông tin gói"
              onClick={() => setOpen(false)}
            >
              <X size={14} />
            </button>
          </div>

          <div className="vl-sub-dates">
            <div className="vl-sub-date-box">
              <span className="sub flex items-center gap-1 text-[11px]">
                <Calendar size={11} /> Ngày đăng ký
              </span>
              <strong className="text-xs">{registeredDate}</strong>
            </div>
            <div className="vl-sub-date-box">
              <span className="sub flex items-center gap-1 text-[11px]">
                <Clock size={11} /> Ngày hết hạn
              </span>
              <strong className="text-xs">{expiresDate}</strong>
            </div>
          </div>

          <div className="vl-sub-wallet">
            <div className="flex items-center justify-between text-xs">
              <span className="flex items-center gap-1">
                <Coins size={12} /> Còn lại: <strong>{user.credits} lượt</strong>
              </span>
              <span className="sub">Đã dùng: <strong>{user.total_used}</strong> lượt</span>
            </div>
            <div className="vl-sub-progress" aria-hidden="true">
              <div className="vl-sub-progress-fill" style={{ width: `${remainPct}%` }} />
            </div>
          </div>

          <div className="space-y-1 text-xs">
            <div className="font-semibold flex items-center gap-1 opacity-90">
              <Sparkles size={12} /> Quyền lợi gói hiện tại
            </div>
            <ul className="space-y-1 opacity-90">
              <li className="flex items-start gap-1.5">
                <Check size={12} className="mt-0.5 shrink-0 text-emerald-700" />
                <span>VietLaw 7B - Tiêu chuẩn ({caps?.cost_7b ?? 1} lượt/câu)</span>
              </li>
              <li className="flex items-start gap-1.5">
                {caps?.cost_14b != null ? (
                  <Check size={12} className="mt-0.5 shrink-0 text-emerald-700" />
                ) : (
                  <Lock size={12} className="mt-0.5 shrink-0 opacity-60" />
                )}
                <span className={caps?.cost_14b != null ? undefined : "opacity-70"}>
                  {caps?.cost_14b != null
                    ? `VietLaw 14B - Chuyên sâu (${caps.cost_14b} lượt/câu)`
                    : "Chưa mở khóa VietLaw 14B - Chuyên sâu"}
                </span>
              </li>
              <li className="flex items-start gap-1.5">
                {caps?.allow_compare ? (
                  <Check size={12} className="mt-0.5 shrink-0 text-emerald-700" />
                ) : (
                  <Lock size={12} className="mt-0.5 shrink-0 opacity-60" />
                )}
                <span className={caps?.allow_compare ? undefined : "opacity-70"}>
                  {caps?.allow_compare
                    ? `So sánh song song 2–4 mô hình (${caps.cost_compare ?? 3} lượt/lần) & mô hình beta`
                    : "Chưa mở khóa So sánh nhiều mô hình"}
                </span>
              </li>
              <li className="flex items-start gap-1.5">
                <Check size={12} className="mt-0.5 shrink-0 text-emerald-700" />
                <span>
                  Tốc độ: {caps?.min_limit ?? 3} lượt/phút · {caps?.hr_limit ?? 15} lượt/giờ
                </span>
              </li>
              <li className="flex items-start gap-1.5">
                <Check size={12} className="mt-0.5 shrink-0 text-emerald-700" />
                <span>
                  Lưu lịch sử trên máy:{" "}
                  {caps?.max_sessions ? `tối đa ${caps.max_sessions} phiên` : "Không giới hạn"}
                </span>
              </li>
            </ul>
          </div>

          <div className="pt-1 border-t border-[var(--line)]">
            <button
              type="button"
              className="soft small w-full"
              onClick={() => {
                setOpen(false);
                onOpenUpgrade();
              }}
            >
              <Crown size={13} /> Mở bảng Gói &amp; Nâng cấp
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
