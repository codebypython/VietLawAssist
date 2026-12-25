import type { FormEvent } from "react";
import { Coins, Crown, Lock, Search, Unlock, UserPlus } from "lucide-react";
import type { OpsUser, PlanId, RoleId } from "@/api/ops";

interface AdminUsersSectionProps {
  users: OpsUser[];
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
  return (
    <section className="callout space-y-4 p-4">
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
            title={!allowDemoSeed ? "Bật tùy chọn 'Cho phép tạo bộ tài khoản Demo Hội đồng' trong mục Cấu hình để sử dụng." : undefined}
          >
            <Crown size={14} /> Tạo bộ Demo Hội đồng
          </button>
          <Search size={14} />
          <input
            type="search"
            className="field w-48"
            placeholder="Tìm tên tài khoản…"
            value={searchQ}
            onChange={(e) => onSearchChange(e.target.value)}
          />
        </div>
      </div>

      <form noValidate onSubmit={onCreateUser} className="grid gap-2 rounded border p-3 md:grid-cols-5">
        <input
          type="text"
          maxLength={32}
          className="field"
          placeholder="Tên tài khoản mới (3-32 ký tự)"
          value={newUsername}
          onChange={(e) => onNewUsernameChange(e.target.value)}
        />
        <input
          type="password"
          maxLength={128}
          className="field"
          placeholder="Mật khẩu (>=6 ký tự)"
          value={newPassword}
          onChange={(e) => onNewPasswordChange(e.target.value)}
        />
        <input
          type="number"
          min={0}
          className="field"
          placeholder="Số lượt nạp đầu"
          value={newCredits}
          onChange={(e) => onNewCreditsChange(Number(e.target.value))}
        />
        <input
          type="text"
          className="field"
          placeholder="Ghi chú"
          value={newNote}
          onChange={(e) => onNewNoteChange(e.target.value)}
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
              onChange={(e) => onSetCustomDelta(Number(e.target.value))}
            />
            <input
              type="text"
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
            <p className="text-xs text-red-400">Nhập số lượt khác 0 (dương để nạp, âm để trừ).</p>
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
            <p className="text-xs text-red-400">Mật khẩu mới phải dài từ 6 đến 128 ký tự.</p>
          )}
        </form>
      )}
    </section>
  );
}
