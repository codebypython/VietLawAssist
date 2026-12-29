import { useEffect, useState } from "react";
import { CheckCircle2, Coins, Eye, EyeOff, LogIn, UserPlus } from "lucide-react";
import { opsApi, type OpsUser } from "@/api/ops";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { evaluatePasswordStrength } from "@/lib/passwordStrength";

function validateUsername(raw: string): string {
  const val = raw.trim();
  if (!val) return "Vui lòng nhập tên tài khoản.";
  if (/\s/.test(val)) return "Tên tài khoản không được chứa khoảng trắng.";
  if (/[^a-zA-Z0-9_.-]/.test(val)) return "Chỉ được dùng chữ không dấu, số và '.', '_', '-'.";
  if (val.length < 3 || val.length > 32) return "Tên tài khoản phải dài từ 3 đến 32 ký tự.";
  return "";
}

function validatePassword(raw: string): string {
  if (!raw) return "Vui lòng nhập mật khẩu.";
  if (!raw.trim()) return "Mật khẩu không được chỉ gồm khoảng trắng.";
  if (raw.length < 6 || raw.length > 128) return "Mật khẩu phải dài từ 6 đến 128 ký tự.";
  return "";
}

export default function AuthWalletModal({
  open,
  onOpenChange,
  allowSelfRegister,
  googleOAuthEnabled = false,
  initialError = "",
  signupBonusCredits,
  onAuthenticated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  allowSelfRegister: boolean;
  googleOAuthEnabled?: boolean;
  initialError?: string;
  signupBonusCredits: number;
  onAuthenticated: (user: OpsUser, action: "login" | "register") => void;
}) {
  const [tab, setTab] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [touched, setTouched] = useState({ username: false, password: false, confirm: false });
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) {
      setError("");
      setFailedKey(null);
      setTouched({ username: false, password: false, confirm: false });
    } else if (initialError) {
      setError(initialError);
    }
  }, [open, initialError]);

  const usernameError = validateUsername(username);
  const passwordError = validatePassword(password);
  const confirmError =
    tab === "register"
      ? !confirmPassword
        ? "Vui lòng nhập lại mật khẩu."
        : confirmPassword !== password
          ? "Mật khẩu nhập lại chưa khớp."
          : ""
      : "";

  const isFormValid = !usernameError && !passwordError && !confirmError;
  const currentKey = `${tab}|${username.trim().toLowerCase()}|${password}|${tab === "register" ? confirmPassword : ""}`;
  const isSameFailedPayload = failedKey !== null && failedKey === currentKey;
  const canSubmit = !busy && isFormValid && !isSameFailedPayload;

  function switchTab(next: "login" | "register") {
    setTab(next);
    setError("");
    setFailedKey(null);
    setTouched({ username: false, password: false, confirm: false });
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTouched({ username: true, password: true, confirm: tab === "register" });
    if (!canSubmit) return;
    const uname = username.trim();
    setError("");
    setBusy(true);
    try {
      const res =
        tab === "register"
          ? await opsApi.register(uname, password)
          : await opsApi.login(uname, password);
      onAuthenticated(res.user, tab);
      onOpenChange(false);
      setPassword("");
      setConfirmPassword("");
      setFailedKey(null);
    } catch (err) {
      setFailedKey(currentKey);
      setError(err instanceof Error ? err.message : "Không thể xác thực tài khoản.");
    } finally {
      setBusy(false);
    }
  }

  const showUserErr = (touched.username || username.length > 0) && Boolean(usernameError);
  const showPassErr = (touched.password || password.length > 0) && Boolean(passwordError);
  const showConfirmErr = tab === "register" && (touched.confirm || confirmPassword.length > 0) && Boolean(confirmError);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md p-6">
        <DialogTitle className="flex items-center gap-2 text-lg font-semibold">
          <Coins size={18} />
          {tab === "login" ? "Đăng nhập tài khoản VietLaw" : "Đăng ký tài khoản mới"}
        </DialogTitle>
        <DialogDescription className="mt-1 text-sm opacity-80">
          {tab === "register"
            ? `Tạo tài khoản nhanh để nhận ngay ${signupBonusCredits} lượt hỏi AI miễn phí.`
            : "Đăng nhập để tiếp tục gửi câu hỏi và theo dõi ví lượt hỏi của bạn."}
        </DialogDescription>

        {allowSelfRegister ? (
          <div className="mt-4 flex gap-2">
            <button
              type="button"
              className={tab === "login" ? "primary flex-1" : "soft flex-1"}
              onClick={() => switchTab("login")}
            >
              <LogIn size={14} /> Đăng nhập
            </button>
            <button
              type="button"
              className={tab === "register" ? "primary flex-1" : "soft flex-1"}
              onClick={() => switchTab("register")}
            >
              <UserPlus size={14} /> Đăng ký (+{signupBonusCredits} lượt)
            </button>
          </div>
        ) : (
          <p className="sub mt-3 text-xs">
            Quản trị viên đang tắt tự đăng ký. Vui lòng đăng nhập bằng tài khoản đã được cấp.
          </p>
        )}

        {googleOAuthEnabled && (
          <div className="mt-4 space-y-3">
            <a
              href="/api/v1/auth/google/login"
              className="inline-flex w-full items-center justify-center gap-2 rounded-md border border-[var(--line)] bg-[var(--paper)] px-3 py-2 text-sm font-medium text-[var(--ink)] no-underline transition-opacity hover:opacity-90"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
                <path
                  fill="#4285F4"
                  d="M23.49 12.27c0-.79-.07-1.54-.2-2.27H12v4.3h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.87c2.26-2.08 3.56-5.15 3.56-8.65Z"
                />
                <path
                  fill="#34A853"
                  d="M12 24c3.24 0 5.96-1.07 7.95-2.91l-3.87-3c-1.07.72-2.44 1.15-4.08 1.15-3.14 0-5.8-2.12-6.75-4.97H1.25v3.09A12 12 0 0 0 12 24Z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.25 14.27a7.2 7.2 0 0 1 0-4.54V6.64H1.25a12 12 0 0 0 0 10.72l4-3.09Z"
                />
                <path
                  fill="#EA4335"
                  d="M12 4.76c1.76 0 3.34.61 4.58 1.8l3.43-3.43C17.95 1.19 15.23 0 12 0 7.31 0 3.25 2.69 1.25 6.64l4 3.09c.95-2.85 3.61-4.97 6.75-4.97Z"
                />
              </svg>
              <span>Tiếp tục với Google</span>
            </a>
            <div className="flex items-center gap-2 text-[11px] opacity-65">
              <span className="h-px flex-1 bg-[var(--line)]" />
              <span>hoặc dùng tài khoản nội bộ</span>
              <span className="h-px flex-1 bg-[var(--line)]" />
            </div>
          </div>
        )}

        <form noValidate onSubmit={submit} className="mt-4 flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span>Tên tài khoản</span>
            <input
              type="text"
              required
              minLength={3}
              maxLength={32}
              pattern="[a-zA-Z0-9_.\-]{3,32}"
              autoComplete="username"
              aria-invalid={showUserErr}
              className="field focus:outline-none"
              placeholder="Nhập tên tài khoản (3–32 ký tự)"
              value={username}
              onBlur={() => setTouched((t) => ({ ...t, username: true }))}
              onChange={(e) => {
                setUsername(e.target.value);
                setError("");
              }}
            />
            {showUserErr ? (
              <span className="text-xs tone-burgundy" role="status">
                {usernameError}
              </span>
            ) : tab === "register" && username.length > 0 && !usernameError ? (
              <span className="inline-flex items-center gap-1 text-xs tone-emerald">
                <CheckCircle2 size={12} /> Tên tài khoản hợp lệ
              </span>
            ) : tab === "register" ? (
              <span className="sub text-xs">Dài 3–32 ký tự, chỉ dùng chữ không dấu, số và '.', '_', '-'.</span>
            ) : null}
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>Mật khẩu</span>
            <div className="relative flex items-center">
              <input
                type={showPassword ? "text" : "password"}
                required
                minLength={6}
                maxLength={128}
                autoComplete={tab === "register" ? "new-password" : "current-password"}
                aria-invalid={showPassErr}
                className="field w-full pr-10 focus:outline-none"
                placeholder="Nhập mật khẩu (tối thiểu 6 ký tự)"
                value={password}
                onBlur={() => setTouched((t) => ({ ...t, password: true }))}
                onChange={(e) => {
                  setPassword(e.target.value);
                  setError("");
                }}
              />
              <button
                type="button"
                className="icon absolute right-1"
                aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
                onClick={() => setShowPassword((v) => !v)}
              >
                {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
            {showPassErr && (
              <span className="text-xs tone-burgundy" role="status">
                {passwordError}
              </span>
            )}
            {tab === "register" && password.length > 0 && (() => {
              const st = evaluatePasswordStrength(password);
              const barColor =
                st.level === "strong"
                  ? "bg-[var(--tone-emerald)]"
                  : st.level === "medium"
                    ? "bg-[var(--tone-bronze)]"
                    : "bg-[var(--tone-burgundy)]";
              const pct = Math.max(15, (st.score / 4) * 100);
              return (
                <div className="mt-1 space-y-1 text-[11px]" aria-live="polite">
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
          </label>
          {tab === "register" && (
            <label className="flex flex-col gap-1 text-sm">
              <span>Nhập lại mật khẩu</span>
              <input
                type={showPassword ? "text" : "password"}
                required
                minLength={6}
                maxLength={128}
                autoComplete="new-password"
                aria-invalid={showConfirmErr}
                className="field focus:outline-none"
                placeholder="Xác nhận lại mật khẩu"
                value={confirmPassword}
                onBlur={() => setTouched((t) => ({ ...t, confirm: true }))}
                onChange={(e) => {
                  setConfirmPassword(e.target.value);
                  setError("");
                }}
              />
              {showConfirmErr ? (
                <span className="text-xs tone-burgundy" role="status">
                  {confirmError}
                </span>
              ) : confirmPassword.length > 0 && !confirmError ? (
                <span className="inline-flex items-center gap-1 text-xs tone-emerald">
                  <CheckCircle2 size={12} /> Khớp mật khẩu
                </span>
              ) : null}
            </label>
          )}
          {error && (
            <p className="rounded-md border-0 bg-[#7F1D1D] px-3 py-2 text-sm text-white" role="alert">
              {error}
            </p>
          )}
          <div className="mt-1 flex justify-end gap-2">
            <button type="button" className="quiet" onClick={() => onOpenChange(false)}>
              Đóng
            </button>
            <button type="submit" className="primary" disabled={!canSubmit}>
              {busy
                ? "Đang xử lý…"
                : tab === "register"
                  ? `Tạo tài khoản (+${signupBonusCredits} lượt)`
                  : "Đăng nhập"}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
