import { useCallback, useEffect, useRef, useState } from "react";
import { Check, CheckCircle2, Clock, Coins, Copy, Crown, LoaderCircle, Lock, QrCode, RefreshCw, ShieldCheck, Sparkles, XCircle, Zap } from "lucide-react";
import { opsApi, type PlanCapabilities, type PlanId, type UpgradeOrder } from "@/api/ops";
import { useOpsAuth } from "@/context/OpsAuthContext";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { approvalSourceLabel, orderStatusLabel, planLabel } from "@/lib/displayLabels";

function formatVnd(amount: number): string {
  return amount === 0 ? "0đ" : `${amount.toLocaleString("vi-VN")}đ`;
}

function formatRemainingMmSs(expiresTs?: number | null, nowSec?: number): string | null {
  if (!expiresTs || expiresTs <= 0) return null;
  const diff = Math.max(0, Math.floor(expiresTs - (nowSec ?? Date.now() / 1000)));
  const mm = String(Math.floor(diff / 60)).padStart(2, "0");
  const ss = String(diff % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

function SimulatedQrSvg({ code }: { code: string }) {
  // Deterministic decorative QR matrix for academic demo preview
  let seed = 0;
  for (let i = 0; i < code.length; i++) seed = (seed * 31 + code.charCodeAt(i)) >>> 0;
  const cells: JSX.Element[] = [];
  for (let r = 0; r < 13; r++) {
    for (let c = 0; c < 13; c++) {
      const inFinder = (r < 4 && c < 4) || (r < 4 && c > 8) || (r > 8 && c < 4);
      const on = inFinder
        ? r === 0 || r === 3 || c === 0 || c === 3 || (r === 1 && c === 1) || (r === 1 && c === 11) || (r === 11 && c === 1) || (r >= 1 && r <= 2 && c >= 1 && c <= 2) || (r >= 1 && r <= 2 && c >= 10 && c <= 11) || (r >= 10 && r <= 11 && c >= 1 && c <= 2)
        : ((seed + r * 17 + c * 31) % 3 === 0);
      if (on) {
        cells.push(<rect key={`${r}-${c}`} x={10 + c * 10} y={10 + r * 10} width={9} height={9} rx={1.2} fill="#0f172a" />);
      }
    }
  }
  return (
    <svg viewBox="0 0 150 150" className="h-32 w-32 rounded-lg bg-white p-1.5 shadow-sm" role="img" aria-label={`Mã VietQR mô phỏng ${code}`}>
      <rect width="150" height="150" fill="#ffffff" rx="8" />
      {cells}
    </svg>
  );
}

export default function PlanUpgradeModal() {
  const { opsState, upgradeModalOpen, upgradeHighlightPlan, closeUpgradeModal, refreshOps, openAuthModal } =
    useOpsAuth();
  const [tab, setTab] = useState<"plans" | "orders" | "wallet">("plans");
  const [orders, setOrders] = useState<UpgradeOrder[]>([]);
  const [activeOrder, setActiveOrder] = useState<UpgradeOrder | null>(null);
  const [activatedOrder, setActivatedOrder] = useState<UpgradeOrder | null>(null);
  const [qrStage, setQrStage] = useState<"primary" | "fallback" | "simulated">("primary");
  const [nowSec, setNowSec] = useState(() => Math.floor(Date.now() / 1000));
  const [confirmCancelId, setConfirmCancelId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const trackedPendingIdRef = useRef<string | null>(null);

  const plans = opsState?.plans;
  const user = opsState?.user;
  const currentPlan: PlanId = (user?.plan as PlanId) || "FREE";

  const loadOrders = useCallback(async () => {
    if (!opsState?.authenticated) return;
    try {
      const res = await opsApi.listMyOrders();
      setOrders(res.orders);
      const pending = res.orders.find((o) => o.status === "PENDING") ?? null;
      if (pending) {
        if (trackedPendingIdRef.current !== pending.order_id) {
          setQrStage("primary");
        }
        trackedPendingIdRef.current = pending.order_id;
        setActiveOrder(pending);
      } else {
        const prevId = trackedPendingIdRef.current;
        if (prevId) {
          const prevOrder = res.orders.find((o) => o.order_id === prevId);
          if (prevOrder?.status === "APPROVED") {
            setActivatedOrder(prevOrder);
            setActiveOrder(null);
            trackedPendingIdRef.current = null;
            refreshOps();
          } else if (prevOrder) {
            setActiveOrder(null);
            trackedPendingIdRef.current = null;
            if (prevOrder.status === "EXPIRED") {
              setNotice(`Đơn ${prevOrder.order_id} đã hết hạn thanh toán. Bạn có thể tạo đơn mới.`);
            }
          }
        } else {
          setActiveOrder(null);
        }
      }
    } catch {
      // Ignore transient errors
    }
  }, [opsState?.authenticated, refreshOps]);

  useEffect(() => {
    if (upgradeModalOpen) {
      setNotice("");
      setActivatedOrder(null);
      void loadOrders();
    }
  }, [upgradeModalOpen, loadOrders]);

  useEffect(() => {
    if (!upgradeModalOpen || activeOrder?.status !== "PENDING") return;
    const poll = window.setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      void loadOrders();
    }, 4000);
    return () => window.clearInterval(poll);
  }, [upgradeModalOpen, activeOrder?.status, loadOrders]);

  useEffect(() => {
    if (!upgradeModalOpen || activeOrder?.status !== "PENDING" || !activeOrder.expires_ts) return;
    setNowSec(Math.floor(Date.now() / 1000));
    const tick = window.setInterval(() => {
      const next = Math.floor(Date.now() / 1000);
      setNowSec(next);
      if (activeOrder.expires_ts && next >= activeOrder.expires_ts) {
        void loadOrders();
      }
    }, 1000);
    return () => window.clearInterval(tick);
  }, [upgradeModalOpen, activeOrder?.status, activeOrder?.expires_ts, loadOrders]);

  async function handleOrder(target: "PLUS" | "PRO") {
    if (!opsState?.authenticated) {
      closeUpgradeModal();
      openAuthModal();
      return;
    }
    setBusy(true);
    setNotice("");
    setActivatedOrder(null);
    setQrStage("primary");
    try {
      const res = await opsApi.createOrder(target, "sepay_vietqr");
      trackedPendingIdRef.current = res.order.order_id;
      setActiveOrder(res.order);
      await loadOrders();
      setNotice(
        res.order.auto_confirm_enabled
          ? `Đã tạo đơn nâng cấp gói ${target} (${res.order.order_id}). Quét mã VietQR để hệ thống tự động kích hoạt sau 2–5 giây.`
          : `Đã tạo đơn nâng cấp gói ${target} (mã đơn ${res.order.order_id}). Yêu cầu đang chờ xác nhận.`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Không thể tạo đơn nâng cấp.");
    } finally {
      setBusy(false);
    }
  }

  function copyText(txt: string, key = "ref") {
    void navigator.clipboard?.writeText(txt).then(() => {
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1800);
    });
  }

  async function handleCancelOrder(orderId: string) {
    setBusy(true);
    setNotice("");
    try {
      await opsApi.cancelOrder(orderId);
      setConfirmCancelId(null);
      if (activeOrder?.order_id === orderId) setActiveOrder(null);
      await loadOrders();
      refreshOps();
      setNotice(`Đã hủy đơn nâng cấp ${orderId}.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Không thể hủy đơn hàng.");
    } finally {
      setBusy(false);
    }
  }

  const txnsNewestFirst = [...(user?.transactions ?? [])].reverse();
  const stepIndex = activeOrder?.status === "PENDING" ? 2 : currentPlan !== "FREE" ? 3 : 1;

  const planList: PlanCapabilities[] = plans
    ? [plans.FREE, plans.PLUS, plans.PRO].filter(Boolean)
    : [];

  return (
    <Dialog open={upgradeModalOpen} onOpenChange={(v) => (!v ? closeUpgradeModal() : undefined)}>
      <DialogContent className="max-w-5xl max-h-[90vh] overflow-y-auto p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <DialogTitle className="flex items-center gap-2 text-lg font-semibold">
              <Crown size={18} />
              Gói dịch vụ & Nâng cấp VietLawAssist
            </DialogTitle>
            <DialogDescription className="mt-1 text-sm opacity-80">
              Chọn gói phù hợp để mở khóa <strong>VietLaw 14B - Chuyên sâu</strong> và <strong>So sánh song song nhiều mô hình</strong>.
            </DialogDescription>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={tab === "plans" ? "primary small" : "soft small"} onClick={() => setTab("plans")}>
              Bảng gói dịch vụ
            </button>
            <button type="button" className={tab === "orders" ? "primary small" : "soft small"} onClick={() => setTab("orders")}>
              Đơn hàng &amp; Hóa đơn ({orders.length})
            </button>
            <button type="button" className={tab === "wallet" ? "primary small" : "soft small"} onClick={() => setTab("wallet")}>
              <Coins size={12} /> Biến động ví lượt ({txnsNewestFirst.length})
            </button>
          </div>
        </div>

        {/* 3-step visual progress bar */}
        <div className="mt-3 grid grid-cols-3 gap-2 border-b border-[var(--line)] pb-3 text-xs">
          {[
            { num: 1, label: "1. Chọn gói" },
            { num: 2, label: "2. Chuyển khoản VietQR" },
            { num: 3, label: "3. Chờ duyệt & Kích hoạt" },
          ].map((s) => {
            const reached = stepIndex >= s.num;
            return (
              <div
                key={s.num}
                className={`flex items-center gap-1.5 px-1 py-0.5 ${
                  reached ? "font-semibold text-[var(--blue)]" : "text-[var(--sub)]"
                }`}
              >
                <span
                  className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full border text-[10px] ${
                    reached ? "border-[var(--blue)] text-[var(--blue)]" : "border-[var(--line)] text-[var(--sub)]"
                  }`}
                >
                  {reached ? <Check size={10} /> : s.num}
                </span>
                <span className="truncate">{s.label}</span>
              </div>
            );
          })}
        </div>

        {/* Real Benchmark Proof Bar */}
        <div className="mt-3 rounded-lg border border-[var(--line)] bg-[var(--rail)] p-3 text-xs space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold flex items-center gap-1.5">
              <Sparkles size={14} /> Đối chứng thực nghiệm Blind Judge (50 đề thực tế &amp; 140 đề chuẩn):
            </span>
            <span className="opacity-80">
              <Zap size={12} className="inline mr-1" />
              <strong>VietLaw 7B - Tiêu chuẩn:</strong> 7,41/10 (50% ≥ 8đ) ·{" "}
              <strong>VietLaw 14B - Chuyên sâu:</strong> 9,44/10 (94% ≥ 8đ · 10/10 Thừa kế · 0 bịa điều luật · Bộ khó 145: 93,8% đúng kết luận)
            </span>
          </div>
        </div>

        {notice && (
          <div className="callout mt-3 text-xs" role="status">
            {notice}
          </div>
        )}

        {tab === "plans" ? (
          <>
            <div className="mt-4 grid gap-3 md:grid-cols-3">
              {planList.map((p) => {
                const planRank: Record<PlanId, number> = { FREE: 0, PLUS: 1, PRO: 2 };
                const isCurrent = currentPlan === p.id;
                const isDowngrade = planRank[p.id] < planRank[currentPlan];
                const isHighlighted = upgradeHighlightPlan === p.id && !isCurrent && !isDowngrade;
                return (
                  <div
                    key={p.id}
                    className={`flex flex-col justify-between rounded-xl border bg-[var(--paper)] text-[var(--ink)] p-4 ${
                      isCurrent || isHighlighted ? "border-[var(--blue)] shadow-sm" : "border-[var(--line)]"
                    }`}
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-base">{p.name}</span>
                        <span className={isCurrent ? "text-[11px] tone-emerald" : "text-[11px] font-medium text-[var(--sub)]"}>
                          {isCurrent ? "Gói hiện tại" : p.badge}
                        </span>
                      </div>
                      <div className="mt-2 text-2xl font-bold">
                        {formatVnd(p.price_vnd)}
                        {p.cycle_days > 0 && <span className="text-xs font-normal opacity-70"> / {p.cycle_days} ngày</span>}
                      </div>
                      <ul className="mt-3 space-y-1.5 text-xs opacity-90">
                        <li className="flex items-center gap-1.5"><Check size={13} /> {p.cycle_credits} lượt hỏi / chu kỳ</li>
                        <li className="flex items-center gap-1.5"><Check size={13} /> VietLaw 7B - Tiêu chuẩn ({p.cost_7b} lượt/câu)</li>
                        <li className="flex items-center gap-1.5">
                          {p.cost_14b != null ? (
                            <>
                              <Check size={13} /> VietLaw 14B - Chuyên sâu ({p.cost_14b} lượt/câu)
                            </>
                          ) : (
                            <>
                              <Lock size={13} className="opacity-70" /> <span className="opacity-75">Khóa VietLaw 14B - Chuyên sâu</span>
                            </>
                          )}
                        </li>
                        <li className="flex items-center gap-1.5">
                          {p.allow_compare ? (
                            <>
                              <Check size={13} /> So sánh song song 2–4 mô hình ({p.cost_compare} lượt/lần)
                            </>
                          ) : (
                            <>
                              <Lock size={13} className="opacity-70" /> <span className="opacity-75">Không có So sánh nhiều mô hình</span>
                            </>
                          )}
                        </li>
                        <li className="flex items-center gap-1.5">
                          <Check size={13} /> Lưu lịch sử: {p.max_sessions ? `tối đa ${p.max_sessions} phiên` : "Không giới hạn"}
                        </li>
                        <li className="flex items-center gap-1.5">
                          <Check size={13} /> Tốc độ: {p.min_limit}/phút · {p.hr_limit}/giờ
                        </li>
                        <li className="flex items-center gap-1.5"><Check size={13} /> Xuất Word (.docx) & PDF</li>
                      </ul>
                    </div>
                    <div className="mt-4">
                      {p.id === "FREE" ? (
                        <button type="button" className="soft w-full" disabled>
                          {isCurrent ? "Gói hiện tại" : "Mặc định miễn phí"}
                        </button>
                      ) : isCurrent ? (
                        <>
                          <button type="button" className="soft w-full inline-flex items-center justify-center gap-1.5" disabled>
                            <Check size={14} /> Gói hiện tại
                          </button>
                          <button
                            type="button"
                            className="quiet small w-full mt-1.5"
                            disabled={busy}
                            onClick={() => void handleOrder(p.id as "PLUS" | "PRO")}
                          >
                            Gia hạn thêm 30 ngày
                          </button>
                        </>
                      ) : isDowngrade ? (
                        <button type="button" className="soft w-full inline-flex items-center justify-center gap-1.5 opacity-60" disabled>
                          <Lock size={13} /> Đã bao gồm trong {currentPlan}
                        </button>
                      ) : (
                        <button
                          type="button"
                          className={isHighlighted || p.id === "PRO" ? "primary w-full" : "soft w-full"}
                          disabled={busy}
                          onClick={() => void handleOrder(p.id as "PLUS" | "PRO")}
                        >
                          Nâng cấp {p.id}
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            {activatedOrder && (
              <div className="mt-4 rounded-xl border border-[var(--line)] bg-[var(--paper)] p-4 text-xs" role="status">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-semibold tone-emerald">
                    <CheckCircle2 size={17} />
                    Thanh toán thành công — Đã kích hoạt gói {activatedOrder.target_plan}!
                  </div>
                  <span className="font-mono text-[11px] text-[var(--sub)]">
                    {activatedOrder.order_id}
                    {activatedOrder.external_txn_id ? ` · GD ${activatedOrder.external_txn_id}` : ""}
                  </span>
                </div>
                <p className="mt-1.5 text-[var(--ink)]">
                  Đã cộng <strong>+{activatedOrder.credits_grant} lượt hỏi</strong> vào tài khoản{" "}
                  <strong>{user?.username}</strong> (số dư hiện tại: <strong>{user?.credits ?? "—"} lượt</strong>).
                </p>
              </div>
            )}

            {activeOrder && activeOrder.status === "PENDING" && (() => {
              const remaining = formatRemainingMmSs(activeOrder.expires_ts, nowSec);
              const imgSrc =
                qrStage === "primary"
                  ? activeOrder.qr_url
                  : qrStage === "fallback"
                    ? activeOrder.qr_fallback_url
                    : null;
              return (
                <div className="mt-4 rounded-xl border border-[var(--line)] bg-[var(--paper)] text-[var(--ink)] p-4">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <div className="space-y-1.5 text-xs flex-1 min-w-[260px]">
                      <div className="flex flex-wrap items-center gap-2 text-sm font-semibold">
                        <QrCode size={16} />
                        Đơn nâng cấp đang chờ thanh toán: <code>{activeOrder.order_id}</code>
                        {remaining && (
                          <span className="inline-flex items-center gap-1 text-xs tone-bronze">
                            <Clock size={12} /> Còn {remaining}
                          </span>
                        )}
                      </div>
                      <p>
                        Gói nâng cấp: <strong>{activeOrder.target_plan}</strong> · Số tiền:{" "}
                        <strong>{formatVnd(activeOrder.amount_vnd)}</strong>
                        <button type="button" className="quiet small ml-1" onClick={() => copyText(String(activeOrder.amount_vnd), "amount")}>
                          <Copy size={11} /> {copiedKey === "amount" ? "Đã chép" : "Chép số tiền"}
                        </button>
                        {" · "}Cộng: <strong>+{activeOrder.credits_grant} lượt</strong>
                      </p>
                      {activeOrder.account_number && (
                        <p className="flex flex-wrap items-center gap-2">
                          Tài khoản nhận: <strong>{activeOrder.bank_code}</strong> ·{" "}
                          <code>{activeOrder.account_number}</code>
                          {activeOrder.account_name ? ` (${activeOrder.account_name})` : ""}
                          <button type="button" className="quiet small" onClick={() => copyText(activeOrder.account_number || "", "acc")}>
                            <Copy size={12} /> {copiedKey === "acc" ? "Đã chép" : "Chép STK"}
                          </button>
                        </p>
                      )}
                      <p className="flex flex-wrap items-center gap-2">
                        Nội dung chuyển khoản (bắt buộc đúng mã): <code className="tone-navy">{activeOrder.transfer_note}</code>
                        <button type="button" className="quiet small" onClick={() => copyText(activeOrder.transfer_note, "ref")}>
                          <Copy size={12} /> {copiedKey === "ref" ? "Đã chép" : "Chép nội dung"}
                        </button>
                      </p>
                      <p className="flex items-center gap-1.5 text-[var(--sub)]">
                        <LoaderCircle size={12} className="animate-spin shrink-0" />
                        {activeOrder.auto_confirm_enabled
                          ? "Đang tự động kiểm tra giao dịch mỗi 4 giây — gói sẽ tự mở ngay khi tiền vào."
                          : "Hệ thống đang kiểm tra trạng thái đơn mỗi 4 giây (chờ cấu hình tài khoản SePay hoặc Admin duyệt)."}
                      </p>
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <button
                          type="button"
                          className="soft small"
                          onClick={() => {
                            refreshOps();
                            void loadOrders();
                          }}
                        >
                          <RefreshCw size={12} /> Kiểm tra ngay
                        </button>
                        {confirmCancelId === activeOrder.order_id ? (
                          <span className="inline-flex items-center gap-1.5">
                            <span className="opacity-85">Hủy đơn này?</span>
                            <button
                              type="button"
                              className="primary small"
                              disabled={busy}
                              onClick={() => void handleCancelOrder(activeOrder.order_id)}
                            >
                              Xác nhận hủy
                            </button>
                            <button type="button" className="quiet small" onClick={() => setConfirmCancelId(null)}>
                              Giữ lại
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="quiet small inline-flex items-center gap-1"
                            disabled={busy}
                            onClick={() => setConfirmCancelId(activeOrder.order_id)}
                          >
                            <XCircle size={12} /> Hủy đơn
                          </button>
                        )}
                      </div>
                    </div>
                    {imgSrc ? (
                      <div className="flex flex-col items-center gap-1">
                        <img
                          src={imgSrc}
                          alt={`Mã VietQR thanh toán đơn ${activeOrder.order_id}`}
                          className="h-40 w-40 rounded-lg border border-[var(--line)] bg-white p-1.5 object-contain shadow-sm"
                          onError={() => {
                            setQrStage((prev) =>
                              prev === "primary" && activeOrder.qr_fallback_url
                                ? "fallback"
                                : "simulated",
                            );
                          }}
                        />
                        <span className="text-[10px] text-[var(--sub)]">Quét bằng app Ngân hàng</span>
                      </div>
                    ) : (
                      <SimulatedQrSvg code={activeOrder.order_id} />
                    )}
                  </div>
                </div>
              );
            })()}
          </>
        ) : tab === "orders" ? (
          <div className="mt-4 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold">Lịch sử đơn nâng cấp &amp; hóa đơn ({user?.username ?? "Khách"})</span>
              <button type="button" className="soft small" onClick={() => { refreshOps(); void loadOrders(); }}>
                <RefreshCw size={12} /> Làm mới
              </button>
            </div>
            {orders.length === 0 ? (
              <p className="sub">Chưa có đơn nâng cấp nào.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-[var(--line)] text-[var(--sub)]">
                      <th className="py-1.5 pr-2">Mã đơn</th>
                      <th className="py-1.5 pr-2">Gói</th>
                      <th className="py-1.5 pr-2">Số tiền</th>
                      <th className="py-1.5 pr-2">Lượt cộng</th>
                      <th className="py-1.5 pr-2">Trạng thái</th>
                      <th className="py-1.5 pr-2">Thời gian</th>
                      <th className="py-1.5">Thao tác</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orders.map((o) => (
                      <tr key={o.order_id} className="border-b border-[var(--line)] last:border-b-0">
                        <td className="py-1.5 pr-2 font-mono">{o.order_id}</td>
                        <td className="py-1.5 pr-2">{o.target_plan}</td>
                        <td className="py-1.5 pr-2">{formatVnd(o.amount_vnd)}</td>
                        <td className="py-1.5 pr-2">+{o.credits_grant}</td>
                        <td className="py-1.5 pr-2">
                          <span
                            className={`inline-flex items-center gap-1.5 text-[11px] border-0 ${
                              o.status === "APPROVED"
                                ? "tone-emerald"
                                : o.status === "PENDING"
                                  ? "tone-bronze"
                                  : o.status === "REJECTED"
                                    ? "tone-burgundy"
                                    : "tone-charcoal"
                            }`}
                          >
                            <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
                            {orderStatusLabel(o.status)}
                          </span>
                          {o.approval_source && (
                            <div className="text-[10px] text-[var(--sub)]">{approvalSourceLabel(o.approval_source)}</div>
                          )}
                        </td>
                        <td className="py-1.5 pr-2">{o.created_at.slice(0, 16).replace("T", " ")}</td>
                        <td className="py-1.5">
                          {o.status === "PENDING" ? (
                            confirmCancelId === o.order_id ? (
                              <span className="inline-flex items-center gap-1">
                                <button
                                  type="button"
                                  className="primary small"
                                  disabled={busy}
                                  onClick={() => void handleCancelOrder(o.order_id)}
                                >
                                  Xác nhận
                                </button>
                                <button type="button" className="quiet small" onClick={() => setConfirmCancelId(null)}>
                                  Không
                                </button>
                              </span>
                            ) : (
                              <button
                                type="button"
                                className="quiet small"
                                disabled={busy}
                                onClick={() => setConfirmCancelId(o.order_id)}
                              >
                                Hủy đơn
                              </button>
                            )
                          ) : (
                            <span className="opacity-60">{o.admin_note || "—"}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {user?.invoices && user.invoices.length > 0 && (
              <div className="pt-2">
                <div className="font-semibold flex items-center gap-1 mb-1">
                  <ShieldCheck size={14} /> Biên lai &amp; Hóa đơn đã kích hoạt
                </div>
                <ul className="space-y-1 opacity-85">
                  {user.invoices.map((inv) => (
                    <li key={inv.order_id} className="rounded border border-[var(--line)] bg-[var(--rail)] px-2.5 py-1.5">
                      <code>{inv.order_id}</code> · {planLabel(inv.plan)} · {formatVnd(inv.amount_vnd)} · +{inv.credits_grant} lượt · Cấp lúc:{" "}
                      {inv.issued_at.slice(0, 16).replace("T", " ")} · Hết hạn: {inv.expires_at.slice(0, 16).replace("T", " ")}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ) : (
          <div className="mt-4 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold">Biến động ví lượt ({user?.username ?? "Khách"} · Số dư: {user?.credits ?? 0} lượt)</span>
              <button type="button" className="soft small" onClick={refreshOps}>
                <RefreshCw size={12} /> Làm mới
              </button>
            </div>
            {txnsNewestFirst.length === 0 ? (
              <p className="sub">Chưa có giao dịch ví lượt nào được ghi nhận.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-[var(--line)] text-[var(--sub)]">
                      <th className="py-1.5 pr-2">Thời gian</th>
                      <th className="py-1.5 pr-2">Biến động</th>
                      <th className="py-1.5 pr-2">Số dư sau</th>
                      <th className="py-1.5">Ghi chú</th>
                    </tr>
                  </thead>
                  <tbody>
                    {txnsNewestFirst.map((tx, idx) => (
                      <tr key={`${tx.ts}-${idx}`} className="border-b border-[var(--line)] last:border-b-0">
                        <td className="py-1.5 pr-2">{tx.ts.slice(0, 16).replace("T", " ")}</td>
                        <td className={`py-1.5 pr-2 font-mono font-semibold ${tx.delta >= 0 ? "tone-emerald" : "tone-burgundy"}`}>
                          {tx.delta >= 0 ? `+${tx.delta}` : tx.delta}
                        </td>
                        <td className="py-1.5 pr-2">{tx.balance_after} lượt</td>
                        <td className="py-1.5 opacity-85">{tx.note}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
