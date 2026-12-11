/**
 * VietLawAssist Cloud V2 API & 8-Event SSE Client (TypeScript)
 */

import type {
  ApiError,
  CriminalAgeInput,
  FeedbackPayload,
  HealthReadyResponse,
  InheritanceCaseState,
  ModelStatusResponse,
  PatchOperation,
  QuotaSnapshot,
  StreamErrorPayload,
  SymbolicAnchor,
} from "./types";

const quotaListeners = new Set<(snapshot: QuotaSnapshot) => void>();
let latestQuotaSnapshot: QuotaSnapshot = {
  limit: 30,
  remaining: 30,
  resetSeconds: 0,
  updatedAt: null,
};

export function subscribeQuota(listener: (snapshot: QuotaSnapshot) => void): () => void {
  quotaListeners.add(listener);
  listener(latestQuotaSnapshot);
  return () => {
    quotaListeners.delete(listener);
  };
}

function extractQuotaHeaders(headers?: Headers): void {
  if (!headers) return;
  const limit = headers.get("X-RateLimit-Limit") || headers.get("x-ratelimit-limit");
  const remaining = headers.get("X-RateLimit-Remaining") || headers.get("x-ratelimit-remaining");
  const reset = headers.get("X-RateLimit-Reset") || headers.get("x-ratelimit-reset");

  if (limit !== null || remaining !== null) {
    latestQuotaSnapshot = {
      limit: limit !== null ? Number(limit) : latestQuotaSnapshot.limit,
      remaining: remaining !== null ? Number(remaining) : latestQuotaSnapshot.remaining,
      resetSeconds: reset !== null ? Number(reset) : 0,
      updatedAt: new Date().toLocaleTimeString("vi-VN"),
    };
    quotaListeners.forEach((fn) => fn(latestQuotaSnapshot));
  }
}

async function requestJson<T = any>(url: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });

  extractQuotaHeaders(res.headers);

  let payload: any = null;
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    payload = await res.json();
  } else {
    const text = await res.text();
    payload = { detail: text };
  }

  if (!res.ok) {
    const err = new Error(payload?.detail || `HTTP ${res.status}`) as ApiError;
    err.status = res.status;
    err.retryAfter = res.headers.get("Retry-After") || res.headers.get("retry-after");
    err.payload = payload;
    throw err;
  }

  return payload as T;
}

export interface StreamChatParams {
  query: string;
  sessionId: string;
  messages: Array<{ role: string; content: string }>;
  modelType?: string;
  archetypeMode?: string;
  signal?: AbortSignal;
  onProvenance?: (data: any) => void;
  onSymbolicAnchor?: (anchor: SymbolicAnchor) => void;
  onThink?: (delta: string) => void;
  onAnswer?: (delta: string) => void;
  onAnswerReplace?: (replacedAnswer: string, reason?: string) => void;
  onReset?: (reason?: string) => void;
  onTelemetry?: (telemetry: any) => void;
  onError?: (err: StreamErrorPayload) => void;
}

