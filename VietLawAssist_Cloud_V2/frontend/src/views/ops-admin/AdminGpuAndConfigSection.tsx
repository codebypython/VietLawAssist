import type { Dispatch, SetStateAction } from "react";
import { Activity, Flame, PauseCircle, PlayCircle, Sparkles, Zap } from "lucide-react";
import type { EmailSmtpDiagnostics, GoogleOAuthDiagnostics, GpuStatus, OpsConfig } from "@/api/ops";
import {
  CONFIG_FIELD_RULES,
  type ConfigValidationResult,
  type NumericConfigKey,
} from "./AdminConfigRules";
import { formatCountdown, workerStateLabel } from "./AdminHelpers";

interface AdminGpuAndConfigSectionProps {
  gpu?: GpuStatus;
  googleOAuthStatus?: GoogleOAuthDiagnostics;
  emailSmtpStatus?: EmailSmtpDiagnostics;
  cfgDraft: Partial<OpsConfig>;
  setCfgDraft: Dispatch<SetStateAction<Partial<OpsConfig>>>;
  demoMins: number;
  onDemoMinsChange: (mins: number) => void;
  countdown: number;
  busy: boolean;
  configValidation: ConfigValidationResult;
  onTriggerWarmup: (target: "14b" | "7b" | "both") => void;
  onToggleDemo: (enabled: boolean) => void;
  onSaveConfig: () => void;
}

