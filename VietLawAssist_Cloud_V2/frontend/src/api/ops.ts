import type { CatalogModel, RegisteredModelSpec } from "./types";

export type PlanId = "FREE" | "PLUS" | "PRO";
export type RoleId = "student" | "reviewer" | "team_member" | "super_admin";
export type ModelMode = string;

export interface PortalActor {
  username: string;
  role: RoleId;
  permissions: string[];
  is_break_glass?: boolean;
}

export interface PlanCapabilities {
  id: PlanId;
  name: string;
  badge: string;
  price_vnd: number;
  cycle_days: number;
  cycle_credits: number;
  allowed_models: string[];
  default_model: string;
  allow_compare: boolean;
  cost_7b: number;
  cost_14b: number | null;
  cost_compare: number | null;
  min_limit: number;
  hr_limit: number;
  max_sessions: number | null;
  export_word_pdf: boolean;
  export_ab_report: boolean;
}

export interface BillingPublicConfig {
  provider: "sepay" | "vietqr_demo";
  qr_configured: boolean;
  auto_confirm_enabled: boolean;
  bank_code?: string | null;
  account_number?: string | null;
  account_name?: string | null;
}

export interface UpgradeOrderPaymentEvent {
  ts: string;
  external_txn_id?: string | null;
  reference_code?: string | null;
  amount_vnd: number;
  gateway?: string | null;
  is_test?: boolean;
}

export interface UpgradeOrder {
  order_id: string;
  username: string;
  from_plan: PlanId;
  target_plan: "PLUS" | "PRO";
  amount_vnd: number;
  credits_grant: number;
  duration_days: number;
  payment_method: string;
  transfer_note: string;
  status: "PENDING" | "APPROVED" | "REJECTED" | "CANCELLED" | "EXPIRED";
  created_at: string;
  expires_at?: string | null;
  expires_ts?: number;
  reviewed_at?: string | null;
  admin_note?: string;
  qr_url?: string | null;
  qr_fallback_url?: string | null;
  bank_code?: string | null;
  account_number?: string | null;
  account_name?: string | null;
  auto_confirm_enabled?: boolean;
  approval_source?: string | null;
  external_txn_id?: string | null;
  reference_code?: string | null;
  paid_amount_vnd?: number | null;
  payment_gateway?: string | null;
  payment_events?: UpgradeOrderPaymentEvent[];
}

export interface OpsUser {
  username: string;
  auth_provider?: "local" | "google";
  email?: string | null;
  email_verified?: boolean;
  email_verified_at?: string | null;
  pending_email?: string | null;
  has_password?: boolean;
  role?: RoleId;
  permissions?: string[];
  plan?: PlanId;
  plan_expires_at?: number;
  plan_expires_iso?: string | null;
  plan_capabilities?: PlanCapabilities;
  credits: number;
  total_used: number;
  locked: boolean;
  created_at?: string;
  last_active_at?: string | null;
  transactions?: Array<{
    ts: string;
    username?: string;
    delta: number;
    balance_after: number;
    actor: string;
    note: string;
  }>;
  invoices?: Array<{
    order_id: string;
    plan: string;
    amount_vnd: number;
    credits_grant: number;
    issued_at: string;
    expires_at: string;
  }>;
}

export interface AuthMeResponse {
  ops_enabled: boolean;
  authenticated: boolean;
  is_admin?: boolean;
  user: OpsUser | null;
  plans?: Record<PlanId, PlanCapabilities>;
  available_models?: CatalogModel[];
  features?: {
    enable_7b_worker: boolean;
    enable_14b_worker: boolean;
    enable_ab_compare: boolean;
  };
  pending_orders_count?: number;
  allow_self_register: boolean;
  google_oauth_enabled?: boolean;
  google_oauth_configured?: boolean;
  email_verification_enabled?: boolean;
  billing?: BillingPublicConfig;
  order_expiry_minutes?: number;
  allow_demo_seed?: boolean;
  register_ip_hr_limit?: number;
  signup_bonus_credits: number;
  auto_warmup_on_focus: boolean;
  maintenance_mode: boolean;
  gpu?: GpuStatus;
}