export const apiClient = {
  getHealth: () => requestJson("/health"),
  getHealthLive: () => requestJson("/health/live"),
  getHealthReady: () => requestJson<HealthReadyResponse>("/health/ready").catch((error: ApiError) => {
    const health = error.payload as HealthReadyResponse | undefined;
    if (error.status === 503 && health?.ready === false) {
      return health;
    }
    throw error;
  }),
  getModelStatus: () => requestJson<ModelStatusResponse>("/api/v1/model/status"),
  switchModel: (modelType: string) =>
    requestJson<{ active_model?: string; message: string }>("/api/v1/model/switch", {
      method: "POST",
      body: JSON.stringify({ model_type: modelType }),
    }),
  wakeModel: (modelType = "cloud-v2") =>
    requestJson<{ success?: boolean; message: string }>("/api/v1/model/wake", {
      method: "POST",
      body: JSON.stringify({ model_type: modelType }),
    }),
  stopModel: () =>
    requestJson<{ stopped?: boolean; message?: string }>("/api/v1/model/stop", {
      method: "POST",
    }),
  getTelemetry: () => requestJson("/api/v1/telemetry"),

  submitFeedback: (payload: FeedbackPayload) =>
    requestJson<{ status: string; feedback_id: number }>("/api/v1/feedback", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  clearSession: (sessionId: string) =>
    requestJson(`/api/v1/chat/session/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
    }),

  streamChat: async ({
    query,
    sessionId,
    messages,
    modelType = "cloud-v2",
    archetypeMode = "AUTO",
    signal,
    onProvenance,
    onSymbolicAnchor,
    onThink,
    onAnswer,
    onAnswerReplace,
    onReset,
    onTelemetry,
    onError,
  }: StreamChatParams): Promise<void> => {
    const res = await fetch("/api/v1/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal,
      body: JSON.stringify({
        query,
        session_id: sessionId,
        messages,
        model_type: modelType,
        archetype_mode: archetypeMode,
        stream: true,
      }),
    });

    extractQuotaHeaders(res.headers);

    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        detail = errJson.detail || detail;
      } catch (_e) {
        // ignore parse fallback
      }
      const err = new Error(detail) as ApiError;
      err.status = res.status;
      err.retryAfter = res.headers.get("Retry-After") || res.headers.get("retry-after");
      throw err;
    }

    if (!res.body) {
      throw new Error("Trình duyệt không hỗ trợ ReadableStream SSE.");
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let sseBuffer = "";

    const dispatchLine = (rawLine: string): boolean => {
      const line = rawLine.trim();
      if (!line || !line.startsWith("data: ")) return false;
      const rawPayload = line.slice(6).trim();
      if (rawPayload === "[DONE]") {
        return true;
      }
      try {
        const event = JSON.parse(rawPayload);
        if (event.type === "provenance" && onProvenance) {
          onProvenance(event.data);
        } else if (event.type === "symbolic_anchor" && onSymbolicAnchor) {
          onSymbolicAnchor({
            mode: event.mode,
            verdict: event.verdict,
            structured_table: event.structured_table || [],
            citations: event.citations || [],
            assumptions: event.assumptions,
            scenarios: event.scenarios,
          });
        } else if (event.type === "control" && event.action === "reset" && onReset) {
          onReset(event.reason);
        } else if (event.type === "think" && onThink) {
          onThink(event.content || "");
        } else if (event.type === "answer" && onAnswer) {
          onAnswer(event.content || "");
        } else if (
          (event.type === "answer_replace" || event.type === "correction") &&
          onAnswerReplace
        ) {
          onAnswerReplace(event.answer || "", event.reason);
        } else if (event.type === "telemetry" && onTelemetry) {
          onTelemetry(event.data);
        } else if (event.type === "error" && onError) {
          onError({
            code: event.code || "STREAM_ERROR",
            message: event.message || "Lỗi luồng suy luận.",
            retryable: Boolean(event.retryable),
          });
        }
      } catch (_parseErr) {
        // Ignore malformed chunk fragment
      }
      return false;
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) {
          sseBuffer += decoder.decode();
          if (dispatchLine(sseBuffer)) return;
          throw new Error("Luồng trả lời bị ngắt trước khi nhận tín hiệu hoàn tất.");
        }

        sseBuffer += decoder.decode(value, { stream: true });
        const lines = sseBuffer.split("\n");
        sseBuffer = lines.pop() || "";

        for (const rawLine of lines) {
          if (dispatchLine(rawLine)) {
            return;
          }
        }
      }
    } finally {
      try {
        await reader.cancel();
      } catch (_cancelErr) {
        // stream already closed
      }
    }
  },

  searchHybrid: ({
    query,
    topK = 6,
    denseMode = "auto",
  }: {
    query: string;
    topK?: number;
    denseMode?: string;
  }) =>
    requestJson("/api/v1/search", {
      method: "POST",
      body: JSON.stringify({
        query,
        top_k: topK,
        dense_mode: denseMode,
      }),
    }),

  getCorpusCodes: () => requestJson("/api/v1/corpus/codes"),

  getCorpusArticles: ({
    lawCode = "",
    q = "",
    limit = 40,
    offset = 0,
  }: {
    lawCode?: string;
    q?: string;
    limit?: number;
    offset?: number;
  }) => {
    const params = new URLSearchParams();
    if (lawCode) params.set("law_code", lawCode);
    if (q) params.set("q", q);
    params.set("limit", String(limit));
    params.set("offset", String(offset));
    return requestJson(`/api/v1/corpus/articles?${params.toString()}`);
  },

  getArticleById: (articleId: string) =>
    requestJson(`/api/v1/corpus/articles/${encodeURIComponent(articleId)}`),

  lookupStatute: ({
    articleNumber,
    lawCode = "",
    context = "",
  }: {
    articleNumber: number;
    lawCode?: string;
    context?: string;
  }) => {
    const params = new URLSearchParams();
    params.set("article_number", String(articleNumber));
    if (lawCode) params.set("law_code", lawCode);
    if (context) params.set("context", context.slice(0, 500));
    return requestJson(`/api/v1/corpus/lookup?${params.toString()}`);
  },

  getCurriculumChapters: () => requestJson("/api/v1/curriculum/chapters"),

  searchCurriculum: (q: string, topK = 5) =>
    requestJson(`/api/v1/curriculum/search?q=${encodeURIComponent(q)}&top_k=${topK}`),

  verifyPreprocess: (query: string) =>
    requestJson("/api/v1/verify/preprocess", {
      method: "POST",
      body: JSON.stringify({ query }),
    }),

  verifyInheritance: (query: string, slotsOverride: Record<string, unknown> | null = null) =>
    requestJson("/api/v1/verify/inheritance", {
      method: "POST",
      body: JSON.stringify({
        query,
        ...(slotsOverride ? { slots_override: slotsOverride } : {}),
      }),
    }),

  verifyInheritanceV2: (caseState: InheritanceCaseState, patches: PatchOperation[] = []) =>
    requestJson("/api/v1/verify/inheritance", {
      method: "POST",
      body: JSON.stringify({
        case_state: caseState,
        patches,
      }),
    }),

  verifyCriminalAge: (query: string) =>
    requestJson("/api/v1/verify/criminal-age", {
      method: "POST",
      body: JSON.stringify({ query }),
    }),

  verifyCriminalAgeV2: (structuredInput: CriminalAgeInput) =>
    requestJson("/api/v1/verify/criminal-age", {
      method: "POST",
      body: JSON.stringify({ structured_input: structuredInput }),
    }),

  verifyGuardrail: ({
    text,
    query = "",
    archetype = "",
  }: {
    text: string;
    query?: string;
    archetype?: string;
  }) =>
    requestJson("/api/v1/verify/guardrail", {
      method: "POST",
      body: JSON.stringify({ text, query, archetype }),
    }),
};
