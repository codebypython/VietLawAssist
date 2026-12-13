import { checkCitations } from "../context/textbook.ts";
import type {
  ApiError,
  Features,
  Audit,
  PrepReport,
  AgeReport,
  EstateReport,
  CriminalAgeInput,
  FeedbackPayload,
  HealthReadyResponse,
  InheritanceCaseState,
  ModelStatusResponse,
  PatchOperation,
  ArticleList,
  Chapter,
  Unit,
  Hit,
  ChatResult,
  Provenance,
  Telemetry,
  StatuteArticle,
  CaseAction,
  StreamErrorPayload,
  SymbolicAnchor,
} from "./types";

const invalid = () => new Error("Phản hồi không đúng định dạng. Hãy kiểm tra kết nối với VietLaw.");
const interrupted = () => new Error("Chưa nhận đủ lời giải. Máy chủ có thể đã lưu lượt này.");
function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
export function describeError(error: unknown): string {
  const e = error as ApiError;
  const delay = Number(e?.retryAfter);
  switch (e?.status) {
    case 401:
    case 403:
      return "Bạn chưa có quyền truy cập. Hãy kiểm tra phiên đăng nhập.";
    case 404:
    case 410:
      return "Không tìm thấy dữ liệu hoặc phiên đã hết hạn.";
    case 409:
      return "Phiên có thay đổi. Kiểm tra lịch sử trước khi gửi lại hoặc mở bài mới.";
    case 422:
    case 400:
      return "Dữ liệu không hợp lệ. Kiểm tra đề và dạng bài đã chọn.";
    case 429:
      return (
        "Quá nhiều yêu cầu. " +
        (delay > 0 ? "Thử lại sau " + delay + " giây." : "Vui lòng thử lại sau.")
      );
    default:
      if (e?.status === 413) return "Đề quá dài. Hãy chia thành từng câu nhỏ hơn.";
      if (e?.status) return "Dịch vụ chưa sẵn sàng (HTTP " + e.status + "). Thử lại sau.";
      if (e instanceof Error && e.name === "Error") return e.message;
      return "Không kết nối được với VietLaw. Kiểm tra mạng và thử lại.";
  }
}
async function request<T>(
  url: string,
  options: RequestInit,
  consume: (response: Response) => Promise<T>,
  timeoutMs = 20000,
) {
  const ctrl = new AbortController();
  const abort = () => ctrl.abort();
  if (options.signal?.aborted) abort();
  options.signal?.addEventListener("abort", abort, { once: true });
  const timer = setTimeout(
    () => ctrl.abort(new DOMException("timeout", "TimeoutError")),
    timeoutMs,
  );
  try {
    const res = await fetch(url, {
      ...options,
      signal: ctrl.signal,
      headers: options.body
        ? { ...Object.fromEntries(new Headers(options.headers)), "Content-Type": "application/json" }
        : options.headers,
    });
    if (!res.ok) {
      const err: ApiError = new Error("HTTP " + res.status);
      err.status = res.status;
      if (res.status === 401 && typeof window !== "undefined") {
        window.dispatchEvent(new Event("vietlaw:expired"));
      }
      err.retryAfter = res.headers.get("Retry-After");
      if (url === "/health/ready" && res.status === 503)
        err.payload = await res.json().catch(() => null);
      throw err;
    }
    return await consume(res);
  } catch (e) {
    if (ctrl.signal.reason?.name === "TimeoutError")
      throw new Error("Đã hết thời gian chờ. Kiểm tra kết nối trước khi thử lại.");
    throw e;
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", abort);
  }
}
export function requestJson<T = Record<string, unknown>>(
  url: string, options: RequestInit = {}, checkHeaders?: (headers: Headers) => void,
) {
  return request(url, options, async (res) => {
    checkHeaders?.(res.headers);
    if (!res.headers.get("Content-Type")?.toLowerCase().startsWith("application/json"))
      throw invalid();
    const data: unknown = await res.json().catch(() => null);
    if (!object(data)) throw invalid();
    return data as T;
  });
}
export interface StreamChatParams {
  query: string;
  sessionId: string | null;
  messages: { role: string; content: string }[];
  modelType?: string;
  archetypeMode?: string;
  inheritanceCaseAction?: CaseAction;
  signal?: AbortSignal;
  timeoutMs?: number;
  onSession?: (id: string) => void;
  onStage?: (stage: string) => void;
}

