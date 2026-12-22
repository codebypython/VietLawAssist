export interface OpsUser {
  username: string;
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
}

export interface AuthMeResponse {
  ops_enabled: boolean;
  authenticated: boolean;
  user: OpsUser | null;
  allow_self_register: boolean;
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
  signup_bonus_credits: number;
  demo_mode_until: number;
  demo_scaledown_window: number;
  default_scaledown_window: number;
}

export interface GpuStatus {
  state: "sleeping" | "warming" | "ready";
  demo_active: boolean;
  demo_remaining_sec: number;
  warming_elapsed_sec?: number;
  last_ready_ts: number;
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

export interface AdminDashboardData {
  config: OpsConfig;
  gpu: GpuStatus;
  today: DailyStat;
  daily_series: DailyStat[];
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
  const res = await fetch(url, {
    credentials: "same-origin",
    ...init,
    headers: init?.body
      ? { "Content-Type": "application/json", ...(init.headers ?? {}) }
      : init?.headers,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail =
      typeof data?.detail === "string"
        ? data.detail
        : typeof data?.detail?.detail === "string"
          ? data.detail.detail
          : `HTTP ${res.status}`;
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
  warmup() {
    return opsFetch<{ triggered: boolean }>("/api/v1/warmup", { method: "POST" }).catch(() => ({
      triggered: false,
    }));
  },
  adminLogin(password: string) {
    return opsFetch<{ ok: boolean }>("/api/v1/admin/login", {
      method: "POST",
      body: JSON.stringify({ password }),
    });
  },
  adminLogout() {
    return opsFetch<{ ok: boolean }>("/api/v1/admin/logout", { method: "POST" });
  },
  adminDashboard() {
    return opsFetch<AdminDashboardData>("/api/v1/admin/dashboard");
  },
  adminUpdateConfig(patch: Partial<OpsConfig>) {
    return opsFetch<{ ok: boolean; config: OpsConfig }>("/api/v1/admin/config", {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },
  adminSetDemoMode(enabled: boolean, duration_minutes = 60) {
    return opsFetch<{ ok: boolean; config: OpsConfig; gpu: GpuStatus }>("/api/v1/admin/demo-mode", {
      method: "POST",
      body: JSON.stringify({ enabled, duration_minutes }),
    });
  },
  adminWarmup() {
    return opsFetch<{ ok: boolean; triggered: boolean; gpu: GpuStatus }>("/api/v1/admin/warmup", {
      method: "POST",
    });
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
};
