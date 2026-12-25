import { useState, type FormEvent } from "react";
import { KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { opsApi, type OpsUser } from "@/api/ops";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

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

  const role = user?.role ?? "student";
  const hasPortalRole = role === "reviewer" || role === "team_member" || role === "super_admin";

  async function handleChangePassword(e: FormEvent) {
    e.preventDefault();
    setError("");
    setNotice("");
    if (!currentPassword) {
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
      const res = await opsApi.changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setNotice("Đã đổi mật khẩu và thu hồi toàn bộ phiên đăng nhập trên các thiết bị khác.");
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
      <DialogContent className="max-w-md space-y-4">
        <div className="space-y-1">
          <DialogTitle className="flex items-center gap-2 text-base font-semibold">
            <ShieldCheck size={18} /> Bảo mật tài khoản ({user?.username})
          </DialogTitle>
          <DialogDescription className="text-xs">
            Vai trò: <strong>{role}</strong> · Gói: <strong>{user?.plan ?? "FREE"}</strong>
          </DialogDescription>
        </div>

        {hasPortalRole && (
          <div className="flex items-center justify-between rounded-lg border border-white/15 bg-black/15 px-3 py-2 text-xs">
            <span>Tài khoản của bạn có quyền truy cập Cổng Quản trị / Nghiên cứu.</span>
            <button
              type="button"
              className="soft small"
              onClick={() => {
                onClose();
                onOpenPortal();
              }}
            >
              Mở /quan-tri-vl
            </button>
          </div>
        )}

        <form onSubmit={(e) => void handleChangePassword(e)} className="space-y-2.5 text-sm">
          <div className="flex items-center gap-1.5 font-medium">
            <KeyRound size={14} /> Đổi mật khẩu
          </div>
          <input
            type="password"
            className="field"
            placeholder="Mật khẩu hiện tại"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
          />
          <input
            type="password"
            className="field"
            placeholder="Mật khẩu mới (tối thiểu 6 ký tự)"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
          <input
            type="password"
            className="field"
            placeholder="Nhập lại mật khẩu mới"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
          />
          {error && (
            <p className="caution text-xs" role="alert">
              {error}
            </p>
          )}
          {notice && (
            <p className="text-xs text-emerald-400" role="status">
              {notice}
            </p>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <button
              type="button"
              className="soft small inline-flex items-center gap-1"
              disabled={busy}
              onClick={() => void handleLogoutAll()}
            >
              <LogOut size={13} /> Đăng xuất mọi thiết bị
            </button>
            <button type="submit" className="primary small" disabled={busy}>
              {busy ? "Đang lưu…" : "Cập nhật mật khẩu"}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