// The terminal event commits the answer. Let fetch finish the HTTP body so Chromium
// can reuse the connection. Bound both the time and work for a misbehaving peer.
async function finishBody(reader: ReadableStreamDefaultReader<Uint8Array>) {
  const cancel = () => void reader.cancel().catch(() => {});
  const timer = setTimeout(cancel, 1000);
  try {
    for (let i = 0; i < 8; i++) {
      const { done } = await reader.read();
      if (done) return;
    }
    cancel();
  } catch {
    // A transport error after [DONE] cannot change the accepted turn.
  } finally {
    clearTimeout(timer);
    reader.releaseLock();
  }
}

// Publish an atomic turn only after the final answer, telemetry and end marker.
async function readChat(res: Response, params: StreamChatParams): Promise<ChatResult> {
  if (!res.body || !res.headers.get("Content-Type")?.toLowerCase().startsWith("text/event-stream"))
    throw invalid();
  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let buffer = "",
    answer: string | undefined,
    provenance: Provenance | undefined,
    telemetry: Telemetry | undefined;
  let anchor: SymbolicAnchor | undefined, error: StreamErrorPayload | undefined;
  let sid: string | undefined;
  let completed = false;
  function acceptSession(id: unknown) {
    if (id === undefined) return;
    if (
      typeof id !== "string" ||
      !id.trim() ||
      (sid && id !== sid) ||
      (params.sessionId && id !== params.sessionId)
    )
      throw invalid();
    sid = id;
    params.onSession?.(sid);
  }
  function frame(payload: string) {
    let event: unknown;
    try {
      event = JSON.parse(payload);
    } catch {
      throw invalid();
    }
    if (!object(event) || typeof event.type !== "string") throw invalid();
    switch (event.type) {
      case "provenance":
        if (!object(event.data)) throw invalid();
        acceptSession(event.data.session_id);
        if (telemetry?.final_provenance) break;
        provenance = event.data;
        params.onStage?.("Đã nhận thông tin nguồn, đang chờ lời giải");
        break;
      case "symbolic_anchor":
        anchor = event;
        params.onStage?.("Đã nhận kết quả kiểm tra, đang chờ lời giải");
        break;
      case "answer":
        if (answer !== undefined || typeof event.content !== "string") throw invalid();
        answer = event.content;
        params.onStage?.("Đang nhận kết quả cuối");
        break;
      case "telemetry":
        if (!object(event.data) || telemetry) throw invalid();
        telemetry = event.data;
        if (telemetry.final_provenance !== undefined) {
          if (!object(telemetry.final_provenance)) throw invalid();
          provenance = telemetry.final_provenance;
          acceptSession(provenance.session_id);
        }
        break;
      case "error":
        error = {
          code: typeof event.code === "string" ? event.code : "STREAM_ERROR",
          retryable: event.retryable === true,
        };
        break;
      case "think":
        break;
      default:
        throw invalid();
    }
  }
  try {
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop()!;
      for (const raw of frames) {
        const lines = raw.split(/\r?\n/).filter((l) => !l.startsWith(":") && l.trim());
        if (!lines.length) continue;
        const data = lines
          .filter((l) => l.startsWith("data:"))
          .map((l) => l.slice(5).trimStart())
          .join("\n");
        if (data.trim() === "[DONE]") {
          if (answer === undefined || !telemetry || !provenance || !sid) throw interrupted();
          if (provenance.textbook298) await checkCitations(provenance,answer);
          completed = true;
          return { answer, anchor, provenance, telemetry, error, sessionId: sid };
        }
        frame(data);
      }
      if (done) throw interrupted();
    }
  } finally {
    if (completed) void finishBody(reader);
    else {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }
}

export function serviceState(health: HealthReadyResponse): boolean | "demand" {
  if (health.ready) return true;
  return health.sessions_db?.ok &&
    health.corpus_db?.ok &&
    health.cloud_llm?.ready === false &&
    health.cloud_llm.detail?.includes("chạy theo yêu cầu")
    ? "demand"
    : false;
}

