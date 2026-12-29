import type { OpsConfig } from "@/api/ops";

export interface ConfigFieldRule {
  min: number;
  max: number;
  fallback: number;
  label: string;
}

export const CONFIG_FIELD_RULES = {
  per_min_session: { min: 1, max: 120, fallback: 6, label: "Lượt/phút (chung)" },
  per_hour_session: { min: 1, max: 1000, fallback: 30, label: "Lượt/giờ (chung)" },
  per_hour_ip: { min: 1, max: 5000, fallback: 120, label: "Lượt/giờ/IP" },
  global_day_limit: { min: 1, max: 20000, fallback: 300, label: "Trần lượt/ngày" },
  register_ip_hr_limit: { min: 1, max: 200, fallback: 5, label: "Giới hạn ĐK mới/giờ/IP" },
  signup_bonus_credits: { min: 0, max: 500, fallback: 5, label: "Quà đăng ký FREE" },
  demo_scaledown_window: { min: 60, max: 1800, fallback: 300, label: "Thời gian tự nghỉ Demo (giây)" },
  default_scaledown_window: { min: 60, max: 1800, fallback: 360, label: "Thời gian tự nghỉ mặc định (giây)" },
  gpu_7b_scaledown_window: { min: 60, max: 1800, fallback: 120, label: "Thời gian tự nghỉ 7B (giây)" },
  gpu_14b_scaledown_window: { min: 60, max: 1800, fallback: 360, label: "Thời gian tự nghỉ 14B (giây)" },
  plus_price_vnd: { min: 0, max: 10_000_000, fallback: 30000, label: "Giá PLUS (VND)" },
  plus_credits: { min: 1, max: 10000, fallback: 60, label: "Lượt PLUS" },
  plus_14b_cost: { min: 1, max: 20, fallback: 2, label: "Phí 14B (PLUS)" },
  pro_price_vnd: { min: 0, max: 10_000_000, fallback: 60000, label: "Giá PRO (VND)" },
  pro_credits: { min: 1, max: 10000, fallback: 200, label: "Lượt PRO" },
  pro_14b_cost: { min: 1, max: 20, fallback: 1, label: "Phí 14B (PRO)" },
  pro_ab_cost: { min: 1, max: 20, fallback: 3, label: "Phí So sánh (PRO)" },
  usd_to_vnd_rate: { min: 15000, max: 40000, fallback: 25500, label: "Tỷ giá USD/VND" },
  free_min_limit: { min: 1, max: 120, fallback: 3, label: "FREE lượt/phút" },
  free_hr_limit: { min: 1, max: 1000, fallback: 15, label: "FREE lượt/giờ" },
  free_max_sessions: { min: 1, max: 1000, fallback: 10, label: "FREE tối đa phiên" },
  plus_min_limit: { min: 1, max: 120, fallback: 8, label: "PLUS lượt/phút" },
  plus_hr_limit: { min: 1, max: 1000, fallback: 60, label: "PLUS lượt/giờ" },
  plus_max_sessions: { min: 1, max: 5000, fallback: 50, label: "PLUS tối đa phiên" },
  pro_min_limit: { min: 1, max: 240, fallback: 15, label: "PRO lượt/phút" },
  pro_hr_limit: { min: 1, max: 5000, fallback: 150, label: "PRO lượt/giờ" },
  order_expiry_minutes: { min: 5, max: 60, fallback: 15, label: "Thời hạn đơn nâng cấp (phút)" },
} as const satisfies Record<string, ConfigFieldRule>;

export type NumericConfigKey = keyof typeof CONFIG_FIELD_RULES;

export const EDITABLE_BOOL_CONFIG_KEYS = [
  "maintenance_mode",
  "auto_warmup_on_focus",
  "allow_self_register",
  "allow_google_login",
  "allow_demo_seed",
  "allow_sepay_test_webhook",
  "enable_7b_worker",
  "enable_14b_worker",
  "enable_ab_compare",
  "demo_warm_14b",
  "demo_warm_7b",
] as const;

