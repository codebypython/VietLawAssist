import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, Activity, Download, LogOut, Moon, RefreshCw, Sun } from "lucide-react";
import { opsApi, type AdminDashboardData, type OpsConfig, type OpsUser, type PlanId, type RoleId } from "@/api/ops";
import { useOpsAuth } from "@/context/OpsAuthContext";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { roleLabel } from "@/lib/displayLabels";
import { formatCountdown, workerStateLabel } from "./ops-admin/AdminHelpers";
import { AdminLoginView } from "./ops-admin/AdminLoginView";
import { AdminAnalyticsSection } from "./ops-admin/AdminAnalyticsSection";
import { AdminModelShowcaseSection } from "./ops-admin/AdminModelShowcaseSection";
import { AdminPipelineInspectorModal } from "./ops-admin/AdminPipelineInspectorModal";
import { buildCleanConfigPatch, validateOpsConfigDraft } from "./ops-admin/AdminConfigRules";
import { AdminGpuAndConfigSection } from "./ops-admin/AdminGpuAndConfigSection";
import { AdminModelsSection } from "./ops-admin/AdminModelsSection";
import { AdminOrdersSection, type AdminOrderFilter } from "./ops-admin/AdminOrdersSection";
import { AdminUsersSection } from "./ops-admin/AdminUsersSection";
import { AdminLogsSection } from "./ops-admin/AdminLogsSection";
import { DownloadConfirmDialog } from "@/components/DownloadConfirmDialog";

