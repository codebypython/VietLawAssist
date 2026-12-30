import { useState, type FormEvent } from "react";
import { KeyRound, LogOut, ShieldCheck, UserCircle } from "lucide-react";
import { opsApi, type OpsUser } from "@/api/ops";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { planLabel, roleLabel } from "@/lib/displayLabels";
import { evaluatePasswordStrength } from "@/lib/passwordStrength";

interface AccountSecurityModalProps {
  open: boolean;
  user: OpsUser | null;
  onClose: () => void;
  onPasswordChanged: (user: OpsUser) => void;
  onLoggedOutAll: () => void;
  onOpenPortal: () => void;
}

export default function AccountSecurityModal({
  open,
  user,
  onClose,
  onPasswordChanged,
  onLoggedOutAll,
  onOpenPortal,
}: AccountSecurityModalProps) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmLogoutAll, setConfirmLogoutAll] = useState(false);

  const role = user?.role ?? "student";
  const hasPortalRole = role === "reviewer" || role === "team_member" || role === "super_admin";
  const hasLocalPassword = user?.has_password !== false;
  const isGoogleUser = user?.auth_provider === "google";
  const expiresText = user?.plan_expires_iso
    ? user.plan_expires_iso.slice(0, 10).split("-").reverse().join("/")
    : null;

  async function handleChangePassword(e: FormEvent) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (hasLocalPassword && !currentPassword) {
      setError("Vui lòng nhập mật khẩu hiện tại.");
      return;
    }
    if (newPassword.length < 6) {
      setError("Mật khẩu mới phải có ít nhất 6 ký tự.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Mật khẩu nhập lại không khớp.");
      return;
    }
    setBusy(true);
    try {
      const res = await opsApi.changePassword(hasLocalPassword ? currentPassword : null, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setNotice(
        hasLocalPassword
          ? "Đã đổi mật khẩu và thu hồi toàn bộ phiên đăng nhập trên các thiết bị khác."
          : "Đã thiết lập mật khẩu nội bộ và thu hồi các phiên đăng nhập cũ.",
      );
      onPasswordChanged(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể đổi mật khẩu.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLogoutAll() {
    setBusy(true);
    setError("");
    try {
      await opsApi.logoutAll();
      onLoggedOutAll();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lỗi đăng xuất mọi thiết bị.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-lg space-y-4">
        <div className="space-y-1">
          <DialogTitle className="flex items-center gap-2 text-base font-semibold">
            <UserCircle size={18} /> Tài khoản của tôi
          </DialogTitle>
          <DialogDescription className="text-xs">
            Quản lý thông tin tài khoản, gói dịch vụ và bảo mật đăng nhập.
          </DialogDescription>
        </div>

        <div className="admin-inset border-0 grid grid-cols-2 gap-x-4 gap-y-2.5 p-3.5 text-xs">
          <div>
            <div className="opacity-70">Tên tài khoản</div>
            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 font-semibold">
              <span>{user?.username ?? "—"}</span>
              <span
                className={
                  isGoogleUser
                    ? "tone-navy text-[11px]"
                    : "text-[11px] font-medium text-[var(--sub)]"
                }
              >
                · {isGoogleUser ? "Google" : "Nội bộ"}
              </span>
            </div>
            {user?.email && <div className="mt-0.5 truncate text-[11px] opacity-75">{user.email}</div>}
          </div>
          <div>
            <div className="opacity-70">Vai trò</div>
            <div className="mt-0.5 font-semibold">{roleLabel(role)}</div>
          </div>
          <div>
            <div className="opacity-70">Gói dịch vụ</div>
            <div className="mt-0.5 font-semibold">{planLabel(user?.plan)}</div>
            {expiresText && (
              <div className="mt-0.5 text-[11px] text-[var(--sub)]">Hiệu lực đến {expiresText}</div>
            )}
          </div>
          <div>
            <div className="opacity-70">Số dư hiện tại</div>
            <div className="mt-0.5 font-semibold">{user?.credits ?? 0} lượt hỏi</div>
          </div>
          <div className="col-span-2 border-t border-[var(--line)] pt-2">
            <div className="flex items-center gap-1.5 font-medium tone-emerald">
              <ShieldCheck size={13} /> Trạng thái phiên: Đang hoạt động
            </div>
            <p className="mt-0.5 opacity-75">
              Khi phiên đăng nhập trên trình duyệt hết hạn, hãy đăng nhập lại để khôi phục quyền truy cập và ví lượt.
            </p>
          </div>
        </div>

        {hasPortalRole && (
          <div className="flex items-center justify-between gap-3 border-y border-[var(--line)] py-3 text-xs">
            <span>Tài khoản của bạn có quyền truy cập Trang Quản trị &amp; Nghiên cứu.</span>
            <button
              type="button"
              className="inline-flex shrink-0 items-center rounded-lg border border-[var(--blue)] bg-[var(--paper)] px-3 py-1.5 text-xs font-semibold text-[var(--blue)] transition-colors hover:bg-[var(--soft)]"
              onClick={() => {
                onClose();
                onOpenPortal();
              }}
            >
              Mở trang quản trị
            </button>
          </div>
        )}

        <form onSubmit={(e) => void handleChangePassword(e)} className="space-y-2.5 text-sm">
          <div className="flex items-center gap-1.5 font-medium">
            <KeyRound size={14} /> {hasLocalPassword ? "Đổi mật khẩu" : "Thiết lập mật khẩu nội bộ"}
          </div>
          {!hasLocalPassword && (
            <p className="text-xs opacity-75">
              Tài khoản Google này chưa có mật khẩu nội bộ. Bạn có thể đặt thêm mật khẩu nếu muốn đăng nhập bằng tên tài khoản (không bắt buộc).
            </p>
          )}
          {hasLocalPassword && (
            <input
              type="password"
              className="field"
              placeholder="Mật khẩu hiện tại"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          )}
          <input
            type="password"
            className="field"
            placeholder="Mật khẩu mới (tối thiểu 6 ký tự)"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
          {newPassword.length > 0 && (() => {
            const st = evaluatePasswordStrength(newPassword);
            const barColor =
              st.level === "strong"
                ? "bg-[var(--tone-emerald)]"
                : st.level === "medium"
                  ? "bg-[var(--tone-bronze)]"
                  : "bg-[var(--tone-burgundy)]";
            const pct = Math.max(15, (st.score / 4) * 100);
            return (
              <div className="space-y-1 text-[11px]" aria-live="polite">
                <div className="flex items-center justify-between opacity-85">
                  <span>Độ mạnh mật khẩu (tham khảo)</span>
                  <span className="font-medium">{st.label}</span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--line)]">
                  <div className={`h-full transition-all ${barColor}`} style={{ width: `${pct}%` }} />
                </div>
                {st.hints[0] && <p className="opacity-70">{st.hints[0]}</p>}
              </div>
            );
          })()}
          <input
            type="password"
            className="field"
            placeholder="Nhập lại mật khẩu mới"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
          />
          {error && (
            <p className="rounded-md border-0 bg-[#7F1D1D] px-3 py-2 text-xs text-white" role="alert">
              {error}
            </p>
          )}
          {notice && (
            <p className="text-xs font-medium tone-emerald" role="status">
              {notice}
            </p>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            {!confirmLogoutAll ? (
              <button
                type="button"
                className="soft small inline-flex items-center gap-1"
                disabled={busy}
                onClick={() => setConfirmLogoutAll(true)}
              >
                <LogOut size={13} /> Đăng xuất mọi thiết bị
              </button>
            ) : (
              <div className="flex items-center gap-1.5 text-xs">
                <span className="opacity-85">Thu hồi mọi phiên?</span>
                <button
                  type="button"
                  className="primary small"
                  disabled={busy}
                  onClick={() => {
                    setConfirmLogoutAll(false);
                    void handleLogoutAll();
                  }}
                >
                  Xác nhận
                </button>
                <button
                  type="button"
                  className="quiet small"
                  disabled={busy}
                  onClick={() => setConfirmLogoutAll(false)}
                >
                  Hủy
                </button>
              </div>
            )}
            <button type="submit" className="primary small" disabled={busy}>
              {busy ? "Đang lưu…" : "Cập nhật mật khẩu"}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
