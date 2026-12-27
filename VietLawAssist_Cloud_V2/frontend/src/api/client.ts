import { checkCitations } from "../context/textbook.ts";
import { sharedApiCache } from "./cache.ts";
import { getSessionKey } from "./session.ts";
import type {
  ApiError,
  ClauseNumber,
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
  LegalUpdate,
  Chapter,
  Unit,
  Hit,
  ChatProgress,
  ChatResult,
  Provenance,
  Telemetry,
  StatuteArticle,
  CaseAction,
  FollowUpMode,
  StreamErrorPayload,
  SymbolicAnchor,
  WhatIfRequest,
  WhatIfResponse,
} from "./types";

const invalid = () => new Error("Phản hồi không đúng định dạng. Hãy kiểm tra kết nối với VietLaw.");
const interrupted = () => new Error("Chưa nhận đủ lời giải. Máy chủ có thể đã lưu lượt này.");
function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const replayErrors = new Map([
  ["request_id_conflict", {status: 409, message: "Mã lượt này gắn với một câu hỏi khác. Hãy mở bài mới."}],
  ["request_id_expired", {status: 410, message: "Lượt này đã hết hạn lưu. Hãy mở bài mới."}],
  ["request_interrupted", {status: 409, message: "Máy chủ đã ghi nhận lượt bị gián đoạn. Kiểm tra lịch sử trước khi mở bài mới."}],
  ["request_in_progress", {status: 429, message: "Máy chủ đang xử lý hoặc lưu lượt trước. Vui lòng chờ rồi thử lại."}],
  ["request_storage_unconfirmed", {status: 503, message: "Máy chủ chưa xác nhận lưu lượt. Hãy kiểm tra lại lịch sử."}],
  ["chat_interrupted", {status: 500, message: "Máy chủ chưa hoàn tất lượt này. Hãy kiểm tra lịch sử."}],
  ["auth_required", {status: 401, message: "Vui lòng đăng nhập hoặc đăng ký tài khoản để gửi câu hỏi AI."}],
  ["insufficient_credits", {status: 402, message: "Ví lượt hỏi không đủ. Vui lòng nâng cấp gói hoặc nạp thêm lượt."}],
  ["plan_upgrade_required", {status: 403, message: "Gói tài khoản hiện tại chưa mở khóa tính năng này. Vui lòng nâng cấp gói."}],
  ["model_disabled", {status: 503, message: "Mô hình hoặc tính năng này đang tạm tắt bởi quản trị viên."}],
  ["account_locked", {status: 403, message: "Tài khoản của bạn đã bị khóa bởi quản trị viên."}],
  ["maintenance_mode", {status: 503, message: "Hệ thống AI đang tạm bảo trì. Vui lòng thử lại sau."}],
]);
export function describeError(error: unknown): string {
  const e = error as ApiError;
  const known = e?.code && replayErrors.get(e.code);
  if (known) return known.message;
  const delay = Number(e?.retryAfter);
  switch (e?.status) {
    case 401:
      return e?.message && !e.message.startsWith("HTTP ") ? e.message : "Bạn chưa đăng nhập. Hãy đăng nhập để tiếp tục.";
    case 402:
      return e?.message && !e.message.startsWith("HTTP ") ? e.message : "Ví lượt hỏi đã hết. Vui lòng nâng cấp gói hoặc liên hệ quản trị viên để nạp thêm.";
    case 403:
      return e?.message && !e.message.startsWith("HTTP ") ? e.message : "Bạn chưa có quyền truy cập. Hãy kiểm tra phiên đăng nhập.";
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
      if (e?.status) return "Hệ thống đang tạm bận hoặc gặp sự cố kết nối. Vui lòng thử lại sau ít phút.";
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
    const method = (options.method ?? "GET").toUpperCase();
    const isMutating = method === "POST" || method === "PATCH" || method === "PUT" || method === "DELETE";
    const baseHeaders = Object.fromEntries(new Headers(options.headers));
    const mergedHeaders: Record<string, string> = {
      ...baseHeaders,
      ...(isMutating && !baseHeaders["x-requested-with"] ? { "X-Requested-With": "VietLawWeb" } : {}),
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    };
    const res = await fetch(url, {
      ...options,
      signal: ctrl.signal,
      headers: Object.keys(mergedHeaders).length ? mergedHeaders : options.headers,
    });
    if (!res.ok) {
      const err: ApiError = new Error("HTTP " + res.status);
      err.status = res.status;
      err.retryAfter = res.headers.get("Retry-After");
      if (url === "/health/ready" && res.status === 503)
        err.payload = await res.json().catch(() => null);
      if ((url === "/api/v1/chat" || url === "/api/v1/chat/compare") && [401, 402, 403, 409, 410, 429, 503].includes(res.status)
          && res.headers.get("Content-Type")?.startsWith("application/json")) {
        const error: unknown = await res.json().catch(() => null);
        if (object(error)) {
          if (typeof error.code === "string") err.code = error.code;
          if (typeof error.detail === "string") err.message = error.detail;
        }
      }
      if (err.code === "plan_upgrade_required" && typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("vietlaw:plan-upgrade"));
      }
      if (res.status === 401 && err.code !== "auth_required" && typeof window !== "undefined") {
        window.dispatchEvent(new Event("vietlaw:expired"));
      }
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
  followUpMode?: FollowUpMode;
  signal?: AbortSignal;
  timeoutMs?: number;
  requestId?: string;
  asOf?: string;
  onProgress?: (progress: ChatProgress) => void;
  onDelta?: (chunk: string) => void;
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
  let lastProgressMs = -1;
  let seenProgress = false;
  function acceptRequest(id: unknown) {
    if (id != null && (typeof id !== "string" || (params.requestId && id !== params.requestId)))
      throw invalid();
  }
  function progress(event: unknown) {
    if (!object(event)) return;
    acceptRequest(event.request_id);
    const {stage, message, elapsed_ms, request_id} = event;
    if (answer !== undefined || telemetry || error ||
        typeof stage !== "string" || !stage.trim() ||
        typeof message !== "string" || !message.trim()) return;
    const elapsed = typeof elapsed_ms === "number" && Number.isFinite(elapsed_ms) && elapsed_ms >= 0
      ? elapsed_ms : undefined;
    if (elapsed !== undefined && elapsed < lastProgressMs) return;
    lastProgressMs = elapsed ?? lastProgressMs;
    seenProgress = true;
    params.onProgress?.({
      stage: stage.trim(),
      message: message.trim().slice(0, 240),
      elapsed_ms: elapsed,
      request_id: typeof request_id === "string" ? request_id : undefined,
    });
  }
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
    acceptRequest(event.request_id);
    switch (event.type) {
      case "progress":
        progress(event.data ?? event);
        break;
      case "provenance":
        if (!object(event.data)) throw invalid();
        acceptRequest(event.data.request_id);
        acceptSession(event.data.session_id);
        if (telemetry?.final_provenance) break;
        provenance = event.data;
        if (!seenProgress) params.onStage?.("Đã nhận thông tin nguồn, đang chờ lời giải");
        break;
      case "symbolic_anchor":
        anchor = event;
        if (!seenProgress) params.onStage?.("Đã nhận kết quả kiểm tra, đang chờ lời giải");
        break;
      case "answer":
        if (answer !== undefined || typeof event.content !== "string") throw invalid();
        answer = event.content;
        params.onStage?.("Đang nhận kết quả cuối");
        break;
      case "delta":
        if (typeof event.content !== "string") throw invalid();
        if (event.content) params.onDelta?.(event.content);
        break;
      case "telemetry":
        if (!object(event.data) || telemetry) throw invalid();
        acceptRequest(event.data.request_id);
        telemetry = event.data;
        if (telemetry.final_provenance !== undefined) {
          if (!object(telemetry.final_provenance)) throw invalid();
          provenance = telemetry.final_provenance;
          acceptRequest(provenance.request_id);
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
        const name = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
        if (!data) continue;
        if (name === "progress") {
          let event: unknown;
          try {
            event = JSON.parse(data);
          } catch {
            throw invalid();
          }
          progress(object(event) && event.type === "progress" ? event.data ?? event : event);
          continue;
        }
        if (data.trim() === "[DONE]") {
          if (answer === undefined && error) {
            completed = true;
            const known = replayErrors.get(error.code);
            const terminal: ApiError = new Error(known?.message ?? "Máy chủ chưa trả được lời giải hoàn chỉnh.");
            terminal.status = known?.status ?? 500;
            terminal.code = known ? error.code : undefined;
            throw terminal;
          }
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

  clearSession: (sessionId: string) => {
    const key = getSessionKey(sessionId);
    return requestJson<{ deleted: boolean; session_id: string }>(
      `/api/v1/chat/session/${encodeURIComponent(sessionId)}`,
      {
        method: "DELETE",
        headers: key ? { "X-VietLaw-Session-Key": key } : undefined,
      },
    );
  },

  streamChat: (params: StreamChatParams) =>
    request(
      "/api/v1/chat",
      {
        method: "POST",
        signal: params.signal,
        body: JSON.stringify({
          query: params.query,
          request_id: params.requestId,
          as_of: params.asOf,
          session_id: params.sessionId,
          messages: params.messages,
          model_type: params.modelType ?? "cloud-v2",
          archetype_mode: params.archetypeMode ?? "AUTO",
          inheritance_case_action: params.inheritanceCaseAction ?? "auto",
          follow_up_mode: params.followUpMode ?? "none",
          stream: true,
        }),
      },
      (res) => readChat(res, params),
      params.timeoutMs ?? 180000,
    ),
  runWhatIf: (payload: WhatIfRequest) =>
    requestJson<WhatIfResponse>("/api/v1/chat/what-if", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  searchHybrid: ({
    query,
    topK = 6,
    denseMode = "auto",
  }: {
    query: string;
    topK?: number;
    denseMode?: string;
  }) =>
    requestJson<{
      results: Hit[];
      abstain?: unknown;
      search_mode?: "fts_fast" | "neural_hybrid";
    } & LegalUpdate>("/api/v1/search", {
      method: "POST",
      body: JSON.stringify({
        query,
        top_k: topK,
        dense_mode: denseMode,
      }),
    }),

  getCorpusCodes: () =>
    sharedApiCache.getOrLoad("corpus:codes", () =>
      requestJson<{ codes: { law_code: string; law_name: string; article_count: number }[] }>(
        "/api/v1/corpus/codes",
      ),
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

  getArticleById: async (articleId: string, asOf?: string) => {
    const fetchArticle = async () => {
      const suffix = asOf ? "?" + new URLSearchParams({ as_of: asOf }) : "";
      const item = await requestJson<StatuteArticle>(
        `/api/v1/corpus/articles/${encodeURIComponent(articleId)}${suffix}`,
      );
      if (asOf && item.as_of !== asOf)
        throw Error("Điều luật trả về không khớp ngày áp dụng.");
      return item;
    };
    if (asOf) return fetchArticle();
    return sharedApiCache.getOrLoad(`article:${articleId}`, fetchArticle);
  },

  lookupStatute: ({
    articleNumber,
    clause,
    point,
    asOf,
    lawCode = "",
    context = "",
  }: {
    articleNumber: number;
    clause?: ClauseNumber;
    point?: string;
    asOf?: string;
    lawCode?: string;
    context?: string;
  }) => {
    const params = new URLSearchParams();
    params.set("article_number", String(articleNumber));
    if (lawCode) params.set("law_code", lawCode);
    if (clause != null) params.set("clause_number", String(clause));
    if (point) params.set("point", point);
    if (asOf) params.set("as_of", asOf);
    if (context) params.set("context", context.slice(0, 500));
    return requestJson(`/api/v1/corpus/lookup?${params.toString()}`);
  },

  getCurriculumChapters: () =>
    sharedApiCache.getOrLoad("curriculum:chapters", () =>
      requestJson<{ chapters: Chapter[]; textbook298?: import("../context/textbook").Catalog }>("/api/v1/curriculum/chapters"),
    ),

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

  compareModels: ({
    query,
    archetypeMode = "AUTO",
    sessionId = null,
    modelKeys,
    signal,
  }: {
    query: string;
    archetypeMode?: string;
    sessionId?: string | null;
    modelKeys?: string[];
    signal?: AbortSignal;
  }) =>
    request(
      "/api/v1/chat/compare",
      {
        method: "POST",
        signal,
        body: JSON.stringify({
          query,
          archetype_mode: archetypeMode,
          session_id: sessionId,
          ...(modelKeys && modelKeys.length >= 2 ? { model_keys: modelKeys } : {}),
        }),
      },
      async (res) => (await res.json()) as import("./types").CompareResult,
      180000,
    ),

  streamCompareModels: async ({
    query,
    archetypeMode = "AUTO",
    sessionId = null,
    modelKeys,
    signal,
    onInit,
    onRetrievalDone,
    onBranchDone,
    onComplete,
    onError,
  }: {
    query: string;
    archetypeMode?: string;
    sessionId?: string | null;
    modelKeys?: string[];
    signal?: AbortSignal;
    onInit?: (payload: {
      query: string;
      mode: string;
      branches: import("./types").CompareBranchStub[];
    }) => void;
    onRetrievalDone?: (payload: { mode: string; evidence_count?: number }) => void;
    onBranchDone?: (side: import("./types").CompareSide) => void;
    onComplete?: (result: import("./types").CompareResult) => void;
    onError?: (detail: string) => void;
  }): Promise<import("./types").CompareResult> => {
    return request(
      "/api/v1/chat/compare",
      {
        method: "POST",
        signal,
        body: JSON.stringify({
          query,
          archetype_mode: archetypeMode,
          session_id: sessionId,
          stream: true,
          ...(modelKeys && modelKeys.length >= 2 ? { model_keys: modelKeys } : {}),
        }),
      },
      async (res) => {
        const ct = (res.headers.get("content-type") || "").toLowerCase();
        if (!ct.includes("text/event-stream") || !res.body) {
          const json = (await res.json()) as import("./types").CompareResult;
          const sides = json.results && json.results.length >= 2 ? json.results : [json.left_7b, json.right_14b];
          onInit?.({
            query: json.query,
            mode: json.mode,
            branches: sides.map((s) => ({
              model_key: s.model_key,
              model_label: s.model_label,
              prompt_format: s.prompt_format,
            })),
          });
          onRetrievalDone?.({ mode: json.mode });
          for (const s of sides) onBranchDone?.(s);
          onComplete?.(json);
          return json;
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let finalResult: import("./types").CompareResult | undefined;

        const dispatchFrame = (raw: string) => {
          const lines = raw.split(/\r?\n/);
          let eventName = "message";
          const dataParts: string[] = [];
          for (const line of lines) {
            if (!line.trim() || line.startsWith(":")) continue;
            if (line.startsWith("event:")) {
              eventName = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              dataParts.push(line.slice(5).trim());
            }
          }
          if (!dataParts.length) return;
          const payload = JSON.parse(dataParts.join("\n"));
          switch (eventName) {
            case "compare_init":
              onInit?.(payload);
              break;
            case "retrieval_done":
              onRetrievalDone?.(payload);
              break;
            case "branch_done":
              onBranchDone?.(payload as import("./types").CompareSide);
              break;
            case "compare_complete":
              finalResult = payload as import("./types").CompareResult;
              onComplete?.(finalResult);
              break;
            case "compare_error": {
              const detail =
                typeof payload?.detail === "string"
                  ? payload.detail
                  : "Tính năng so sánh mô hình tạm thời gián đoạn. Vui lòng thử lại sau ít phút.";
              onError?.(detail);
              throw new Error(detail);
            }
            default:
              break;
          }
        };

        try {
          for (;;) {
            const { value, done } = await reader.read();
            buffer += decoder.decode(value, { stream: !done });
            const frames = buffer.split(/\r?\n\r?\n/);
            buffer = frames.pop()!;
            for (const raw of frames) {
              dispatchFrame(raw);
            }
            if (done) break;
          }
          if (buffer.trim()) dispatchFrame(buffer);
        } finally {
          void reader.cancel().catch(() => {});
        }
        if (!finalResult) {
          throw new Error("Phiên so sánh kết thúc bất ngờ trước khi hoàn tất.");
        }
        return finalResult;
      },
      240000,
    );
  },
};