export interface OpsConfig {
  per_min_session: number;
  per_hour_session: number;
  per_hour_ip: number;
  global_day_limit: number;
  maintenance_mode: boolean;
  auto_warmup_on_focus: boolean;
  allow_self_register: boolean;
  allow_google_login?: boolean;
  allow_demo_seed?: boolean;
  allow_sepay_test_webhook?: boolean;
  register_ip_hr_limit?: number;
  signup_bonus_credits: number;
  demo_mode_until: number;
  demo_scaledown_window: number;
  default_scaledown_window: number;
  enable_7b_worker?: boolean;
  enable_14b_worker?: boolean;
  enable_ab_compare?: boolean;
  demo_warm_14b?: boolean;
  demo_warm_7b?: boolean;
  gpu_7b_scaledown_window?: number;
  gpu_14b_scaledown_window?: number;
  plus_price_vnd?: number;
  plus_credits?: number;
  plus_14b_cost?: number;
  pro_price_vnd?: number;
  pro_credits?: number;
  pro_14b_cost?: number;
  pro_ab_cost?: number;
  usd_to_vnd_rate?: number;
  free_min_limit?: number;
  free_hr_limit?: number;
  free_max_sessions?: number;
  plus_min_limit?: number;
  plus_hr_limit?: number;
  plus_max_sessions?: number;
  pro_min_limit?: number;
  pro_hr_limit?: number;
  order_expiry_minutes?: number;
}

export interface WorkerGpuState {
  state: "sleeping" | "warming" | "ready";
  warming_elapsed_sec: number;
  last_ready_ts: number;
  scaledown_window: number;
}

export interface GpuStatus {
  state: "sleeping" | "warming" | "ready";
  demo_active: boolean;
  demo_remaining_sec: number;
  warming_elapsed_sec?: number;
  last_ready_ts: number;
  workers?: {
    "14b": WorkerGpuState;
    "7b": WorkerGpuState;
  };
}

export interface DailyStat {
  date: string;
  queries: number;
  estimated_gpu_usd: number;
  unique_ips: number;
  unique_users: number;
  errors_429: number;
  errors_500: number;
}

export interface BusinessAnalytics {
  plan_distribution: Record<PlanId, number>;
  paying_users: number;
  model_usage: {
    "7b": number;
    "14b": number;
    compare: number;
    total: number;
    pct_7b: number;
    pct_14b: number;
    pct_compare: number;
  };
  orders_summary: {
    pending: number;
    approved: number;
    rejected: number;
  };
  mrr_vnd: number;
  total_revenue_vnd: number;
  estimated_gpu_usd: number;
  estimated_gpu_vnd: number;
  gross_profit_vnd: number;
  gross_margin_pct: number;
  arpu_vnd: number;
}

export interface PipelineTraceIssue {
  category: string;
  severity: "error" | "warning";
  title_vi: string;
  detail_vi: string;
  evidence_snippet?: string;
}

export interface PipelineTraceRepairAction {
  stage: "llm_self_repair" | "deterministic_sanitize" | string;
  title_vi: string;
  status: "applied" | "rejected" | "error" | "noop";
  latency_ms: number;
  detail_vi: string;
  prompt_instruction?: string;
  items_affected?: string[];
}

export interface PipelineTracePostCheck {
  resolved_count: number;
  remaining_count: number;
  remaining_issues: PipelineTraceIssue[];
  summary_vi: string;
}

export interface PipelineTraceBeforeAfter {
  before_text: string;
  after_text: string;
  before_chars: number;
  after_chars: number;
  changed: boolean;
}

export interface PipelineTraceStep {
  id: string;
  title_vi: string;
  status: "ok" | "skipped" | "warning" | "error";
  latency_ms: number;
  summary_vi: string;
  input_vi?: string;
  process_vi?: string;
  output_vi?: string;
  input_data?: Record<string, unknown>;
  output_data?: Record<string, unknown>;
  detected_issues?: PipelineTraceIssue[];
  repair_actions?: PipelineTraceRepairAction[];
  post_check?: PipelineTracePostCheck | null;
  before_after?: PipelineTraceBeforeAfter | null;
  details: Record<string, unknown>;
}

