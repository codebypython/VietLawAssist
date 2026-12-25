import type { Dispatch, SetStateAction } from "react";
import { Activity, Flame, PauseCircle, PlayCircle, Sparkles, Zap } from "lucide-react";
import type { GpuStatus, OpsConfig } from "@/api/ops";
import { formatCountdown, workerStateLabel } from "./AdminHelpers";

interface AdminGpuAndConfigSectionProps {
  gpu?: GpuStatus;
  cfgDraft: Partial<OpsConfig>;
  setCfgDraft: Dispatch<SetStateAction<Partial<OpsConfig>>>;
  demoMins: number;
  onDemoMinsChange: (mins: number) => void;
  countdown: number;
  busy: boolean;
  configValid: boolean;
  onTriggerWarmup: (target: "14b" | "7b" | "both") => void;
  onToggleDemo: (enabled: boolean) => void;
  onSaveConfig: () => void;
}

export function AdminGpuAndConfigSection({
  gpu,
  cfgDraft,
  setCfgDraft,
  demoMins,
  onDemoMinsChange,
  countdown,
  busy,
  configValid,
  onTriggerWarmup,
  onToggleDemo,
  onSaveConfig,
}: AdminGpuAndConfigSectionProps) {
  return (
    <section className="grid gap-4 md:grid-cols-2">
      <div className="callout space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold">
          <Flame size={16} /> Điều khiển Máy chủ AI &amp; Chế độ Demo
        </h2>
        {gpu?.workers && (
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="rounded border p-2">
              <div className="flex items-center gap-1 font-semibold">
                <Sparkles size={13} /> VietLaw 14B Chuyên sâu
              </div>
              <div className="sub mt-0.5">
                {workerStateLabel(gpu.workers["14b"]?.state, gpu.workers["14b"]?.warming_elapsed_sec)} · Tự nghỉ sau{" "}
                {gpu.workers["14b"]?.scaledown_window ?? 360} giây
              </div>
            </div>
            <div className="rounded border p-2">
              <div className="flex items-center gap-1 font-semibold">
                <Zap size={13} /> VietLaw 7B Tiêu chuẩn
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
            aria-label="Thời lượng Demo"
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
              <PauseCircle size={14} /> Tắt Demo ({formatCountdown(countdown)})
            </button>
          ) : (
            <button type="button" className="soft" onClick={() => onToggleDemo(true)} disabled={busy}>
              <PlayCircle size={14} /> Bật Demo (0s chờ)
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
            <span>Cho phép tạo bộ tài khoản Demo Hội đồng</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.demo_warm_14b ?? true)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, demo_warm_14b: e.target.checked }))}
            />
            <span>Giữ ấm 14B khi bật Chế độ Demo</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(cfgDraft.demo_warm_7b ?? false)}
              onChange={(e) => setCfgDraft((p) => ({ ...p, demo_warm_7b: e.target.checked }))}
            />
            <span>Giữ ấm 7B khi bật Chế độ Demo (chỉ bật khi test A/B)</span>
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
        </div>
        <div className="grid grid-cols-2 gap-3 pt-1 text-xs">
          <label className="flex flex-col gap-1">
            <span>Thời gian tự nghỉ 7B (60–1800 giây)</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.gpu_7b_scaledown_window ?? 120}
              onChange={(e) => setCfgDraft((p) => ({ ...p, gpu_7b_scaledown_window: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Thời gian tự nghỉ 14B (60–1800 giây)</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.gpu_14b_scaledown_window ?? 360}
              onChange={(e) => setCfgDraft((p) => ({ ...p, gpu_14b_scaledown_window: Number(e.target.value) }))}
            />
          </label>
        </div>
      </div>

      <div className="callout space-y-3 p-4">
        <h2 className="font-semibold">Cấu hình Gói dịch vụ, Giới hạn &amp; Tỷ giá</h2>
        <div className="grid grid-cols-2 gap-2.5 text-xs md:grid-cols-3">
          <label className="flex flex-col gap-1">
            <span>Lượt/phút (chung)</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.per_min_session ?? 6}
              onChange={(e) => setCfgDraft((p) => ({ ...p, per_min_session: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt/giờ (chung)</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.per_hour_session ?? 30}
              onChange={(e) => setCfgDraft((p) => ({ ...p, per_hour_session: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt/giờ/IP</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.per_hour_ip ?? 120}
              onChange={(e) => setCfgDraft((p) => ({ ...p, per_hour_ip: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Trần lượt/ngày</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.global_day_limit ?? 300}
              onChange={(e) => setCfgDraft((p) => ({ ...p, global_day_limit: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Quà đăng ký FREE</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.signup_bonus_credits ?? 5}
              onChange={(e) => setCfgDraft((p) => ({ ...p, signup_bonus_credits: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Tỷ giá USD/VND</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.usd_to_vnd_rate ?? 25500}
              onChange={(e) => setCfgDraft((p) => ({ ...p, usd_to_vnd_rate: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Giá PLUS (VND)</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.plus_price_vnd ?? 30000}
              onChange={(e) => setCfgDraft((p) => ({ ...p, plus_price_vnd: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt PLUS</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.plus_credits ?? 60}
              onChange={(e) => setCfgDraft((p) => ({ ...p, plus_credits: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Phí 14B (PLUS)</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.plus_14b_cost ?? 2}
              onChange={(e) => setCfgDraft((p) => ({ ...p, plus_14b_cost: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Giá PRO (VND)</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.pro_price_vnd ?? 60000}
              onChange={(e) => setCfgDraft((p) => ({ ...p, pro_price_vnd: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Lượt PRO</span>
            <input
              type="number"
              className="field"
              value={cfgDraft.pro_credits ?? 200}
              onChange={(e) => setCfgDraft((p) => ({ ...p, pro_credits: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Giới hạn ĐK mới / giờ / IP</span>
            <input
              type="number"
              aria-label="Giới hạn đăng ký mới theo giờ/IP"
              className="field"
              value={cfgDraft.register_ip_hr_limit ?? 5}
              onChange={(e) => setCfgDraft((p) => ({ ...p, register_ip_hr_limit: Number(e.target.value) }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Phí 14B / A-B (PRO)</span>
            <div className="flex gap-1">
              <input
                type="number"
                aria-label="Phí 14B gói PRO"
                className="field w-1/2"
                value={cfgDraft.pro_14b_cost ?? 1}
                onChange={(e) => setCfgDraft((p) => ({ ...p, pro_14b_cost: Number(e.target.value) }))}
              />
              <input
                type="number"
                aria-label="Phí A/B gói PRO"
                className="field w-1/2"
                value={cfgDraft.pro_ab_cost ?? 3}
                onChange={(e) => setCfgDraft((p) => ({ ...p, pro_ab_cost: Number(e.target.value) }))}
              />
            </div>
          </label>
          <label className="flex flex-col gap-1">
            <span>FREE (phút/giờ/phiên)</span>
            <div className="flex gap-1">
              <input
                type="number"
                aria-label="FREE lượt/phút"
                className="field w-1/3"
                value={cfgDraft.free_min_limit ?? 3}
                onChange={(e) => setCfgDraft((p) => ({ ...p, free_min_limit: Number(e.target.value) }))}
              />
              <input
                type="number"
                aria-label="FREE lượt/giờ"
                className="field w-1/3"
                value={cfgDraft.free_hr_limit ?? 15}
                onChange={(e) => setCfgDraft((p) => ({ ...p, free_hr_limit: Number(e.target.value) }))}
              />
              <input
                type="number"
                aria-label="FREE tối đa phiên"
                className="field w-1/3"
                value={cfgDraft.free_max_sessions ?? 10}
                onChange={(e) => setCfgDraft((p) => ({ ...p, free_max_sessions: Number(e.target.value) }))}
              />
            </div>
          </label>
          <label className="flex flex-col gap-1">
            <span>PLUS (phút/giờ/phiên)</span>
            <div className="flex gap-1">
              <input
                type="number"
                aria-label="PLUS lượt/phút"
                className="field w-1/3"
                value={cfgDraft.plus_min_limit ?? 8}
                onChange={(e) => setCfgDraft((p) => ({ ...p, plus_min_limit: Number(e.target.value) }))}
              />
              <input
                type="number"
                aria-label="PLUS lượt/giờ"
                className="field w-1/3"
                value={cfgDraft.plus_hr_limit ?? 60}
                onChange={(e) => setCfgDraft((p) => ({ ...p, plus_hr_limit: Number(e.target.value) }))}
              />
              <input
                type="number"
                aria-label="PLUS tối đa phiên"
                className="field w-1/3"
                value={cfgDraft.plus_max_sessions ?? 50}
                onChange={(e) => setCfgDraft((p) => ({ ...p, plus_max_sessions: Number(e.target.value) }))}
              />
            </div>
          </label>
          <label className="flex flex-col gap-1">
            <span>PRO (phút/giờ)</span>
            <div className="flex gap-1">
              <input
                type="number"
                aria-label="PRO lượt/phút"
                className="field w-1/2"
                value={cfgDraft.pro_min_limit ?? 15}
                onChange={(e) => setCfgDraft((p) => ({ ...p, pro_min_limit: Number(e.target.value) }))}
              />
              <input
                type="number"
                aria-label="PRO lượt/giờ"
                className="field w-1/2"
                value={cfgDraft.pro_hr_limit ?? 150}
                onChange={(e) => setCfgDraft((p) => ({ ...p, pro_hr_limit: Number(e.target.value) }))}
              />
            </div>
          </label>
        </div>
        {!configValid && (
          <p className="text-xs text-red-400" role="alert">
            Một hoặc nhiều thông số cấu hình đang nằm ngoài ngưỡng số nguyên hợp lệ.
          </p>
        )}
        <button type="button" className="primary" onClick={onSaveConfig} disabled={busy || !configValid}>
          Lưu cấu hình nóng (&lt;1s)
        </button>
      </div>
    </section>
  );
}
