import type { FormEvent } from "react";
import { ArrowLeft, ShieldCheck } from "lucide-react";

interface AdminLoginViewProps {
  onBack: () => void;
  password: string;
  onPasswordChange: (value: string) => void;
  authError: string;
  busy: boolean;
  failedAdminPass: string | null;
  onSubmit: (e: FormEvent) => void;
}

export function AdminLoginView({
  onBack,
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
          <ShieldCheck size={20} /> Quản trị hệ thống VietLaw
        </h1>
        <p className="sub mt-1">Nhập mật khẩu quản trị để điều khiển hệ thống, cấu hình và ví người dùng.</p>
        <form noValidate onSubmit={onSubmit} className="mt-4 flex flex-col gap-3">
          <input
            type="password"
            autoFocus
            className="field"
            placeholder="Mật khẩu quản trị…"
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
            disabled={busy || !password.trim() || failedAdminPass === password}
          >
            {busy ? "Đang xác thực…" : "Mở bảng điều khiển"}
          </button>
        </form>
      </section>
    </main>
  );
}