export interface PipelineTraceBranchResult {
  model_key: string;
  model_label: string;
  status: string;
  answer: string;
  total_ms: number;
  citations: Array<{ label: string; verified: boolean; article_id?: string | null }>;
  steps: PipelineTraceStep[];
}

export interface PipelineTraceResponse {
  query: string;
  mode: string;
  credits_charged: number;
  credits_remaining: number | null;
  results: PipelineTraceBranchResult[];
}

export interface GoogleOAuthDiagnostics {
  configured: boolean;
  client_id_format_valid: boolean;
  has_client_secret: boolean;
  redirect_uri_valid: boolean;
  client_id_preview: string;
  redirect_uri: string;
  issue_vi?: string | null;
}

export interface EmailSmtpDiagnostics {
  configured: boolean;
  provider: "smtp" | "resend" | "none";
  sender_preview: string;
  smtp_host: string;
  smtp_port: number | null;
  issue_vi?: string | null;
}

export interface AdminDashboardData {
  actor?: PortalActor;
  config: OpsConfig;
  gpu: GpuStatus;
  today: DailyStat;
  daily_series: DailyStat[];
  plans?: Record<PlanId, PlanCapabilities>;
  custom_models?: RegisteredModelSpec[];
  orders?: UpgradeOrder[];
  users?: OpsUser[];
  business_analytics?: BusinessAnalytics;
  feedback_summary?: { total: number; positive: number; negative: number };
  benchmark?: Record<string, unknown>;
  google_oauth_status?: GoogleOAuthDiagnostics;
  email_smtp_status?: EmailSmtpDiagnostics;
  recent_errors: Array<{
    ts: string;
    status: number;
    path: string;
    ip: string;
    username: string;
    detail: string;
  }>;
  recent_txns: Array<{
    ts: string;
    username?: string;
    delta: number;
    balance_after: number;
    actor: string;
    note: string;
  }>;
  user_summary: {
    total_users: number;
    active_users: number;
    total_credits_remaining: number;
  };
}

