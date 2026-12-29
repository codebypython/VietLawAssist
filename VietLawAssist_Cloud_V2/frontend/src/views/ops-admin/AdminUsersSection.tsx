import { useState, type FormEvent } from "react";
import { Coins, Crown, Eye, Lock, LogOut, Search, Trash2, Unlock, UserPlus } from "lucide-react";
import type { OpsUser, PlanId, RoleId } from "@/api/ops";

interface AdminUsersSectionProps {
  users: OpsUser[];
  currentActorUsername?: string;
  searchQ: string;
  onSearchChange: (q: string) => void;
  busy: boolean;
  newUsername: string;
  onNewUsernameChange: (v: string) => void;
  newPassword: string;
  onNewPasswordChange: (v: string) => void;
  newCredits: number;
  onNewCreditsChange: (v: number) => void;
  newNote: string;
  onNewNoteChange: (v: string) => void;
  canCreateUser: boolean;
  createInlineError: string;
  onCreateUser: (e: FormEvent) => void;
  onSeedDemoAccounts: () => void;
  allowDemoSeed?: boolean;
  canManageRoles?: boolean;
  onChangeUserPlan: (username: string, plan: PlanId) => void;
  onChangeUserRole: (username: string, role: RoleId) => void;
  onQuickTopup: (username: string, delta: number, note: string) => void;
  onToggleLock: (user: OpsUser) => void;
  onRevokeUserSessions: (username: string) => void;
  onDeleteUser: (username: string) => Promise<void> | void;
  customTarget: string | null;
  onSetCustomTarget: (u: string | null) => void;
  customDelta: number;
  onSetCustomDelta: (d: number) => void;
  customNote: string;
  onSetCustomNote: (n: string) => void;
  customDeltaValid: boolean;
  resetTarget: string | null;
  onSetResetTarget: (u: string | null) => void;
  resetPass: string;
  onSetResetPass: (p: string) => void;
  resetPassValid: boolean;
  onSubmitResetPassword: (e: FormEvent) => void;
}