export const apiClient = {
  getHealth: () => requestJson<{ features?: Features }>("/health", { cache: "no-store" }),
  getHealthLive: () => requestJson("/health/live"),
  getHealthReady: () =>
    requestJson<HealthReadyResponse>("/health/ready").catch((error: ApiError) => {
      const health = error.payload as HealthReadyResponse | undefined;
      if (error.status === 503 && health?.ready === false) {
        return health;
      }
      throw error;
    }),
  getModelStatus: () => requestJson<ModelStatusResponse>("/api/v1/model/status"),
  submitFeedback: (payload: FeedbackPayload) =>
    requestJson<{ status: string; feedback_id: number }>("/api/v1/feedback", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  clearSession: (sessionId: string) =>
    requestJson<{ deleted: boolean; session_id: string }>(
      `/api/v1/chat/session/${encodeURIComponent(sessionId)}`,
      {
        method: "DELETE",
      },
    ),

  streamChat: (params: StreamChatParams) =>
    request(
      "/api/v1/chat",
      {
        method: "POST",
        signal: params.signal,
        body: JSON.stringify({
          query: params.query,
          session_id: params.sessionId,
          messages: params.messages,
          model_type: params.modelType ?? "cloud-v2",
          archetype_mode: params.archetypeMode ?? "AUTO",
          inheritance_case_action: params.inheritanceCaseAction ?? "auto",
          stream: true,
        }),
      },
      (res) => readChat(res, params),
      params.timeoutMs ?? 180000,
    ),
  searchHybrid: ({
    query,
    topK = 6,
    denseMode = "auto",
  }: {
    query: string;
    topK?: number;
    denseMode?: string;
  }) =>
    requestJson<{ results: Hit[] }>("/api/v1/search", {
      method: "POST",
      body: JSON.stringify({
        query,
        top_k: topK,
        dense_mode: denseMode,
      }),
    }),

  getCorpusCodes: () =>
    requestJson<{ codes: { law_code: string; law_name: string; article_count: number }[] }>(
      "/api/v1/corpus/codes",
    ),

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
    return requestJson<ArticleList>(`/api/v1/corpus/articles?${params.toString()}`);
  },

  getArticleById: (articleId: string) =>
    requestJson<StatuteArticle>(`/api/v1/corpus/articles/${encodeURIComponent(articleId)}`),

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

  getCurriculumChapters: () => requestJson<{ chapters: Chapter[]; textbook298?: import("../context/textbook").Catalog }>("/api/v1/curriculum/chapters"),

  searchCurriculum: (q: string, topK = 5, book = false, signal?: AbortSignal) =>
    requestJson<{ results: Unit[] }>(
      `/api/v1/curriculum/search?q=${encodeURIComponent(q)}&top_k=${topK}${book ? "&source=textbook_2023" : ""}`,
      {signal},
    ),

  verifyPreprocess: (query: string) =>
    requestJson<PrepReport>("/api/v1/verify/preprocess", {
      method: "POST",
      body: JSON.stringify({ query }),
    }),

  verifyInheritance: (query: string, slotsOverride: Record<string, unknown> | null = null) =>
    requestJson<EstateReport>("/api/v1/verify/inheritance", {
      method: "POST",
      body: JSON.stringify({
        query,
        ...(slotsOverride ? { slots_override: slotsOverride } : {}),
      }),
    }),

  verifyInheritanceV2: (caseState: InheritanceCaseState, patches: PatchOperation[] = []) =>
    requestJson<EstateReport>("/api/v1/verify/inheritance", {
      method: "POST",
      body: JSON.stringify({
        case_state: caseState,
        patches,
      }),
    }),

  verifyCriminalAge: (query: string) =>
    requestJson<AgeReport>("/api/v1/verify/criminal-age", {
      method: "POST",
      body: JSON.stringify({ query }),
    }),

  verifyCriminalAgeV2: (structuredInput: CriminalAgeInput) =>
    requestJson<AgeReport>("/api/v1/verify/criminal-age", {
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
    requestJson<Audit>("/api/v1/verify/guardrail", {
      method: "POST",
      body: JSON.stringify({ text, query, archetype }),
    }),
};