async function opsFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const isMutatingAdmin = url.startsWith("/api/v1/admin/") && method !== "GET";
  const isMutatingUser = !isMutatingAdmin && method !== "GET";
  const baseHeaders: Record<string, string> = {
    ...(init?.body ? { "Content-Type": "application/json" } : {}),
    ...(isMutatingAdmin ? { "X-Requested-With": "VietLawAdmin" } : {}),
    ...(isMutatingUser ? { "X-Requested-With": "VietLawWeb" } : {}),
  };
  const res = await fetch(url, {
    credentials: "same-origin",
    ...init,
    headers: {
      ...baseHeaders,
      ...(init?.headers as Record<string, string> | undefined),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const fallbackMsg =
      res.status === 401
        ? "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại."
        : res.status === 403
          ? "Bạn không có quyền thực hiện thao tác này."
          : res.status === 429
            ? "Bạn thao tác quá nhanh. Vui lòng đợi một lát rồi thử lại."
            : "Không thể xử lý yêu cầu lúc này. Vui lòng thử lại sau.";
    const detail =
      typeof data?.detail === "string"
        ? data.detail
        : typeof data?.detail?.detail === "string"
          ? data.detail.detail
          : fallbackMsg;
    const err = new Error(detail) as Error & { status?: number; code?: string };
    err.status = res.status;
    err.code = data?.code ?? data?.detail?.code;
    throw err;
  }
  return data as T;
}

export const opsApi = {
  async me(): Promise<AuthMeResponse | null> {
    try {
      const res = await fetch("/api/v1/auth/me", { credentials: "same-origin" });
      if (res.status === 404) return null;
      if (!res.ok) return null;
      const data = await res.json();
      if (!data?.ops_enabled) return null;
      return data as AuthMeResponse;
    } catch {
      return null;
    }
  },
  register(username: string, password: string) {
    return opsFetch<{ ok: boolean; user: OpsUser }>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
  },
  login(username: string, password: string) {
    return opsFetch<{ ok: boolean; user: OpsUser }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
  },
  logout() {
    return opsFetch<{ ok: boolean }>("/api/v1/auth/logout", { method: "POST" });
  },
  logoutAll() {
    return opsFetch<{ ok: boolean }>("/api/v1/auth/logout-all", { method: "POST" });
  },
  changePassword(current_password: string | null, new_password: string) {
    return opsFetch<{ ok: boolean; user: OpsUser }>("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    });
  },
  requestEmailCode(email: string, current_password?: string | null) {
    return opsFetch<{ ok: boolean; pending_email: string; expires_in_sec: number; cooldown_sec: number }>(
      "/api/v1/auth/email/request-code",
      {
        method: "POST",
        body: JSON.stringify({ email, ...(current_password ? { current_password } : {}) }),
      },
    );
  },
  verifyEmailCode(otp: string) {
    return opsFetch<{ ok: boolean; user: OpsUser }>("/api/v1/auth/email/verify-code", {
      method: "POST",
      body: JSON.stringify({ otp }),
    });
  },
  warmup(modelType?: string) {
    return opsFetch<{ triggered: boolean }>("/api/v1/warmup", {
      method: "POST",
      body: JSON.stringify(modelType ? { model_type: modelType } : {}),
    }).catch(() => ({
      triggered: false,
    }));
  },
  getPlans() {
    return opsFetch<{
      plans: Record<PlanId, PlanCapabilities>;
      benchmark: {
        "7b": { label: string; qa50_mean: number; qa50_pass_pct: number; eval140_pass_pct: number };
        "14b": { label: string; qa50_mean: number; qa50_pass_pct: number; eval140_pass_pct: number };
      };
    }>("/api/v1/billing/plans");
  },
  listMyOrders() {
    return opsFetch<{ orders: UpgradeOrder[]; invoices: NonNullable<OpsUser["invoices"]> }>("/api/v1/billing/orders");
  },
  createOrder(target_plan: "PLUS" | "PRO", payment_method = "vietqr_demo") {
    return opsFetch<{ ok: boolean; order: UpgradeOrder }>("/api/v1/billing/orders", {
      method: "POST",
      body: JSON.stringify({ target_plan, payment_method }),
    });
  },
  cancelOrder(orderId: string) {
    return opsFetch<{ ok: boolean; order: UpgradeOrder }>(
      `/api/v1/billing/orders/${encodeURIComponent(orderId)}/cancel`,
      { method: "POST" },
    );
  },
  adminLogin(password: string, username?: string) {
    return opsFetch<{ ok: boolean; actor?: PortalActor }>("/api/v1/admin/login", {
      method: "POST",
      body: JSON.stringify({ password, ...(username?.trim() ? { username: username.trim() } : {}) }),
    });
  },
  adminMe() {
    return opsFetch<{ authenticated: boolean; actor: PortalActor }>("/api/v1/admin/me");
  },
  adminLogout() {
    return opsFetch<{ ok: boolean }>("/api/v1/admin/logout", { method: "POST" });
  },
  adminDashboard() {
    return opsFetch<AdminDashboardData>("/api/v1/admin/dashboard");
  },
  getFeedbackSummary() {
    return opsFetch<{ feedback_summary: { total: number; positive: number; negative: number } }>(
      "/api/v1/admin/feedback-summary",
    );
  },
  runPipelineTrace(payload: { query: string; archetype_mode?: string; model_keys: string[] }) {
    return opsFetch<PipelineTraceResponse>("/api/v1/admin/pipeline-trace", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  adminUpdateConfig(patch: Partial<OpsConfig>) {
    return opsFetch<{ ok: boolean; config: OpsConfig }>("/api/v1/admin/config", {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },
  adminSetDemoMode(enabled: boolean, duration_minutes = 60, warm_14b?: boolean, warm_7b?: boolean) {
    return opsFetch<{ ok: boolean; config: OpsConfig; gpu: GpuStatus }>("/api/v1/admin/demo-mode", {
      method: "POST",
      body: JSON.stringify({ enabled, duration_minutes, warm_14b, warm_7b }),
    });
  },
  adminWarmup(target: "14b" | "7b" | "both" = "14b") {
    return opsFetch<{ ok: boolean; triggered: boolean; target?: string; gpu: GpuStatus }>("/api/v1/admin/warmup", {
      method: "POST",
      body: JSON.stringify({ target }),
    });
  },
  adminListOrders(status = "") {
    return opsFetch<{ orders: UpgradeOrder[] }>(`/api/v1/admin/orders?status=${encodeURIComponent(status)}`);
  },
  adminReviewOrder(orderId: string, action: "approve" | "reject", note = "") {
    return opsFetch<{ ok: boolean; order: UpgradeOrder; user: OpsUser | null }>(
      `/api/v1/admin/orders/${encodeURIComponent(orderId)}/review`,
      {
        method: "POST",
        body: JSON.stringify({ action, note }),
      },
    );
  },
  adminTestSepayWebhook(orderId: string, amountVnd?: number) {
    return opsFetch<{ ok: boolean; outcome: string; order?: UpgradeOrder; user?: OpsUser }>(
      `/api/v1/admin/orders/${encodeURIComponent(orderId)}/test-sepay-webhook`,
      {
        method: "POST",
        body: JSON.stringify(amountVnd !== undefined ? { amount_vnd: amountVnd } : {}),
      },
    );
  },
  adminSetUserPlan(
    username: string,
    payload: { plan: PlanId; grant_cycle_credits: boolean; duration_days: number; note: string },
  ) {
    return opsFetch<{ ok: boolean; user: OpsUser }>(
      `/api/v1/admin/users/${encodeURIComponent(username)}/plan`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },
  adminSetUserRole(username: string, role: RoleId) {
    return opsFetch<{ ok: boolean; user: OpsUser }>(
      `/api/v1/admin/users/${encodeURIComponent(username)}/role`,
      {
        method: "POST",
        body: JSON.stringify({ role }),
      },
    );
  },
  adminSeedDemoAccounts() {
    return opsFetch<{ ok: boolean; accounts: Array<OpsUser & { demo_password: string }> }>(
      "/api/v1/admin/seed-demo-accounts",
      { method: "POST" },
    );
  },
  adminListUsers(q = "") {
    return opsFetch<{ users: OpsUser[] }>(`/api/v1/admin/users?q=${encodeURIComponent(q)}`);
  },
  adminCreateUser(payload: {
    username: string;
    password: string;
    initial_credits: number;
    note: string;
  }) {
    return opsFetch<{ ok: boolean; user: OpsUser }>("/api/v1/admin/users", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  adminTopup(username: string, delta: number, note: string) {
    return opsFetch<{ ok: boolean; user: OpsUser }>(
      `/api/v1/admin/users/${encodeURIComponent(username)}/topup`,
      {
        method: "POST",
        body: JSON.stringify({ delta, note }),
      },
    );
  },
  adminUpdateUser(username: string, patch: { locked?: boolean; new_password?: string }) {
    return opsFetch<{ ok: boolean; user: OpsUser }>(
      `/api/v1/admin/users/${encodeURIComponent(username)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    );
  },
  adminRevokeUserSessions(username: string) {
    return opsFetch<{ ok: boolean; user: OpsUser }>(
      `/api/v1/admin/users/${encodeURIComponent(username)}/revoke-sessions`,
      {
        method: "POST",
      },
    );
  },
  adminDeleteUser(username: string) {
    return opsFetch<{ ok: boolean; username: string; deleted: boolean; previous_plan: string; previous_credits: number }>(
      `/api/v1/admin/users/${encodeURIComponent(username)}`,
      {
        method: "DELETE",
      },
    );
  },
  adminListModels() {
    return opsFetch<{ builtin: CatalogModel[]; custom_models: RegisteredModelSpec[] }>("/api/v1/admin/models");
  },
  adminUpsertModel(payload: Partial<RegisteredModelSpec>) {
    return opsFetch<{ ok: boolean; model: RegisteredModelSpec }>("/api/v1/admin/models", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  adminDeleteModel(modelId: string) {
    return opsFetch<{ ok: boolean; deleted: string }>(`/api/v1/admin/models/${encodeURIComponent(modelId)}`, {
      method: "DELETE",
    });
  },
  adminProbeModel(modelId: string) {
    return opsFetch<{
      ok: boolean;
      ready: boolean;
      latency_ms: number;
      model: string;
      served_models?: string[];
      detail: string;
    }>(`/api/v1/admin/models/${encodeURIComponent(modelId)}/probe`, {
      method: "POST",
    });
  },
};
