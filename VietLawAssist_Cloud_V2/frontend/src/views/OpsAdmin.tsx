import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  ArrowLeft,
  Coins,
  Download,
  Flame,
  Lock,
  LogOut,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Search,
  ShieldCheck,
  Unlock,
  UserPlus,
} from "lucide-react";
import { opsApi, type AdminDashboardData, type OpsConfig, type OpsUser } from "@/api/ops";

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

  const configValid =
    Number(cfgDraft.per_min_session ?? 6) >= 1 &&
    Number(cfgDraft.per_hour_session ?? 30) >= 1 &&
    Number(cfgDraft.per_hour_ip ?? 120) >= 1 &&
    Number(cfgDraft.global_day_limit ?? 300) >= 1 &&
    Number(cfgDraft.signup_bonus_credits ?? 5) >= 0;

  // Custom topup modal/inline state
  const [customTarget, setCustomTarget] = useState<string | null>(null);
  const [customDelta, setCustomDelta] = useState(20);
  const [customNote, setCustomNote] = useState("Nạp lượt trực tiếp");
  const [resetTarget, setResetTarget] = useState<string | null>(null);
  const [resetPass, setResetPass] = useState("");
  const [logTab, setLogTab] = useState<"errors" | "txns">("errors");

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
      const [dash, userRes] = await Promise.all([
        opsApi.adminDashboard(),
        opsApi.adminListUsers(q),
      ]);
      setData(dash);
      setCfgDraft(dash.config);
      setCountdown(dash.gpu.demo_remaining_sec);
      setUsers(userRes.users);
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
      setNotice("Đã lưu cấu hình nóng (có hiệu lực ngay trong <1 giây).");
      await loadAll(searchQ);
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
      const res = await opsApi.adminSetDemoMode(enabled, demoMins);
      setCountdown(res.gpu.demo_remaining_sec);
      setNotice(
        !enabled
          ? "Đã tắt Chế độ Demo (min_containers=0)."
          : res.gpu.state === "ready"
            ? `Đã bật Chế độ Demo (${demoMins} phút, GPU đã sẵn sàng).`
            : `Đã bật Chế độ Demo (${demoMins} phút). Đang khởi động GPU L4 (~35–50 giây), trạng thái sẽ tự chuyển sang Sẵn sàng khi hoàn tất.`,
      );
      await loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đổi chế độ Demo.");
    } finally {
      setBusy(false);
    }
  }

  async function triggerWarmup() {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminWarmup();
      setNotice(
        res.gpu.state === "ready"
          ? "GPU Worker hiện đã ở trạng thái Sẵn sàng (Warm)."
          : "Đã gửi lệnh đánh thức GPU Worker (~35–50 giây nếu đang ngủ). Trạng thái sẽ tự cập nhật khi sẵn sàng.",
      );
      await loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đánh thức GPU.");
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
      setNewUsername("");
      setNewPassword("");
      setFailedCreateKey(null);
      setNotice(`Đã tạo tài khoản ${res.user.username} với ${res.user.credits} lượt.`);
      await loadAll(searchQ);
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
      setNotice(`Đã cập nhật ví ${res.user.username}: ${res.user.credits} lượt.`);
      setCustomTarget(null);
      await loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi cập nhật ví.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleLock(u: OpsUser) {
    setBusy(true);
    try {
      await opsApi.adminUpdateUser(u.username, { locked: !u.locked });
      setNotice(u.locked ? `Đã mở khóa ${u.username}.` : `Đã khóa ${u.username}.`);
      await loadAll(searchQ);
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

      {/* GPU Controls + Hot Config */}
      <section className="grid gap-4 md:grid-cols-2">
        <div className="callout space-y-3 p-4">
          <h2 className="flex items-center gap-2 font-semibold">
            <Flame size={16} /> Điều khiển GPU & Chế độ Demo
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className="primary" onClick={triggerWarmup} disabled={busy}>
              <Activity size={14} /> Đánh thức GPU ngay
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
          <div className="space-y-2 pt-2 text-sm">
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
        </div>

        <div className="callout space-y-3 p-4">
          <h2 className="font-semibold">Giới hạn chia sẻ (NAT Wi-Fi) & Quà đăng ký</h2>
          <div className="grid grid-cols-2 gap-3 text-sm">
            <label className="flex flex-col gap-1">
              <span>Lượt/phút/tài khoản</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.per_min_session ?? 6}
                onChange={(e) => setCfgDraft((p) => ({ ...p, per_min_session: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Lượt/giờ/tài khoản</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.per_hour_session ?? 30}
                onChange={(e) => setCfgDraft((p) => ({ ...p, per_hour_session: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Lượt/giờ/IP (mạng dùng chung)</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.per_hour_ip ?? 120}
                onChange={(e) => setCfgDraft((p) => ({ ...p, per_hour_ip: Number(e.target.value) }))}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span>Trần lượt/ngày toàn hệ thống</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.global_day_limit ?? 300}
                onChange={(e) => setCfgDraft((p) => ({ ...p, global_day_limit: Number(e.target.value) }))}
              />
            </label>
            <label className="col-span-2 flex flex-col gap-1">
              <span>Tặng sẵn lượt khi tự đăng ký</span>
              <input
                type="number"
                className="field"
                value={cfgDraft.signup_bonus_credits ?? 5}
                onChange={(e) => setCfgDraft((p) => ({ ...p, signup_bonus_credits: Number(e.target.value) }))}
              />
            </label>
          </div>
          <button type="button" className="primary" onClick={saveConfig} disabled={busy || !configValid}>
            Lưu cấu hình nóng (&lt;1s)
          </button>
        </div>
      </section>

      {/* User Accounts & Wallet ("Quán Net") */}
      <section className="callout space-y-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 font-semibold">
            <Coins size={16} /> Quản lý Tài khoản & Nạp Lượt
          </h2>
          <div className="flex items-center gap-2">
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
                  <td colSpan={5} className="py-4 text-center opacity-70">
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