export function AdminGpuAndConfigSection({
  gpu,
  googleOAuthStatus,
  emailSmtpStatus,
  cfgDraft,
  setCfgDraft,
  demoMins,
  onDemoMinsChange,
  countdown,
  busy,
  configValidation,
  onTriggerWarmup,
  onToggleDemo,
  onSaveConfig,
}: AdminGpuAndConfigSectionProps) {
  const numInputProps = (key: NumericConfigKey, ariaLabel?: string) => {
    const rule = CONFIG_FIELD_RULES[key];
    const val = cfgDraft[key];
    const hasErr = Boolean(configValidation.fieldErrors[key]);
    return {
      type: "number" as const,
      min: rule.min,
      max: rule.max,
      step: 1,
      required: true,
      "aria-label": ariaLabel ?? rule.label,
      "aria-invalid": hasErr || undefined,
      className: `field compact-num-input${hasErr ? " tone-burgundy" : ""}`,
      value: val === undefined || Number.isNaN(val) ? "" : val,
      onChange: (e: React.ChangeEvent<HTMLInputElement>) => {
        const raw = e.target.value;
        setCfgDraft((p) => ({
          ...p,
          [key]: raw === "" ? Number.NaN : Number(raw),
        }));
      },
    };
  };

  const allConfigErrors = [
    ...Object.values(configValidation.fieldErrors).filter((v): v is string => Boolean(v)),
    ...configValidation.crossErrors,
  ];
  return (
    <section className="grid gap-4 md:grid-cols-2">
      <div className="admin-surface space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold">
          <Flame size={16} /> Điều khiển Máy chủ AI &amp; Chế độ giữ ấm
        </h2>
        {gpu?.workers && (
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="admin-inset border-0 p-2">
              <div className="flex items-center gap-1 font-semibold">
                <Sparkles size={13} /> VietLaw 14B - Chuyên sâu
              </div>
              <div className="sub mt-0.5">
                {workerStateLabel(gpu.workers["14b"]?.state, gpu.workers["14b"]?.warming_elapsed_sec)} · Tự nghỉ sau{" "}
                {gpu.workers["14b"]?.scaledown_window ?? 360} giây
              </div>
            </div>
            <div className="admin-inset border-0 p-2">
              <div className="flex items-center gap-1 font-semibold">
                <Zap size={13} /> VietLaw 7B - Tiêu chuẩn
              </div>
              <div className="sub mt-0.5">
                {workerStateLabel(gpu.workers["7b"]?.state, gpu.workers["7b"]?.warming_elapsed_sec)} · Tự nghỉ sau{" "}
                {gpu.workers["7b"]?.scaledown_window ?? 120} giây
              </div>
            </div>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="primary" onClick={() => onTriggerWarmup("14b")} disabled={busy}>
            <Activity size={14} /> Làm ấm 14B
          </button>
          <button type="button" className="soft" onClick={() => onTriggerWarmup("7b")} disabled={busy}>
            <Zap size={14} /> Làm ấm 7B
          </button>
          <button type="button" className="soft" onClick={() => onTriggerWarmup("both")} disabled={busy}>
            Làm ấm cả 2
          </button>
          <select
            aria-label="Thời lượng giữ ấm"
            className="field w-auto"
            value={demoMins}
            onChange={(e) => onDemoMinsChange(Number(e.target.value))}
          >
            <option value={30}>30 phút</option>
            <option value={60}>60 phút</option>
            <option value={90}>90 phút</option>
          </select>
          {gpu?.demo_active ? (
            <button type="button" className="soft" onClick={() => onToggleDemo(false)} disabled={busy}>
              <PauseCircle size={14} /> Tắt giữ ấm ({formatCountdown(countdown)})
            </button>
          ) : (
            <button type="button" className="soft" onClick={() => onToggleDemo(true)} disabled={busy}>
              <PlayCircle size={14} /> Bật giữ ấm GPU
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
            <span>Bật mô hình VietLaw 7B</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.enable_14b_worker ?? true)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, enable_14b_worker: e.target.checked }))}
            />
            <span>Bật mô hình VietLaw 14B</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.enable_ab_compare ?? true)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, enable_ab_compare: e.target.checked }))}
            />
            <span>Bật tính năng So sánh nhiều mô hình</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.allow_demo_seed ?? false)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, allow_demo_seed: e.target.checked }))}
            />
            <span>Cho phép khởi tạo bộ tài khoản mẫu</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.demo_warm_14b ?? true)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, demo_warm_14b: e.target.checked }))}
            />
            <span>Giữ ấm 14B khi bật chế độ giữ ấm</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.demo_warm_7b ?? false)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, demo_warm_7b: e.target.checked }))}
            />
            <span>Giữ ấm 7B khi bật chế độ giữ ấm (khi so sánh)</span>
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
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.allow_google_login ?? true)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, allow_google_login: e.target.checked }))}
            />
            <span>Cho phép đăng nhập / đăng ký bằng Google OAuth</span>
          </label>
          {googleOAuthStatus && (
            <div className="pl-6 text-xs">
              {googleOAuthStatus.configured ? (
                <span className="tone-emerald">
                  Cấu hình Google OAuth hợp lệ ({googleOAuthStatus.client_id_preview})
                </span>
              ) : (
                <span className="tone-burgundy">
                  {googleOAuthStatus.issue_vi || "Google OAuth chưa cấu hình hợp lệ."}
                  {googleOAuthStatus.client_id_preview ? ` (${googleOAuthStatus.client_id_preview})` : ""}
                </span>
              )}
            </div>
          )}
          {emailSmtpStatus && (
            <div className="pl-6 text-xs">
              {emailSmtpStatus.configured ? (
                <span className="tone-emerald">
                  Cổng gửi email OTP ({emailSmtpStatus.provider === "resend" ? "Resend API" : "SMTP"}): {emailSmtpStatus.sender_preview}
                </span>
              ) : (
                <span className="text-[var(--sub)]">
                  {emailSmtpStatus.issue_vi || "Chưa cấu hình cổng gửi email OTP."}
                </span>
              )}
            </div>
          )}
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.allow_sepay_test_webhook ?? false)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, allow_sepay_test_webhook: e.target.checked }))}
            />
            <span>Cho phép nút kiểm thử Webhook SePay (chỉ Quản trị viên cao cấp)</span>
          </label>
        </div>
        <div className="grid grid-cols-2 gap-3 pt-1 text-xs">
          <label className="flex flex-col gap-1">
            <span>Thời gian tự nghỉ 7B (60–1800 giây)</span>
            <input {...numInputProps("gpu_7b_scaledown_window")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Thời gian tự nghỉ 14B (60–1800 giây)</span>
            <input {...numInputProps("gpu_14b_scaledown_window")} />
          </label>
        </div>
      </div>

      <div className="admin-surface space-y-3 p-4">
        <h2 className="font-semibold">Cấu hình Gói dịch vụ, Giới hạn &amp; Tỷ giá</h2>
        <div className="grid grid-cols-2 gap-2.5 text-xs md:grid-cols-3">
          <label className="flex flex-col gap-1">
            <span>Lượt/phút (chung)</span>
            <input {...numInputProps("per_min_session")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt/giờ (chung)</span>
            <input {...numInputProps("per_hour_session")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt/giờ/IP</span>
            <input {...numInputProps("per_hour_ip")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Trần lượt/ngày</span>
            <input {...numInputProps("global_day_limit")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Quà đăng ký FREE</span>
            <input {...numInputProps("signup_bonus_credits")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Tỷ giá USD/VND</span>
            <input {...numInputProps("usd_to_vnd_rate")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Giá PLUS (VND)</span>
            <input {...numInputProps("plus_price_vnd")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt PLUS</span>
            <input {...numInputProps("plus_credits")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Phí 14B (PLUS)</span>
            <input {...numInputProps("plus_14b_cost")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Giá PRO (VND)</span>
            <input {...numInputProps("pro_price_vnd")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt PRO</span>
            <input {...numInputProps("pro_credits")} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Giới hạn ĐK mới / giờ / IP</span>
            <input {...numInputProps("register_ip_hr_limit", "Giới hạn đăng ký mới theo giờ/IP")} />
          </label>
          <div className="col-span-2 md:col-span-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <label className="flex flex-col gap-1">
              <span>Phí 14B / So sánh (PRO)</span>
              <div className="grid grid-cols-2 gap-1.5">
                <input {...numInputProps("pro_14b_cost", "Phí 14B gói PRO")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.pro_14b_cost ? " tone-burgundy" : ""}`} />
                <input {...numInputProps("pro_ab_cost", "Phí A/B gói PRO")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.pro_ab_cost ? " tone-burgundy" : ""}`} />
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span>PRO (phút/giờ)</span>
              <div className="grid grid-cols-2 gap-1.5">
                <input {...numInputProps("pro_min_limit", "PRO lượt/phút")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.pro_min_limit ? " tone-burgundy" : ""}`} />
                <input {...numInputProps("pro_hr_limit", "PRO lượt/giờ")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.pro_hr_limit ? " tone-burgundy" : ""}`} />
              </div>
            </label>
          </div>
          <label className="col-span-2 md:col-span-3 flex flex-col gap-1">
            <span>FREE (phút/giờ/phiên)</span>
            <div className="grid grid-cols-3 gap-1.5">
              <input {...numInputProps("free_min_limit", "FREE lượt/phút")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.free_min_limit ? " tone-burgundy" : ""}`} />
              <input {...numInputProps("free_hr_limit", "FREE lượt/giờ")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.free_hr_limit ? " tone-burgundy" : ""}`} />
              <input {...numInputProps("free_max_sessions", "FREE tối đa phiên")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.free_max_sessions ? " tone-burgundy" : ""}`} />
            </div>
          </label>
          <label className="col-span-2 md:col-span-3 flex flex-col gap-1">
            <span>PLUS (phút/giờ/phiên)</span>
            <div className="grid grid-cols-3 gap-1.5">
              <input {...numInputProps("plus_min_limit", "PLUS lượt/phút")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.plus_min_limit ? " tone-burgundy" : ""}`} />
              <input {...numInputProps("plus_hr_limit", "PLUS lượt/giờ")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.plus_hr_limit ? " tone-burgundy" : ""}`} />
              <input {...numInputProps("plus_max_sessions", "PLUS tối đa phiên")} className={`field compact-num-input min-w-[68px]${configValidation.fieldErrors.plus_max_sessions ? " tone-burgundy" : ""}`} />
            </div>
          </label>
          <label className="flex flex-col gap-1">
            <span>Thời hạn đơn nâng cấp (5–60 phút)</span>
            <input {...numInputProps("order_expiry_minutes")} />
          </label>
        </div>
        {allConfigErrors.length > 0 && (
          <div className="space-y-0.5 rounded-lg border border-[var(--line)] bg-[var(--rail)] p-2.5 text-xs tone-burgundy" role="alert">
            {allConfigErrors.slice(0, 5).map((msg, idx) => (
              <p key={idx}>{msg}</p>
            ))}
          </div>
        )}
        <button type="button" className="primary" onClick={onSaveConfig} disabled={busy || !configValidation.isValid}>
          Lưu cấu hình nóng (&lt;1s)
        </button>
      </div>
    </section>
  );
}