export interface ConfigValidationResult {
  fieldErrors: Partial<Record<NumericConfigKey, string>>;
  crossErrors: string[];
  isValid: boolean;
}

function readNum(draft: Partial<OpsConfig>, key: NumericConfigKey): number {
  const raw = draft[key];
  if (raw === undefined) return CONFIG_FIELD_RULES[key].fallback;
  return typeof raw === "number" ? raw : Number(raw);
}

export function validateOpsConfigDraft(draft: Partial<OpsConfig>): ConfigValidationResult {
  const fieldErrors: Partial<Record<NumericConfigKey, string>> = {};
  const crossErrors: string[] = [];

  for (const key of Object.keys(CONFIG_FIELD_RULES) as NumericConfigKey[]) {
    const rule = CONFIG_FIELD_RULES[key];
    const val = readNum(draft, key);
    if (!Number.isInteger(val) || val < rule.min || val > rule.max) {
      fieldErrors[key] = `${rule.label}: phải là số nguyên từ ${rule.min.toLocaleString("vi-VN")} đến ${rule.max.toLocaleString("vi-VN")}.`;
    }
  }

  const perMin = readNum(draft, "per_min_session");
  const perHr = readNum(draft, "per_hour_session");
  const perIp = readNum(draft, "per_hour_ip");
  const dayCap = readNum(draft, "global_day_limit");
  if (!fieldErrors.per_min_session && !fieldErrors.per_hour_session && perMin > perHr) {
    crossErrors.push("Lượt/phút (chung) không được lớn hơn Lượt/giờ (chung).");
  }
  if (!fieldErrors.per_hour_session && !fieldErrors.per_hour_ip && perHr > perIp) {
    crossErrors.push("Lượt/giờ (chung) không được lớn hơn Lượt/giờ/IP.");
  }
  if (!fieldErrors.per_min_session && !fieldErrors.global_day_limit && perMin > dayCap) {
    crossErrors.push("Lượt/phút (chung) không được lớn hơn Trần lượt/ngày.");
  }
  if (!fieldErrors.free_min_limit && !fieldErrors.free_hr_limit && readNum(draft, "free_min_limit") > readNum(draft, "free_hr_limit")) {
    crossErrors.push("Gói FREE: lượt/phút không được lớn hơn lượt/giờ.");
  }
  if (!fieldErrors.plus_min_limit && !fieldErrors.plus_hr_limit && readNum(draft, "plus_min_limit") > readNum(draft, "plus_hr_limit")) {
    crossErrors.push("Gói PLUS: lượt/phút không được lớn hơn lượt/giờ.");
  }
  if (!fieldErrors.pro_min_limit && !fieldErrors.pro_hr_limit && readNum(draft, "pro_min_limit") > readNum(draft, "pro_hr_limit")) {
    crossErrors.push("Gói PRO: lượt/phút không được lớn hơn lượt/giờ.");
  }

  const enable7b = draft.enable_7b_worker ?? true;
  const enable14b = draft.enable_14b_worker ?? true;
  if (!enable7b && !enable14b) {
    crossErrors.push("Phải bật ít nhất một mô hình nền (VietLaw 7B hoặc VietLaw 14B).");
  }

  return {
    fieldErrors,
    crossErrors,
    isValid: Object.keys(fieldErrors).length === 0 && crossErrors.length === 0,
  };
}

export function buildCleanConfigPatch(draft: Partial<OpsConfig>): Partial<OpsConfig> {
  const patch: Partial<OpsConfig> = {};
  for (const key of Object.keys(CONFIG_FIELD_RULES) as NumericConfigKey[]) {
    const val = draft[key];
    if (typeof val === "number" && Number.isInteger(val)) {
      patch[key] = val;
    }
  }
  for (const key of EDITABLE_BOOL_CONFIG_KEYS) {
    const val = draft[key];
    if (typeof val === "boolean") {
      patch[key] = val;
    }
  }
  return patch;
}
