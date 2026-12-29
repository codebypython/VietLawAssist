import type { FormEvent } from "react";
import { ArrowLeft, ShieldCheck } from "lucide-react";

interface AdminLoginViewProps {
  onBack: () => void;
  username: string;
  onUsernameChange: (value: string) => void;
  password: string;
  onPasswordChange: (value: string) => void;
  authError: string;
  busy: boolean;
  failedAdminPass: string | null;
  onSubmit: (e: FormEvent) => void;
}

export function AdminLoginView({
  onBack,
  username,
  onUsernameChange,
  password,
  onPasswordChange,
  authError,
  busy,
  failedAdminPass,
  onSubmit,
}: AdminLoginViewProps) {
  return (
    <main className="mx-auto max-w-md p-6">
      <button type="button" className="quiet mb-4" onClick={onBack}>
        <ArrowLeft size={16} /> Về trang giải đề
      </button>
      <section className="callout p-6">
        <h1 className="flex items-center gap-2 text-lg font-semibold">
          <ShieldCheck size={20} /> Quản trị & Nghiên cứu VietLaw
        </h1>
        <p className="sub mt-1">
          Đăng nhập bằng tài khoản được phân quyền (Quản trị viên, Thành viên nhóm hoặc Giảng viên đánh giá), hoặc để trống tên tài khoản nếu dùng mật khẩu quản trị hệ thống.
        </p>
        <form noValidate onSubmit={onSubmit} className="mt-4 flex flex-col gap-3">
          <input
            type="text"
            minLength={3}
            maxLength={32}
            pattern="[a-zA-Z0-9_.\-]{3,32}"
            className="field"
            placeholder="Tên tài khoản quản trị (tùy chọn)…"
            value={username}
            onChange={(e) => onUsernameChange(e.target.value)}
          />
          <input
            type="password"
            required
            minLength={1}
            maxLength={256}
            autoFocus
            className="field"
            placeholder="Mật khẩu…"
            value={password}
            onChange={(e) => onPasswordChange(e.target.value)}
          />
          {authError && (
            <p className="caution text-sm" role="alert">
              {authError}
            </p>
          )}
          <button
            type="submit"
            className="primary"
            disabled={busy || !password.trim() || failedAdminPass === `${username}|${password}`}
          >
            {busy ? "Đang xác thực…" : "Mở bảng điều khiển"}
          </button>
        </form>
      </section>
    </main>
  );
}
