import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  ArrowLeft,
  CheckCircle2,
  Coins,
  Crown,
  Download,
  Flame,
  Lock,
  LogOut,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Unlock,
  UserPlus,
  XCircle,
  Zap,
} from "lucide-react";
import { opsApi, type AdminDashboardData, type OpsConfig, type OpsUser, type PlanId } from "@/api/ops";

function formatVnd(amount: number): string {
  return `${Math.round(amount).toLocaleString("vi-VN")}đ`;
}

function workerStateLabel(state?: "sleeping" | "warming" | "ready", sec = 0): string {
  if (state === "ready") return "Sẵn sàng (Warm)";
  if (state === "warming") return sec > 0 ? `Đang nạp (${sec}s)` : "Đang nạp…";
  return "Đang ngủ (0đ)";
}

function formatCountdown(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}p ${String(s).padStart(2, "0")}s`;
}

function DailyBarChart({ series }: { series: AdminDashboardData["daily_series"] }) {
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
                fill={d.queries > 0 ? "var(--accent, #2563eb)" : "rgba(148,163,184,0.3)"}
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

export default function OpsAdmin({ onBack }: { onBack: () => void }) {
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [password, setPassword] = useState("");
  const [failedAdminPass, setFailedAdminPass] = useState<string | null>(null);
  const [authError, setAuthError] = useState("");
  const [data, setData] = useState<AdminDashboardData | null>(null);
  const [users, setUsers] = useState<OpsUser[]>([]);
  const [searchQ, setSearchQ] = useState("");
  const [cfgDraft, setCfgDraft] = useState<Partial<OpsConfig>>({});
  const [demoMins, setDemoMins] = useState(60);
  const [countdown, setCountdown] = useState(0);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  // Create user form
  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newCredits, setNewCredits] = useState(20);
  const [newNote, setNewNote] = useState("Admin cấp trực tiếp");
  const [failedCreateKey, setFailedCreateKey] = useState<string | null>(null);

  const newUsernameValid = /^[a-zA-Z0-9_.-]{3,32}$/.test(newUsername.trim());
  const newPasswordValid = Boolean(newPassword.trim()) && newPassword.length >= 6 && newPassword.length <= 128;
  const newCreditsValid = Number.isInteger(Number(newCredits)) && Number(newCredits) >= 0 && Number(newCredits) <= 10000;
  const createKey = `${newUsername.trim().toLowerCase()}|${newPassword}|${newCredits}`;
  const canCreateUser = !busy && newUsernameValid && newPasswordValid && newCreditsValid && failedCreateKey !== createKey;

  const inRange = (val: unknown, fallback: number, min: number, max: number) => {
    const n = Number(val ?? fallback);
    return Number.isInteger(n) && n >= min && n <= max;
  };

  const configValid =
    inRange(cfgDraft.per_min_session, 6, 1, 120) &&
    inRange(cfgDraft.per_hour_session, 30, 1, 1000) &&
    inRange(cfgDraft.per_hour_ip, 120, 1, 5000) &&
    inRange(cfgDraft.global_day_limit, 300, 1, 20000) &&
    inRange(cfgDraft.signup_bonus_credits, 5, 0, 500) &&
    inRange(cfgDraft.gpu_7b_scaledown_window, 120, 60, 1800) &&
    inRange(cfgDraft.gpu_14b_scaledown_window, 360, 60, 1800) &&
    inRange(cfgDraft.plus_price_vnd, 30000, 0, 10_000_000) &&
    inRange(cfgDraft.plus_credits, 60, 1, 10000) &&
    inRange(cfgDraft.plus_14b_cost, 2, 1, 20) &&
    inRange(cfgDraft.pro_price_vnd, 60000, 0, 10_000_000) &&
    inRange(cfgDraft.pro_credits, 200, 1, 10000) &&
    inRange(cfgDraft.pro_14b_cost, 1, 1, 20) &&
    inRange(cfgDraft.pro_ab_cost, 3, 1, 20) &&
    inRange(cfgDraft.usd_to_vnd_rate, 25500, 15000, 40000) &&
    inRange(cfgDraft.free_min_limit, 3, 1, 120) &&
    inRange(cfgDraft.free_hr_limit, 15, 1, 1000) &&
    inRange(cfgDraft.free_max_sessions, 10, 1, 1000) &&
    inRange(cfgDraft.plus_min_limit, 8, 1, 120) &&
    inRange(cfgDraft.plus_hr_limit, 60, 1, 1000) &&
    inRange(cfgDraft.plus_max_sessions, 50, 1, 5000) &&
    inRange(cfgDraft.pro_min_limit, 15, 1, 240) &&
    inRange(cfgDraft.pro_hr_limit, 150, 1, 5000);

  // Custom topup modal/inline state
  const [customTarget, setCustomTarget] = useState<string | null>(null);
  const [customDelta, setCustomDelta] = useState(20);
  const [customNote, setCustomNote] = useState("Nạp lượt trực tiếp");
  const [resetTarget, setResetTarget] = useState<string | null>(null);
  const [resetPass, setResetPass] = useState("");
  const [logTab, setLogTab] = useState<"errors" | "txns">("errors");
  const [orderFilter, setOrderFilter] = useState<"ALL" | "PENDING" | "APPROVED" | "REJECTED">("ALL");

  const customDeltaValid =
    Number.isInteger(Number(customDelta)) &&
    Number(customDelta) !== 0 &&
    Math.abs(Number(customDelta)) <= 10000;
  const resetPassValid = Boolean(resetPass.trim()) && resetPass.length >= 6 && resetPass.length <= 128;

  const createInlineError =
    newUsername.length > 0 && !newUsernameValid
      ? "Tên tài khoản phải dài 3–32 ký tự, chỉ gồm chữ không dấu, số và '.', '_', '-'."
      : newPassword.length > 0 && !newPasswordValid
        ? "Mật khẩu phải dài từ 6 đến 128 ký tự và không chỉ gồm khoảng trắng."
        : !newCreditsValid
          ? "Số lượt nạp đầu phải là số nguyên từ 0 đến 10000."
          : "";

  const loadAll = useCallback(async (q = "") => {
    try {
      const trimmed = q.trim();
      if (trimmed) {
        const userRes = await opsApi.adminListUsers(trimmed);
        setUsers(userRes.users);
        setAuthed(true);
        return;
      }
      const dash = await opsApi.adminDashboard();
      setData(dash);
      setCfgDraft(dash.config);
      setCountdown(dash.gpu.demo_remaining_sec);
      if (Array.isArray(dash.users)) {
        setUsers(dash.users);
      } else {
        const userRes = await opsApi.adminListUsers("");
        setUsers(userRes.users);
      }
      setAuthed(true);
    } catch (err) {
      const status = (err as { status?: number })?.status;
      if (status === 401) {
        setAuthed(false);
      } else {
        setNotice(err instanceof Error ? err.message : "Không tải được dữ liệu quản trị.");
      }
    }
  }, []);

  useEffect(() => {
    void loadAll("");
  }, [loadAll]);

  useEffect(() => {
    if (countdown <= 0) return;
    const t = setInterval(() => setCountdown((c) => Math.max(0, c - 1)), 1000);
    return () => clearInterval(t);
  }, [countdown]);

  useEffect(() => {
    if (!authed || data?.gpu.state !== "warming") return;
    const poll = setInterval(() => {
      void loadAll(searchQ);
    }, 4000);
    return () => clearInterval(poll);
  }, [authed, data?.gpu.state, loadAll, searchQ]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !password.trim() || failedAdminPass === password) return;
    setAuthError("");
    setBusy(true);
    try {
      await opsApi.adminLogin(password);
      setPassword("");
      setFailedAdminPass(null);
      await loadAll(searchQ);
    } catch (err) {
      setFailedAdminPass(password);
      setAuthError(err instanceof Error ? err.message : "Đăng nhập quản trị thất bại.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLogout() {
    await opsApi.adminLogout();
    setAuthed(false);
    setData(null);
  }

  async function saveConfig() {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminUpdateConfig(cfgDraft);
      setCfgDraft(res.config);
      setData((prev) => (prev ? { ...prev, config: res.config } : prev));
      setNotice("Đã lưu cấu hình nóng (có hiệu lực ngay trong <1 giây).");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi lưu cấu hình.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleDemo(enabled: boolean) {
    setBusy(true);
    setNotice("");
    try {
      const warm14 = Boolean(cfgDraft.demo_warm_14b ?? true);
      const warm7 = Boolean(cfgDraft.demo_warm_7b ?? false);
      const res = await opsApi.adminSetDemoMode(enabled, demoMins, warm14, warm7);
      setCountdown(res.gpu.demo_remaining_sec);
      setData((prev) => (prev ? { ...prev, gpu: res.gpu } : prev));
      setNotice(
        !enabled
          ? "Đã tắt Chế độ Demo (min_containers=0 cho cả 2 worker)."
          : res.gpu.state === "ready"
            ? `Đã bật Chế độ Demo (${demoMins} phút, GPU đã sẵn sàng).`
            : `Đã bật Chế độ Demo (${demoMins} phút). Đang khởi động GPU L4 đã chọn (~35–50 giây).`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đổi chế độ Demo.");
    } finally {
      setBusy(false);
    }
  }

  async function triggerWarmup(target: "14b" | "7b" | "both" = "14b") {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminWarmup(target);
      setData((prev) => (prev ? { ...prev, gpu: res.gpu } : prev));
      const targetLabel = target === "both" ? "cả 7B & 14B" : target.toUpperCase();
      setNotice(
        res.gpu.state === "ready"
          ? `GPU Worker (${targetLabel}) hiện đã ở trạng thái Sẵn sàng (Warm).`
          : `Đã gửi lệnh đánh thức GPU Worker (${targetLabel}, ~35–50 giây nếu đang ngủ).`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đánh thức GPU.");
    } finally {
      setBusy(false);
    }
  }

  async function reviewOrder(orderId: string, action: "approve" | "reject") {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminReviewOrder(orderId, action);
      setData((prev) => {
        if (!prev) return prev;
        const nextOrders = prev.orders?.map((o) => (o.order_id === res.order.order_id ? res.order : o));
        return { ...prev, orders: nextOrders };
      });
      if (res.user) {
        setUsers((prev) => prev.map((u) => (u.username === res.user!.username ? res.user! : u)));
      }
      setNotice(
        action === "approve"
          ? `Đã duyệt đơn ${res.order.order_id}: nâng ${res.order.username} lên ${res.order.target_plan} (+${res.order.credits_grant} lượt).`
          : `Đã từ chối đơn ${res.order.order_id} của ${res.order.username}.`,
      );
      void loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi xử lý đơn nâng cấp.");
    } finally {
      setBusy(false);
    }
  }

  async function changeUserPlan(username: string, plan: PlanId) {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminSetUserPlan(username, {
        plan,
        grant_cycle_credits: plan !== "FREE",
        duration_days: 30,
        note: `Admin chuyển gói sang ${plan}`,
      });
      setUsers((prev) => prev.map((u) => (u.username === res.user.username ? res.user : u)));
      setNotice(`Đã chuyển tài khoản ${res.user.username} sang gói ${res.user.plan ?? plan} (${res.user.credits} lượt).`);
      void loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đổi gói tài khoản.");
    } finally {
      setBusy(false);
    }
  }

  async function seedDemoAccounts() {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminSeedDemoAccounts();
      setUsers((prev) => {
        const byName = new Map(prev.map((u) => [u.username, u]));
        for (const acc of res.accounts) byName.set(acc.username, acc);
        return Array.from(byName.values());
      });
      setNotice(`Đã sẵn sàng bộ tài khoản Demo Hội đồng: ${res.accounts.map((a) => `${a.username} (${a.plan})`).join(", ")}.`);
      void loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi tạo bộ tài khoản demo.");
    } finally {
      setBusy(false);
    }
  }

  async function createUser(e: React.FormEvent) {
    e.preventDefault();
    if (!canCreateUser) return;
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminCreateUser({
        username: newUsername.trim(),
        password: newPassword,
        initial_credits: Number(newCredits),
        note: newNote.trim() || "Admin tạo tài khoản",
      });
      setUsers((prev) => [res.user, ...prev]);
      setNewUsername("");
      setNewPassword("");
      setFailedCreateKey(null);
      setNotice(`Đã tạo tài khoản ${res.user.username} với ${res.user.credits} lượt.`);
    } catch (err) {
      setFailedCreateKey(createKey);
      setNotice(err instanceof Error ? err.message : "Lỗi tạo tài khoản.");
    } finally {
      setBusy(false);
    }
  }

  async function quickTopup(username: string, delta: number, note: string) {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminTopup(username, delta, note);
      setUsers((prev) => prev.map((u) => (u.username === res.user.username ? res.user : u)));
      setNotice(`Đã cập nhật ví ${res.user.username}: ${res.user.credits} lượt.`);
      setCustomTarget(null);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi cập nhật ví.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleLock(u: OpsUser) {
    setBusy(true);
    try {
      const res = await opsApi.adminUpdateUser(u.username, { locked: !u.locked });
      setUsers((prev) => prev.map((item) => (item.username === u.username ? res.user : item)));
      setNotice(u.locked ? `Đã mở khóa ${u.username}.` : `Đã khóa ${u.username}.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi cập nhật trạng thái.");
    } finally {
      setBusy(false);
    }
  }

  async function submitResetPassword(e: React.FormEvent) {
    e.preventDefault();
    if (!resetTarget || !resetPassValid || busy) return;
    setBusy(true);
    try {
      await opsApi.adminUpdateUser(resetTarget, { new_password: resetPass });
      setNotice(`Đã đặt lại mật khẩu cho ${resetTarget}.`);
      setResetTarget(null);
      setResetPass("");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đặt lại mật khẩu.");
    } finally {
      setBusy(false);
    }
  }

  if (authed === null) {
    return (
      <main className="mx-auto max-w-4xl p-6">
        <p role="status">Đang kiểm tra phiên quản trị…</p>
      </main>
    );
  }

  if (!authed) {
    return (
      <main className="mx-auto max-w-md p-6">
        <button type="button" className="quiet mb-4" onClick={onBack}>
          <ArrowLeft size={16} /> Về trang giải đề
        </button>
        <section className="callout p-6">
          <h1 className="flex items-center gap-2 text-lg font-semibold">
            <ShieldCheck size={20} /> Quản trị hệ thống VietLaw
          </h1>
          <p className="sub mt-1">Nhập mật khẩu quản trị để điều khiển hệ thống, cấu hình và ví người dùng.</p>
          <form noValidate onSubmit={handleLogin} className="mt-4 flex flex-col gap-3">
            <input
              type="password"
              autoFocus
              className="field"
              placeholder="Mật khẩu quản trị…"
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
                setAuthError("");
              }}
            />
            {authError && (
              <p className="caution text-sm" role="alert">
                {authError}
              </p>
            )}
            <button
              type="submit"
              className="primary"
              disabled={busy || !password.trim() || failedAdminPass === password}
            >
              {busy ? "Đang xác thực…" : "Mở bảng điều khiển"}
            </button>
          </form>
        </section>
      </main>
    );
  }

  const warmingSec = data?.gpu.warming_elapsed_sec ?? 0;
  const gpuLabel =
    data?.gpu.state === "ready"
      ? "Sẵn sàng (Warm)"
      : data?.gpu.state === "warming"
        ? warmingSec > 0
          ? `Đang nạp GPU… (${warmingSec}s)`
          : "Đang nạp GPU…"
        : "Đang ngủ (Scale-to-zero)";

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-4 md:p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button type="button" className="soft" onClick={onBack}>
            <ArrowLeft size={16} /> Trang chính
          </button>
          <div>
            <h1 className="text-xl font-semibold">Bảng điều khiển Quản trị VietLaw</h1>
            <p className="sub text-xs">
              Trạng thái GPU: <strong>{gpuLabel}</strong>
              {data?.gpu.workers && (
                <>
                  {" · "}14B: <strong>{workerStateLabel(data.gpu.workers["14b"]?.state, data.gpu.workers["14b"]?.warming_elapsed_sec)}</strong>
                  {" · "}7B: <strong>{workerStateLabel(data.gpu.workers["7b"]?.state, data.gpu.workers["7b"]?.warming_elapsed_sec)}</strong>
                </>
              )}
              {countdown > 0 && ` · Demo còn ${formatCountdown(countdown)}`}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="soft" onClick={() => void loadAll(searchQ)} disabled={busy}>
            <RefreshCw size={14} /> Làm mới
          </button>
          <a className="soft inline-flex items-center gap-1" href="/api/v1/admin/export" download="vietlaw-ops-export.json">
            <Download size={14} /> Xuất JSON
          </a>
          <button type="button" className="quiet" onClick={handleLogout}>
            <LogOut size={14} /> Đăng xuất
          </button>
        </div>
      </header>

      {notice && (
        <div className="callout" role="status">
          {notice}
        </div>
      )}

      {/* KPI Cards */}
      {data && (
        <section className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <div className="callout p-3">
            <div className="sub text-xs">Lượt hỏi hôm nay / Trần</div>
            <div className="mt-1 text-xl font-semibold">
              {data.today.queries} / {data.config.global_day_limit}
            </div>
          </div>
          <div className="callout p-3">
            <div className="sub text-xs">Ước tính GPU hôm nay</div>
            <div className="mt-1 text-xl font-semibold">${data.today.estimated_gpu_usd.toFixed(3)}</div>
          </div>
          <div className="callout p-3">
            <div className="sub text-xs">Tài khoản / Tổng số dư ví</div>
            <div className="mt-1 text-xl font-semibold">
              {data.user_summary.total_users} TK · {data.user_summary.total_credits_remaining} lượt
            </div>
          </div>
          <div className="callout p-3">
            <div className="sub text-xs">Lỗi 429 / 500 hôm nay</div>
            <div className="mt-1 text-xl font-semibold">
              {data.today.errors_429} / {data.today.errors_500}
            </div>
          </div>
        </section>
      )}

      {/* Business & Unit Economics Analytics */}
      {data?.business_analytics && (
        <section className="callout space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 font-semibold">
              <TrendingUp size={16} /> Phân tích Kinh doanh & Unit Economics (SaaS)
            </h2>
            <span className="sub text-xs">
              Tỷ giá quy đổi: {formatVnd(Number(cfgDraft.usd_to_vnd_rate ?? 25500))}/USD · Đơn chờ duyệt:{" "}
              <strong>{data.business_analytics.orders_summary.pending}</strong>
            </span>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded border p-3">
              <div className="sub text-xs">MRR / Tổng doanh thu</div>
              <div className="mt-1 text-lg font-semibold text-emerald-400">
                {formatVnd(data.business_analytics.mrr_vnd)}
              </div>
              <div className="sub text-xs">
                Tổng thu: {formatVnd(data.business_analytics.total_revenue_vnd)} · ARPU: {formatVnd(data.business_analytics.arpu_vnd)}
              </div>
            </div>
            <div className="rounded border p-3">
              <div className="sub text-xs">Chi phí GPU vs Lợi nhuận gộp</div>
              <div className="mt-1 text-lg font-semibold">
                {formatVnd(data.business_analytics.gross_profit_vnd)} ({data.business_analytics.gross_margin_pct.toFixed(1)}%)
              </div>
              <div className="sub text-xs">
                GPU L4: ${data.business_analytics.estimated_gpu_usd.toFixed(3)} (~{formatVnd(data.business_analytics.estimated_gpu_vnd)})
              </div>
            </div>
            <div className="rounded border p-3">
              <div className="sub text-xs">Phân bổ người dùng ({data.business_analytics.paying_users} trả phí)</div>
              <div className="mt-1 text-sm font-semibold">
                FREE: {data.business_analytics.plan_distribution.FREE} · PLUS: {data.business_analytics.plan_distribution.PLUS} · PRO:{" "}
                {data.business_analytics.plan_distribution.PRO}
              </div>
              <div className="sub text-xs">
                Đơn: {data.business_analytics.orders_summary.approved} duyệt · {data.business_analytics.orders_summary.rejected} từ chối
              </div>
            </div>
            <div className="rounded border p-3">
              <div className="sub text-xs">Tỷ lệ gọi Model ({data.business_analytics.model_usage.total} lượt)</div>
              <div className="mt-1 text-sm font-semibold">
                7B: {data.business_analytics.model_usage.pct_7b}% · 14B: {data.business_analytics.model_usage.pct_14b}% · A/B:{" "}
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

      {/* GPU Controls + Hot Config */}
      <section className="grid gap-4 md:grid-cols-2">
        <div className="callout space-y-3 p-4">
          <h2 className="flex items-center gap-2 font-semibold">
            <Flame size={16} /> Điều khiển 2 Worker L4 & Chế độ Demo
          </h2>
          {data?.gpu.workers && (
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded border p-2">
                <div className="flex items-center gap-1 font-semibold">
                  <Sparkles size={13} /> VietLaw 14B AWQ
                </div>
                <div className="sub mt-0.5">
                  {workerStateLabel(data.gpu.workers["14b"]?.state, data.gpu.workers["14b"]?.warming_elapsed_sec)} · Scale-down{" "}
                  {data.gpu.workers["14b"]?.scaledown_window ?? 360}s
                </div>
              </div>
              <div className="rounded border p-2">
                <div className="flex items-center gap-1 font-semibold">
                  <Zap size={13} /> VietLaw 7B AWQ
                </div>
                <div className="sub mt-0.5">
                  {workerStateLabel(data.gpu.workers["7b"]?.state, data.gpu.workers["7b"]?.warming_elapsed_sec)} · Scale-down{" "}
                  {data.gpu.workers["7b"]?.scaledown_window ?? 120}s
                </div>
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className="primary" onClick={() => void triggerWarmup("14b")} disabled={busy}>
              <Activity size={14} /> Làm ấm 14B
            </button>
            <button type="button" className="soft" onClick={() => void triggerWarmup("7b")} disabled={busy}>
              <Zap size={14} /> Làm ấm 7B
            </button>
            <button type="button" className="soft" onClick={() => void triggerWarmup("both")} disabled={busy}>
              Làm ấm cả 2
            </button>
            <select
              aria-label="Thời lượng Demo"
              className="field w-auto"
              value={demoMins}
              onChange={(e) => setDemoMins(Number(e.target.value))}
            >
              <option value={30}>30 phút</option>
              <option value={60}>60 phút</option>
              <option value={90}>90 phút</option>
            </select>
            {data?.gpu.demo_active ? (
              <button type="button" className="soft" onClick={() => void toggleDemo(false)} disabled={busy}>
                <PauseCircle size={14} /> Tắt Demo ({formatCountdown(countdown)})
              </button>
            ) : (
              <button type="button" className="soft" onClick={() => void toggleDemo(true)} disabled={busy}>
                <PlayCircle size={14} /> Bật Demo (0s chờ)
              </button>
            )}
          </div>
          <div className="space-y-1.5 pt-1 text-sm">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.enable_7b_worker ?? true)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, enable_7b_worker: e.target.checked }))}
              />
              <span>Bật Worker VietLaw 7B</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.enable_14b_worker ?? true)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, enable_14b_worker: e.target.checked }))}
              />
              <span>Bật Worker VietLaw 14B</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.enable_ab_compare ?? true)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, enable_ab_compare: e.target.checked }))}
              />
              <span>Bật tính năng So sánh A/B (7B vs 14B)</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.demo_warm_14b ?? true)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, demo_warm_14b: e.target.checked }))}
              />
              <span>Giữ ấm 14B khi bật Chế độ Demo</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.demo_warm_7b ?? false)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, demo_warm_7b: e.target.checked }))}
              />
              <span>Giữ ấm 7B khi bật Chế độ Demo (chỉ bật khi test A/B)</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.maintenance_mode)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, maintenance_mode: e.target.checked }))}
              />
              <span>Khóa khẩn cấp / Bảo trì AI (ngừng nhận lượt mới)</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.auto_warmup_on_focus)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, auto_warmup_on_focus: e.target.checked }))}
              />
              <span>Tự đánh thức GPU ngầm khi người dùng bấm vào ô nhập đề</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(cfgDraft.allow_self_register)}
                onChange={(e) => setCfgDraft((p) => ({ ...p, allow_self_register: e.target.checked }))}
              />
              <span>Cho phép người dùng tự đăng ký tài khoản mới</span>
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3 pt-1 text-xs">
            <label className="flex flex-col gap-1">
              <span>Scale-down 7B (60–1800s)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.gpu_7b_scaledown_window ?? 120}
                onChange={(e) => setCfgDraft((p) => ({ ...p, gpu_7b_scaledown_window: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Scale-down 14B (60–1800s)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.gpu_14b_scaledown_window ?? 360}
                onChange={(e) => setCfgDraft((p) => ({ ...p, gpu_14b_scaledown_window: Number(e.target.value) }))}
              />
            </label>
          </div>
        </div>

        <div className="callout space-y-3 p-4">
          <h2 className="font-semibold">Cấu hình Gói SaaS, Giới hạn & Tỷ giá</h2>
          <div className="grid grid-cols-2 gap-2.5 text-xs md:grid-cols-3">
            <label className="flex flex-col gap-1">
              <span>Lượt/phút (chung)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.per_min_session ?? 6}
                onChange={(e) => setCfgDraft((p) => ({ ...p, per_min_session: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Lượt/giờ (chung)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.per_hour_session ?? 30}
                onChange={(e) => setCfgDraft((p) => ({ ...p, per_hour_session: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Lượt/giờ/IP</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.per_hour_ip ?? 120}
                onChange={(e) => setCfgDraft((p) => ({ ...p, per_hour_ip: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Trần lượt/ngày</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.global_day_limit ?? 300}
                onChange={(e) => setCfgDraft((p) => ({ ...p, global_day_limit: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Quà đăng ký FREE</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.signup_bonus_credits ?? 5}
                onChange={(e) => setCfgDraft((p) => ({ ...p, signup_bonus_credits: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Tỷ giá USD/VND</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.usd_to_vnd_rate ?? 25500}
                onChange={(e) => setCfgDraft((p) => ({ ...p, usd_to_vnd_rate: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Giá PLUS (VND)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.plus_price_vnd ?? 30000}
                onChange={(e) => setCfgDraft((p) => ({ ...p, plus_price_vnd: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Lượt PLUS</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.plus_credits ?? 60}
                onChange={(e) => setCfgDraft((p) => ({ ...p, plus_credits: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Phí 14B (PLUS)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.plus_14b_cost ?? 2}
                onChange={(e) => setCfgDraft((p) => ({ ...p, plus_14b_cost: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Giá PRO (VND)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.pro_price_vnd ?? 60000}
                onChange={(e) => setCfgDraft((p) => ({ ...p, pro_price_vnd: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Lượt PRO</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.pro_credits ?? 200}
                onChange={(e) => setCfgDraft((p) => ({ ...p, pro_credits: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Phí 14B / A-B (PRO)</span>
              <div className="flex gap-1">
                <input
                  type="number"
                  aria-label="Phí 14B gói PRO"
                  className="field w-1/2"
                  value={cfgDraft.pro_14b_cost ?? 1}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, pro_14b_cost: Number(e.target.value) }))}
                />
                <input
                  type="number"
                  aria-label="Phí A/B gói PRO"
                  className="field w-1/2"
                  value={cfgDraft.pro_ab_cost ?? 3}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, pro_ab_cost: Number(e.target.value) }))}
                />
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span>FREE (phút/giờ/phiên)</span>
              <div className="flex gap-1">
                <input
                  type="number"
                  aria-label="FREE lượt/phút"
                  className="field w-1/3"
                  value={cfgDraft.free_min_limit ?? 3}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, free_min_limit: Number(e.target.value) }))}
                />
                <input
                  type="number"
                  aria-label="FREE lượt/giờ"
                  className="field w-1/3"
                  value={cfgDraft.free_hr_limit ?? 15}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, free_hr_limit: Number(e.target.value) }))}
                />
                <input
                  type="number"
                  aria-label="FREE tối đa phiên"
                  className="field w-1/3"
                  value={cfgDraft.free_max_sessions ?? 10}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, free_max_sessions: Number(e.target.value) }))}
                />
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span>PLUS (phút/giờ/phiên)</span>
              <div className="flex gap-1">
                <input
                  type="number"
                  aria-label="PLUS lượt/phút"
                  className="field w-1/3"
                  value={cfgDraft.plus_min_limit ?? 8}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, plus_min_limit: Number(e.target.value) }))}
                />
                <input
                  type="number"
                  aria-label="PLUS lượt/giờ"
                  className="field w-1/3"
                  value={cfgDraft.plus_hr_limit ?? 60}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, plus_hr_limit: Number(e.target.value) }))}
                />
                <input
                  type="number"
                  aria-label="PLUS tối đa phiên"
                  className="field w-1/3"
                  value={cfgDraft.plus_max_sessions ?? 50}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, plus_max_sessions: Number(e.target.value) }))}
                />
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span>PRO (phút/giờ)</span>
              <div className="flex gap-1">
                <input
                  type="number"
                  aria-label="PRO lượt/phút"
                  className="field w-1/2"
                  value={cfgDraft.pro_min_limit ?? 15}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, pro_min_limit: Number(e.target.value) }))}
                />
                <input
                  type="number"
                  aria-label="PRO lượt/giờ"
                  className="field w-1/2"
                  value={cfgDraft.pro_hr_limit ?? 150}
                  onChange={(e) => setCfgDraft((p) => ({ ...p, pro_hr_limit: Number(e.target.value) }))}
                />
              </div>
            </label>
          </div>
          {!configValid && (
            <p className="text-xs text-red-400" role="alert">
              Một hoặc nhiều thông số cấu hình đang nằm ngoài ngưỡng số nguyên hợp lệ.
            </p>
          )}
          <button type="button" className="primary" onClick={saveConfig} disabled={busy || !configValid}>
            Lưu cấu hình nóng (&lt;1s)
          </button>
        </div>
      </section>

      {/* Upgrade Orders Queue */}
      {data?.orders && (
        <section className="callout space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 font-semibold">
              <Crown size={16} /> Hàng đợi Duyệt đơn Nâng cấp ({data.orders.filter((o) => o.status === "PENDING").length} chờ duyệt)
            </h2>
            <div className="flex gap-1.5 text-xs">
              {(["ALL", "PENDING", "APPROVED", "REJECTED"] as const).map((st) => (
                <button
                  key={st}
                  type="button"
                  className={orderFilter === st ? "primary small" : "soft small"}
                  onClick={() => setOrderFilter(st)}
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
                {data.orders
                  .filter((o) => orderFilter === "ALL" || o.status === orderFilter)
                  .slice(0, 30)
                  .map((o) => (
                    <tr key={o.order_id} className="border-b last:border-0">
                      <td className="py-2 pr-3 font-mono text-xs">{o.order_id}</td>
                      <td className="py-2 pr-3 font-medium">{o.username}</td>
                      <td className="py-2 pr-3">
                        {o.from_plan} → <strong>{o.target_plan}</strong>
                      </td>
                      <td className="py-2 pr-3">
                        {formatVnd(o.amount_vnd)} (+{o.credits_grant})
                      </td>
                      <td className="py-2 pr-3 font-mono text-xs">{o.transfer_note}</td>
                      <td className="py-2 pr-3 text-xs font-semibold">
                        {o.status === "PENDING" ? "Chờ duyệt" : o.status === "APPROVED" ? "Đã duyệt" : "Từ chối"}
                      </td>
                      <td className="flex flex-wrap gap-1.5 py-2">
                        {o.status === "PENDING" ? (
                          <>
                            <button
                              type="button"
                              className="primary small"
                              onClick={() => void reviewOrder(o.order_id, "approve")}
                              disabled={busy}
                            >
                              <CheckCircle2 size={13} /> Duyệt
                            </button>
                            <button
                              type="button"
                              className="quiet small"
                              onClick={() => void reviewOrder(o.order_id, "reject")}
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
                {data.orders.filter((o) => orderFilter === "ALL" || o.status === orderFilter).length === 0 && (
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
      )}

      {/* User Accounts & Wallet ("Quán Net") */}
      <section className="callout space-y-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 font-semibold">
            <Coins size={16} /> Quản lý Tài khoản, Gói & Nạp Lượt
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className="soft" onClick={() => void seedDemoAccounts()} disabled={busy}>
              <Crown size={14} /> Tạo bộ Demo Hội đồng
            </button>
            <Search size={14} />
            <input
              type="search"
              className="field w-48"
              placeholder="Tìm tên tài khoản…"
              value={searchQ}
              onChange={(e) => {
                setSearchQ(e.target.value);
                void loadAll(e.target.value);
              }}
            />
          </div>
        </div>

        <form noValidate onSubmit={createUser} className="grid gap-2 rounded border p-3 md:grid-cols-5">
          <input
            type="text"
            maxLength={32}
            className="field"
            placeholder="Tên tài khoản mới (3-32 ký tự)"
            value={newUsername}
            onChange={(e) => setNewUsername(e.target.value)}
          />
          <input
            type="password"
            maxLength={128}
            className="field"
            placeholder="Mật khẩu (>=6 ký tự)"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
          <input
            type="number"
            min={0}
            className="field"
            placeholder="Số lượt nạp đầu"
            value={newCredits}
            onChange={(e) => setNewCredits(Number(e.target.value))}
          />
          <input
            type="text"
            className="field"
            placeholder="Ghi chú"
            value={newNote}
            onChange={(e) => setNewNote(e.target.value)}
          />
          <button type="submit" className="primary" disabled={!canCreateUser}>
            <UserPlus size={14} /> Tạo & Nạp
          </button>
        </form>
        {createInlineError && (
          <p className="text-xs text-red-400" role="status">
            {createInlineError}
          </p>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b opacity-80">
                <th className="py-2 pr-3">Tài khoản</th>
                <th className="py-2 pr-3">Gói</th>
                <th className="py-2 pr-3">Số dư ví</th>
                <th className="py-2 pr-3">Đã dùng</th>
                <th className="py-2 pr-3">Trạng thái</th>
                <th className="py-2">Nạp nhanh & Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.username} className="border-b last:border-0">
                  <td className="py-2 pr-3 font-medium">{u.username}</td>
                  <td className="py-2 pr-3">
                    <select
                      aria-label={`Đổi gói cho ${u.username}`}
                      className="field w-auto py-1 text-xs font-semibold"
                      value={u.plan ?? "FREE"}
                      disabled={busy}
                      onChange={(e) => void changeUserPlan(u.username, e.target.value as PlanId)}
                    >
                      <option value="FREE">FREE</option>
                      <option value="PLUS">PLUS</option>
                      <option value="PRO">PRO</option>
                    </select>
                  </td>
                  <td className="py-2 pr-3 font-semibold">{u.credits} lượt</td>
                  <td className="py-2 pr-3">{u.total_used}</td>
                  <td className="py-2 pr-3">{u.locked ? "Đã khóa" : "Hoạt động"}</td>
                  <td className="flex flex-wrap items-center gap-1.5 py-2">
                    <button type="button" className="soft" onClick={() => void quickTopup(u.username, 5, "Nạp nhanh +5")} disabled={busy}>
                      +5
                    </button>
                    <button type="button" className="soft" onClick={() => void quickTopup(u.username, 20, "Nạp nhanh +20")} disabled={busy}>
                      +20
                    </button>
                    <button type="button" className="soft" onClick={() => void quickTopup(u.username, 50, "Nạp nhanh +50")} disabled={busy}>
                      +50
                    </button>
                    <button
                      type="button"
                      className="quiet"
                      onClick={() => {
                        setCustomTarget(customTarget === u.username ? null : u.username);
                        setCustomDelta(10);
                      }}
                    >
                      Tùy chỉnh
                    </button>
                    <button type="button" className="quiet" onClick={() => void toggleLock(u)} disabled={busy}>
                      {u.locked ? <Unlock size={13} /> : <Lock size={13} />} {u.locked ? "Mở" : "Khóa"}
                    </button>
                    <button
                      type="button"
                      className="quiet"
                      onClick={() => {
                        setResetTarget(resetTarget === u.username ? null : u.username);
                        setResetPass("");
                        setCustomTarget(null);
                      }}
                      disabled={busy}
                    >
                      Đổi MK
                    </button>
                  </td>
                </tr>
              ))}
              {users.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-4 text-center opacity-70">
                    Chưa có tài khoản nào.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {customTarget && (
          <div className="space-y-1.5 rounded border p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span>
                Điều chỉnh ví <strong>{customTarget}</strong>:
              </span>
              <input
                type="number"
                className="field w-28"
                value={customDelta}
                onChange={(e) => setCustomDelta(Number(e.target.value))}
              />
              <input
                type="text"
                className="field flex-1"
                placeholder="Ghi chú giao dịch"
                value={customNote}
                onChange={(e) => setCustomNote(e.target.value)}
              />
              <button
                type="button"
                className="primary"
                onClick={() => void quickTopup(customTarget, customDelta, customNote)}
                disabled={busy || !customDeltaValid}
              >
                Xác nhận
              </button>
              <button type="button" className="quiet" onClick={() => setCustomTarget(null)}>
                Hủy
              </button>
            </div>
            {!customDeltaValid && (
              <p className="text-xs text-red-400">Nhập số lượt khác 0 (dương để nạp, âm để trừ).</p>
            )}
          </div>
        )}
        {resetTarget && (
          <form onSubmit={submitResetPassword} className="space-y-1.5 rounded border p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span>
                Đặt mật khẩu mới cho <strong>{resetTarget}</strong>:
              </span>
              <input
                type="password"
                maxLength={128}
                className="field flex-1"
                placeholder="Nhập mật khẩu mới (tối thiểu 6 ký tự)"
                value={resetPass}
                onChange={(e) => setResetPass(e.target.value)}
              />
              <button type="submit" className="primary" disabled={busy || !resetPassValid}>
                Lưu mật khẩu
              </button>
              <button type="button" className="quiet" onClick={() => { setResetTarget(null); setResetPass(""); }}>
                Hủy
              </button>
            </div>
            {resetPass.length > 0 && !resetPassValid && (
              <p className="text-xs text-red-400">Mật khẩu mới phải dài từ 6 đến 128 ký tự.</p>
            )}
          </form>
        )}
      </section>

      {/* 14-day Chart & Logs */}
      {data && (
        <section className="grid gap-4 md:grid-cols-2">
          <div className="callout p-4">
            <h2 className="font-semibold">Lượt hỏi 14 ngày gần nhất</h2>
            <DailyBarChart series={data.daily_series} />
          </div>
          <div className="callout p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">Nhật ký hệ thống & Giao dịch</h2>
              <div className="flex gap-1.5 text-xs">
                <button
                  type="button"
                  className={logTab === "errors" ? "primary small" : "soft small"}
                  onClick={() => setLogTab("errors")}
                >
                  Lỗi 429/500 ({data.recent_errors.length})
                </button>
                <button
                  type="button"
                  className={logTab === "txns" ? "primary small" : "soft small"}
                  onClick={() => setLogTab("txns")}
                >
                  Lịch sử nạp / trừ lượt ({data.recent_txns.length})
                </button>
              </div>
            </div>
            <div className="mt-2 max-h-48 space-y-1 overflow-y-auto text-xs">
              {logTab === "errors" ? (
                <>
                  {data.recent_errors.slice(0, 15).map((e, idx) => (
                    <div key={idx} className="border-b py-1">
                      <span className="font-semibold">[{e.status}]</span> {e.ts} · {e.username} ({e.ip}) — {e.detail}
                    </div>
                  ))}
                  {data.recent_errors.length === 0 && <p className="sub">Chưa ghi nhận lỗi 429/500.</p>}
                </>
              ) : (
                <>
                  {data.recent_txns.slice(0, 20).map((t, idx) => (
                    <div key={idx} className="border-b py-1">
                      <span className={t.delta >= 0 ? "font-semibold text-emerald-400" : "font-semibold text-amber-400"}>
                        {t.delta >= 0 ? `+${t.delta}` : t.delta}
                      </span>{" "}
                      · <strong>{t.username ?? "—"}</strong> (còn {t.balance_after} lượt) · {t.ts} — {t.note}
                    </div>
                  ))}
                  {data.recent_txns.length === 0 && <p className="sub">Chưa có giao dịch nạp/trừ lượt nào.</p>}
                </>
              )}
            </div>
          </div>
        </section>
      )}
    </main>
  );
}