export function AdminUsersSection({
  users,
  currentActorUsername,
  searchQ,
  onSearchChange,
  busy,
  newUsername,
  onNewUsernameChange,
  newPassword,
  onNewPasswordChange,
  newCredits,
  onNewCreditsChange,
  newNote,
  onNewNoteChange,
  canCreateUser,
  createInlineError,
  onCreateUser,
  onSeedDemoAccounts,
  allowDemoSeed = false,
  canManageRoles = false,
  onChangeUserPlan,
  onChangeUserRole,
  onQuickTopup,
  onToggleLock,
  onRevokeUserSessions,
  onDeleteUser,
  customTarget,
  onSetCustomTarget,
  customDelta,
  onSetCustomDelta,
  customNote,
  onSetCustomNote,
  customDeltaValid,
  resetTarget,
  onSetResetTarget,
  resetPass,
  onSetResetPass,
  resetPassValid,
  onSubmitResetPassword,
}: AdminUsersSectionProps) {
  const [detailTarget, setDetailTarget] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<OpsUser | null>(null);
  const [deleteConfirmInput, setDeleteConfirmInput] = useState("");
  const detailUser = detailTarget ? users.find((u) => u.username === detailTarget) ?? null : null;
  return (
    <section className="admin-surface space-y-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Coins size={16} /> Quản lý Tài khoản, Gói & Nạp Lượt
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="soft"
            onClick={onSeedDemoAccounts}
            disabled={busy || !allowDemoSeed}
            title={!allowDemoSeed ? "Bật tùy chọn 'Cho phép khởi tạo bộ tài khoản mẫu' trong mục Cấu hình để sử dụng." : undefined}
          >
            <Crown size={14} /> Tạo bộ tài khoản mẫu
          </button>
          <div className="relative flex items-center">
            <Search size={14} className="pointer-events-none absolute left-2.5 text-[var(--sub)]" />
            <input
              type="search"
              className="field w-56 pl-8"
              placeholder="Tìm tài khoản hoặc email…"
              value={searchQ}
              onChange={(e) => onSearchChange(e.target.value)}
            />
          </div>
        </div>
      </div>

      <form noValidate onSubmit={onCreateUser} className="grid gap-2 rounded-lg border border-[var(--line)] p-3 md:grid-cols-12">
        <input
          type="text"
          required
          minLength={3}
          maxLength={32}
          pattern="[a-zA-Z0-9_.\-]{3,32}"
          className="field md:col-span-3"
          placeholder="Tên tài khoản (3–32 ký tự)"
          value={newUsername}
          onChange={(e) => onNewUsernameChange(e.target.value)}
        />
        <input
          type="password"
          required
          minLength={6}
          maxLength={128}
          className="field md:col-span-3"
          placeholder="Mật khẩu (>=6 ký tự)"
          value={newPassword}
          onChange={(e) => onNewPasswordChange(e.target.value)}
        />
        <input
          type="number"
          min={0}
          max={10000}
          step={1}
          className="field compact-num-input md:col-span-2"
          placeholder="Số lượt nạp đầu"
          value={Number.isNaN(newCredits) ? "" : newCredits}
          onChange={(e) => onNewCreditsChange(e.target.value === "" ? Number.NaN : Number(e.target.value))}
        />
        <input
          type="text"
          maxLength={120}
          className="field md:col-span-2"
          placeholder="Ghi chú"
          value={newNote}
          onChange={(e) => onNewNoteChange(e.target.value)}
        />
        <button type="submit" className="primary md:col-span-2" disabled={!canCreateUser}>
          <UserPlus size={14} /> Tạo & Nạp
        </button>
      </form>
      {createInlineError && (
        <p className="text-xs tone-burgundy" role="status">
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
                <td className="py-2 pr-3">
                  <div className="flex flex-wrap items-center gap-1.5 font-medium">
                    <span>{u.username}</span>
                    <span
                      className={
                        u.auth_provider === "google"
                          ? "tone-navy text-[11px]"
                          : "text-[11px] font-medium text-[var(--sub)]"
                      }
                    >
                      · {u.auth_provider === "google" ? "Google" : "Nội bộ"}
                    </span>
                  </div>
                  {u.email && <div className="mt-0.5 text-[11px] opacity-75">{u.email}</div>}
                </td>
                <td className="py-2 pr-3">
                  <div className="flex flex-wrap items-center gap-1">
                    <select
                      aria-label={`Đổi gói cho ${u.username}`}
                      className="field w-auto py-1 text-xs font-semibold"
                      value={u.plan ?? "FREE"}
                      disabled={busy}
                      onChange={(e) => onChangeUserPlan(u.username, e.target.value as PlanId)}
                    >
                      <option value="FREE">FREE</option>
                      <option value="PLUS">PLUS</option>
                      <option value="PRO">PRO</option>
                    </select>
                    {canManageRoles && (
                      <select
                        aria-label={`Đổi vai trò cho ${u.username}`}
                        className="field w-auto py-1 text-xs"
                        value={u.role ?? "student"}
                        disabled={busy}
                        onChange={(e) => onChangeUserRole(u.username, e.target.value as RoleId)}
                      >
                        <option value="student">Học viên</option>
                        <option value="reviewer">Giảng viên đánh giá</option>
                        <option value="team_member">Thành viên nhóm</option>
                        <option value="super_admin">Quản trị viên</option>
                      </select>
                    )}
                  </div>
                </td>
                <td className="py-2 pr-3 font-semibold">{u.credits} lượt</td>
                <td className="py-2 pr-3">{u.total_used}</td>
                <td className="py-2 pr-3">{u.locked ? "Đã khóa" : "Hoạt động"}</td>
                <td className="flex flex-wrap items-center gap-1.5 py-2">
                  <button type="button" className="soft" onClick={() => onQuickTopup(u.username, 5, "Nạp nhanh +5")} disabled={busy}>
                    +5
                  </button>
                  <button type="button" className="soft" onClick={() => onQuickTopup(u.username, 20, "Nạp nhanh +20")} disabled={busy}>
                    +20
                  </button>
                  <button type="button" className="soft" onClick={() => onQuickTopup(u.username, 50, "Nạp nhanh +50")} disabled={busy}>
                    +50
                  </button>
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => {
                      onSetCustomTarget(customTarget === u.username ? null : u.username);
                      onSetCustomDelta(10);
                    }}
                  >
                    Tùy chỉnh
                  </button>
                  <button type="button" className="quiet" onClick={() => onToggleLock(u)} disabled={busy}>
                    {u.locked ? <Unlock size={13} /> : <Lock size={13} />} {u.locked ? "Mở" : "Khóa"}
                  </button>
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => {
                      onSetResetTarget(resetTarget === u.username ? null : u.username);
                      onSetResetPass("");
                      onSetCustomTarget(null);
                    }}
                    disabled={busy}
                  >
                    Đổi MK
                  </button>
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => setDetailTarget(detailTarget === u.username ? null : u.username)}
                    disabled={busy}
                  >
                    <Eye size={13} /> Chi tiết
                  </button>
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => onRevokeUserSessions(u.username)}
                    disabled={busy}
                    title="Đăng xuất tài khoản này khỏi mọi trình duyệt"
                  >
                    <LogOut size={13} /> Thu hồi phiên
                  </button>
                  <button
                    type="button"
                    className="quiet tone-burgundy"
                    onClick={() => {
                      setDeleteTarget(u);
                      setDeleteConfirmInput("");
                    }}
                    disabled={
                      busy ||
                      (Boolean(currentActorUsername) &&
                        u.username.toLowerCase() === currentActorUsername!.toLowerCase())
                    }
                    title={
                      currentActorUsername && u.username.toLowerCase() === currentActorUsername.toLowerCase()
                        ? "Không thể tự xóa tài khoản đang đăng nhập"
                        : "Xóa vĩnh viễn tài khoản"
                    }
                  >
                    <Trash2 size={13} /> Xóa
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
              min={-10000}
              max={10000}
              step={1}
              className="field w-28"
              value={Number.isNaN(customDelta) ? "" : customDelta}
              onChange={(e) => onSetCustomDelta(e.target.value === "" ? Number.NaN : Number(e.target.value))}
            />
            <input
              type="text"
              maxLength={120}
              className="field flex-1"
              placeholder="Ghi chú giao dịch"
              value={customNote}
              onChange={(e) => onSetCustomNote(e.target.value)}
            />
            <button
              type="button"
              className="primary"
              onClick={() => onQuickTopup(customTarget, customDelta, customNote)}
              disabled={busy || !customDeltaValid}
            >
              Xác nhận
            </button>
            <button type="button" className="quiet" onClick={() => onSetCustomTarget(null)}>
              Hủy
            </button>
          </div>
          {!customDeltaValid && (
            <p className="text-xs tone-burgundy">Nhập số lượt khác 0 (dương để nạp, âm để trừ).</p>
          )}
        </div>
      )}
      {resetTarget && (
        <form onSubmit={onSubmitResetPassword} className="space-y-1.5 rounded border p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span>
              Đặt mật khẩu mới cho <strong>{resetTarget}</strong>:
            </span>
            <input
              type="password"
              required
              minLength={6}
              maxLength={128}
              className="field flex-1"
              placeholder="Nhập mật khẩu mới (tối thiểu 6 ký tự)"
              value={resetPass}
              onChange={(e) => onSetResetPass(e.target.value)}
            />
            <button type="submit" className="primary" disabled={busy || !resetPassValid}>
              Lưu mật khẩu
            </button>
            <button
              type="button"
              className="quiet"
              onClick={() => {
                onSetResetTarget(null);
                onSetResetPass("");
              }}
            >
              Hủy
            </button>
          </div>
          {resetPass.length > 0 && !resetPassValid && (
            <p className="text-xs tone-burgundy">Mật khẩu mới phải dài từ 6 đến 128 ký tự.</p>
          )}
        </form>
      )}
      {detailUser && (
        <div className="space-y-2 rounded border p-3 text-xs">
          <div className="flex items-center justify-between">
            <strong className="text-sm">Chi tiết tài khoản: {detailUser.username}</strong>
            <button type="button" className="quiet small" onClick={() => setDetailTarget(null)}>
              Đóng
            </button>
          </div>
          <div className="grid gap-2 md:grid-cols-4">
            <div>Tạo lúc: <strong>{detailUser.created_at ?? "—"}</strong></div>
            <div>Hoạt động cuối: <strong>{detailUser.last_active_at ?? "—"}</strong></div>
            <div>Hết hạn gói: <strong>{detailUser.plan_expires_iso ?? "Không giới hạn"}</strong></div>
            <div>Tổng lượt đã dùng: <strong>{detailUser.total_used}</strong></div>
            <div>
              Nguồn xác thực:{" "}
              <span
                className={
                  detailUser.auth_provider === "google"
                    ? "tone-navy text-[11px]"
                    : "text-[11px] font-medium text-[var(--sub)]"
                }
              >
                {detailUser.auth_provider === "google" ? "Google" : "Nội bộ"}
              </span>
            </div>
            <div className="md:col-span-3">
              Email: <strong>{detailUser.email ?? "—"}</strong>
            </div>
          </div>
          {Array.isArray(detailUser.transactions) && detailUser.transactions.length > 0 && (
            <div className="max-h-36 space-y-1 overflow-y-auto border-t pt-2">
              <div className="font-semibold">Giao dịch gần nhất:</div>
              {detailUser.transactions.slice().reverse().slice(0, 8).map((t, idx) => (
                <div key={idx} className="flex justify-between gap-2 opacity-90">
                  <span>{t.ts} · {t.note}</span>
                  <span>{t.delta >= 0 ? `+${t.delta}` : t.delta} (còn {t.balance_after})</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {deleteTarget && (
        <div className="space-y-2 rounded-lg border border-[var(--line)] bg-[var(--rail)] p-3 text-sm" role="alertdialog" aria-label="Xác nhận xóa tài khoản">
          <p className="tone-burgundy font-medium">
            Xóa vĩnh viễn tài khoản <strong>{deleteTarget.username}</strong> (Gói{" "}
            <strong>{deleteTarget.plan ?? "FREE"}</strong>, còn <strong>{deleteTarget.credits} lượt</strong>)?
            Thao tác này không thể hoàn tác.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              maxLength={32}
              className="field flex-1"
              placeholder={`Nhập chính xác "${deleteTarget.username}" để xác nhận`}
              value={deleteConfirmInput}
              onChange={(e) => setDeleteConfirmInput(e.target.value)}
            />
            <button
              type="button"
              className="danger"
              disabled={busy || deleteConfirmInput.trim().toLowerCase() !== deleteTarget.username.toLowerCase()}
              onClick={async () => {
                await onDeleteUser(deleteTarget.username);
                setDeleteTarget(null);
                setDeleteConfirmInput("");
              }}
            >
              Xác nhận xóa tài khoản
            </button>
            <button
              type="button"
              className="quiet"
              onClick={() => {
                setDeleteTarget(null);
                setDeleteConfirmInput("");
              }}
            >
              Hủy
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