export default function OpsAdmin({
  onBack,
  dark,
  onToggleTheme,
}: {
  onBack: () => void;
  dark?: boolean;
  onToggleTheme?: () => void;
}) {
  const { setModelMode } = useOpsAuth();
  const { create } = useWorkspaceSessions();
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [adminUsername, setAdminUsername] = useState("");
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
  const [confirmExportOpen, setConfirmExportOpen] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);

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

  const configValidation = validateOpsConfigDraft(cfgDraft);

  const [customTarget, setCustomTarget] = useState<string | null>(null);
  const [customDelta, setCustomDelta] = useState(20);
  const [customNote, setCustomNote] = useState("Nạp lượt trực tiếp");
  const [resetTarget, setResetTarget] = useState<string | null>(null);
  const [resetPass, setResetPass] = useState("");
  const [logTab, setLogTab] = useState<"errors" | "txns">("errors");
  const [orderFilter, setOrderFilter] = useState<AdminOrderFilter>("ALL");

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

  async function handleLogin(e: FormEvent) {
    e.preventDefault();
    const attemptKey = `${adminUsername}|${password}`;
    if (busy || !password.trim() || failedAdminPass === attemptKey) return;
    setAuthError("");
    setBusy(true);
    try {
      await opsApi.adminLogin(password, adminUsername);
      setPassword("");
      setFailedAdminPass(null);
      await loadAll(searchQ);
    } catch (err) {
      setFailedAdminPass(attemptKey);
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
    if (!configValidation.isValid) return;
    setBusy(true);
    setNotice("");
    try {
      const cleanPatch = buildCleanConfigPatch(cfgDraft);
      const res = await opsApi.adminUpdateConfig(cleanPatch);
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
          ? "Đã tắt Chế độ giữ ấm GPU (các máy chủ AI sẽ tự động chuyển sang chế độ tiết kiệm khi không có người dùng)."
          : res.gpu.state === "ready"
            ? `Đã bật Chế độ giữ ấm GPU (${demoMins} phút, máy chủ AI đã sẵn sàng).`
            : `Đã bật Chế độ giữ ấm GPU (${demoMins} phút). Đang khởi động máy chủ AI đã chọn (~35–50 giây).`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đổi chế độ giữ ấm GPU.");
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
          ? `Máy chủ AI (${targetLabel}) hiện đã ở trạng thái Sẵn sàng.`
          : `Đã gửi lệnh đánh thức máy chủ AI (${targetLabel}, ~35–50 giây nếu đang nghỉ).`,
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

  async function testSepayWebhook(orderId: string) {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminTestSepayWebhook(orderId);
      setNotice(
        res.outcome === "approved"
          ? `Test Webhook SePay thành công: đơn ${orderId} đã tự động kích hoạt (${res.order?.external_txn_id ?? "GD test"}).`
          : `Test Webhook SePay trả về trạng thái: ${res.outcome}.`,
      );
      void loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi chạy kiểm thử Webhook SePay.");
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

  async function changeUserRole(username: string, role: RoleId) {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminSetUserRole(username, role);
      setUsers((prev) => prev.map((u) => (u.username === res.user.username ? res.user : u)));
      setNotice(`Đã đổi vai trò tài khoản ${res.user.username} sang ${roleLabel(res.user.role ?? role)}.`);
      void loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi đổi vai trò tài khoản.");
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
      setNotice(`Đã sẵn sàng bộ tài khoản mẫu: ${res.accounts.map((a) => `${a.username} (${a.plan})`).join(", ")}.`);
      void loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi tạo bộ tài khoản mẫu.");
    } finally {
      setBusy(false);
    }
  }

  async function createUser(e: FormEvent) {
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

  async function submitResetPassword(e: FormEvent) {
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

  async function revokeUserSessions(username: string) {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminRevokeUserSessions(username);
      setUsers((prev) => prev.map((item) => (item.username === username ? res.user : item)));
      setNotice(`Đã thu hồi toàn bộ phiên đăng nhập của ${username}.`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi thu hồi phiên đăng nhập.");
    } finally {
      setBusy(false);
    }
  }

  async function deleteUser(username: string) {
    setBusy(true);
    setNotice("");
    try {
      const res = await opsApi.adminDeleteUser(username);
      setUsers((prev) => prev.filter((item) => item.username !== res.username));
      setNotice(`Đã xóa tài khoản ${res.username} (gói ${res.previous_plan}, ${res.previous_credits} lượt).`);
      void loadAll(searchQ);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Lỗi xóa tài khoản.");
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
      <AdminLoginView
        onBack={onBack}
        dark={dark}
        onToggleTheme={onToggleTheme}
        username={adminUsername}
        onUsernameChange={(val) => {
          setAdminUsername(val);
          setAuthError("");
        }}
        password={password}
        onPasswordChange={(val) => {
          setPassword(val);
          setAuthError("");
        }}
        authError={authError}
        busy={busy}
        failedAdminPass={failedAdminPass}
        onSubmit={handleLogin}
      />
    );
  }

  const perms = new Set(data?.actor?.permissions ?? []);
  const canViewAnalytics = perms.has("view_analytics");
  const canManageConfig = perms.has("manage_config");
  const canManageModels = perms.has("manage_all_models") || perms.has("manage_own_models");
  const canManageBilling = perms.has("manage_billing");
  const canManageUsers = perms.has("manage_users");
  const canManageRoles = perms.has("manage_roles");

  const warmingSec = data?.gpu.warming_elapsed_sec ?? 0;
  const gpuLabel =
    data?.gpu.state === "ready"
      ? "Sẵn sàng"
      : data?.gpu.state === "warming"
        ? warmingSec > 0
          ? `Đang khởi động máy chủ AI… (${warmingSec}s)`
          : "Đang khởi động máy chủ AI…"
        : "Đang nghỉ (tiết kiệm chi phí)";

  return (
    <main className="mx-auto max-w-[1400px] space-y-6 p-4 md:p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button type="button" className="soft" onClick={onBack}>
            <ArrowLeft size={16} /> Trang chính
          </button>
          <div>
            <h1 className="text-xl font-semibold">
              Bảng điều khiển Quản trị VietLaw{" "}
              {data?.actor && (
                <span className="text-xs font-normal text-[var(--sub)]">
                  · {data.actor.username} · {roleLabel(data.actor.role)}
                </span>
              )}
            </h1>
            <p className="sub text-xs">
              Trạng thái GPU: <strong>{gpuLabel}</strong>
              {data?.gpu.workers && (
                <>
                  {" · "}14B: <strong>{workerStateLabel(data.gpu.workers["14b"]?.state, data.gpu.workers["14b"]?.warming_elapsed_sec)}</strong>
                  {" · "}7B: <strong>{workerStateLabel(data.gpu.workers["7b"]?.state, data.gpu.workers["7b"]?.warming_elapsed_sec)}</strong>
                </>
              )}
              {countdown > 0 && ` · Giữ ấm còn ${formatCountdown(countdown)}`}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="primary small" onClick={() => setInspectorOpen(true)}>
            <Activity size={14} /> Kiểm tra luồng xử lý
          </button>
          <button type="button" className="soft" onClick={() => void loadAll(searchQ)} disabled={busy}>
            <RefreshCw size={14} /> Làm mới
          </button>
          <button type="button" className="soft inline-flex items-center gap-1" onClick={() => setConfirmExportOpen(true)}>
            <Download size={14} /> Tải báo cáo dữ liệu
          </button>
          <DownloadConfirmDialog
            open={confirmExportOpen}
            onOpenChange={setConfirmExportOpen}
            title="Tải báo cáo vận hành hệ thống"
            fileName="vietlaw-ops-export.json"
            formatLabel="JSON (.json)"
            description="Xuất dữ liệu thống kê vận hành, đơn nâng cấp và nhật ký tổng hợp từ cổng quản trị."
            scopeNote="Không bao gồm mật khẩu tài khoản hay khóa bí mật máy chủ."
            onConfirm={() => {
              const link = document.createElement("a");
              link.href = "/api/v1/admin/export";
              link.download = "vietlaw-ops-export.json";
              document.body.appendChild(link);
              link.click();
              link.remove();
            }}
          />
          {onToggleTheme && (
            <button
              type="button"
              className="icon"
              aria-label={dark ? "Giao diện sáng" : "Giao diện tối"}
              title={dark ? "Giao diện sáng" : "Giao diện tối"}
              onClick={onToggleTheme}
            >
              {dark ? <Sun size={16} /> : <Moon size={16} />}
            </button>
          )}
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

      {data && (
        <AdminModelShowcaseSection
          data={data}
          onLaunchDemoCompare={(query, mode) => {
            setModelMode("compare");
            create(query, mode);
            onBack();
          }}
        />
      )}

      {data && canViewAnalytics && (
        <AdminAnalyticsSection data={data} usdRate={Number(cfgDraft.usd_to_vnd_rate ?? 25500)} />
      )}

      {canManageConfig && (
        <AdminGpuAndConfigSection
          gpu={data?.gpu}
          googleOAuthStatus={data?.google_oauth_status}
          emailSmtpStatus={data?.email_smtp_status}
          cfgDraft={cfgDraft}
          setCfgDraft={setCfgDraft}
          demoMins={demoMins}
          onDemoMinsChange={setDemoMins}
          countdown={countdown}
          busy={busy}
          configValidation={configValidation}
          onTriggerWarmup={(target) => void triggerWarmup(target)}
          onToggleDemo={(enabled) => void toggleDemo(enabled)}
          onSaveConfig={() => void saveConfig()}
        />
      )}

      {(canManageModels || canViewAnalytics) && (
        <AdminModelsSection
          models={data?.custom_models ?? []}
          busy={busy}
          onChanged={() => void loadAll(searchQ)}
          onNotice={setNotice}
        />
      )}

      {data?.orders && (canManageBilling || canViewAnalytics) && (
        <AdminOrdersSection
          orders={data.orders}
          orderFilter={orderFilter}
          onOrderFilterChange={setOrderFilter}
          busy={busy || !canManageBilling}
          canTestSepayWebhook={
            Boolean(cfgDraft.allow_sepay_test_webhook) &&
            (data.actor?.role === "super_admin" || Boolean(data.actor?.is_break_glass))
          }
          onReviewOrder={(id, act) => void reviewOrder(id, act)}
          onTestSepayWebhook={(id) => void testSepayWebhook(id)}
        />
      )}

      {canManageUsers && (
        <AdminUsersSection
          users={users}
          currentActorUsername={data?.actor?.username}
          searchQ={searchQ}
          onSearchChange={(q) => {
            setSearchQ(q);
            void loadAll(q);
          }}
          busy={busy}
          newUsername={newUsername}
          onNewUsernameChange={setNewUsername}
          newPassword={newPassword}
          onNewPasswordChange={setNewPassword}
          newCredits={newCredits}
          onNewCreditsChange={setNewCredits}
          newNote={newNote}
          onNewNoteChange={setNewNote}
          canCreateUser={canCreateUser}
          createInlineError={createInlineError}
          onCreateUser={createUser}
          onSeedDemoAccounts={() => void seedDemoAccounts()}
          allowDemoSeed={Boolean(cfgDraft.allow_demo_seed)}
          canManageRoles={canManageRoles}
          onChangeUserPlan={(u, p) => void changeUserPlan(u, p)}
          onChangeUserRole={(u, r) => void changeUserRole(u, r)}
          onQuickTopup={(u, d, n) => void quickTopup(u, d, n)}
          onToggleLock={(u) => void toggleLock(u)}
          onRevokeUserSessions={(u) => void revokeUserSessions(u)}
          onDeleteUser={(u) => deleteUser(u)}
          customTarget={customTarget}
          onSetCustomTarget={setCustomTarget}
          customDelta={customDelta}
          onSetCustomDelta={setCustomDelta}
          customNote={customNote}
          onSetCustomNote={setCustomNote}
          customDeltaValid={customDeltaValid}
          resetTarget={resetTarget}
          onSetResetTarget={setResetTarget}
          resetPass={resetPass}
          onSetResetPass={setResetPass}
          resetPassValid={resetPassValid}
          onSubmitResetPassword={submitResetPassword}
        />
      )}

      {data && canViewAnalytics && (
        <AdminLogsSection data={data} logTab={logTab} onLogTabChange={setLogTab} />
      )}

      <AdminPipelineInspectorModal
        open={inspectorOpen}
        onOpenChange={setInspectorOpen}
        dashboard={data}
      />
    </main>
  );
}
