import { legalUpdate } from "./legal-update.ts";
import type {
  CaseAction,
  ChatResult,
  CompareSide,
  CompareProgress,
  CompareResult,
  Hit,
  SymbolicAnchor,
  Provenance,
  Telemetry,
} from "../api/types";

import { evidenceOnly, modelUse, sourceMismatch } from "./answer-origin.ts";
import { bookTrace } from "./textbook.ts";
import { parseClauseNumber } from "./article-lookup.ts";
import { publicChatMetadata, validRequestId } from "./chat-metadata.ts";
import { examMetadata } from "./exam-response.ts";

export const previousKey = "vietlaw_cloud_v2_sessions";
export const currentKey =
  previousKey + "_v3" + (typeof __MOCK__ !== "undefined" && __MOCK__ ? "_mock" : "");
export type Turn = {
  id: string;
  query: string;
  mode: string;
  action: CaseAction;
  state: "waiting" | "failed" | "done";
  stage?: string;
  notice?: string;
  startedAt?: number;
  requestId?: string;
  expired?: boolean;
  answer?: string;
  compareResult?: CompareResult;
  compareProgress?: CompareProgress;
  modelType?: string;
  anchor?: SymbolicAnchor;
  provenance?: Provenance;
  telemetry?: Telemetry;
  rating?: 1 | -1;
  sessionId?: string;
};
export type Session = {
  id: string;
  serverId?: string;
  recordId?: number;
  expiresAt?: string;
  title: string;
  pinned: boolean;
  custom: boolean;
  draft: string;
  mode: string;
  action: CaseAction;
  turns: Turn[];
};
export function titleFrom(text: string) {
  const short = text.trim().replace(/\s+/g, " ");
  return short.length > 56 ? short.slice(0, 55).replace(/\s+\S*$/, "") + "…" : short;
}
export function localId() {
  // A private HTTP host may offer getRandomValues without randomUUID.
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) =>
    v.toString(16).padStart(2, "0"),
  ).join("");
}
export function fresh(draft = ""): Session {
  return {
    id: localId(),
    title: draft ? "Nháp · " + titleFrom(draft) : "Bài mới",
    draft,
    mode: "AUTO",
    action: "auto",
    pinned: false,
    custom: false,
    turns: [],
  };
}
const string = (v: unknown) => (typeof v === "string" ? v : undefined);
const list = (v: unknown) =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
const number = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : undefined);
const action = (v: unknown): CaseAction => (v === "continue" || v === "new" ? v : "auto");
function hits(raw?: Hit[]) {
  return Array.isArray(raw)
    ? raw.filter(Boolean).map((h) => ({
        as_of: string(h.as_of),
        clause_number: parseClauseNumber(h.clause_number),
        effective_date: string(h.effective_date),
        document_number: string(h.document_number),
        as_of_status: string(h.as_of_status),
        applicability_note: string(h.applicability_note),
        is_active: typeof h.is_active === "boolean" ? h.is_active : number(h.is_active),
        verification_source: string(h.verification_source),
        verification_status: string(h.verification_status),
        source_doc: string(h.source_doc),
        source_url: string(h.source_url),
        license: string(h.license),
        page: number(h.page),
        page_verified: h.page_verified === true,
        edition: string(h.edition),
        author: string(h.author),
        doc_id: string(h.doc_id),
        doc_type: string(h.doc_type),
        article_id: string(h.article_id),
        article_number: number(h.article_number),
        law_code: string(h.law_code),
        law_name: string(h.law_name),
        chapter: string(h.chapter),
        title: string(h.title),
        content: string(h.content),
        deprecation_warning: string(h.deprecation_warning),
      }))
    : [];
}
const publicColumns = new Set([
  "name",
  "heir",
  "heir_name",
  "heir_id",
  "estate_owner",
  "amount_vnd",
  "share",
  "relation",
  "exact_fraction",
  "forced_heir_644_topup_vnd",
  "subject_name",
  "age_years",
  "article_number",
  "clause_number",
  "reason",
  "assessment_scope",
  "age_requirement_met",
  "liable_for_criminal_responsibility",
  "in_art_12_clause_2_catalog",
  "art_417_applied",
  "art_417_rule",
  "max_penalty_years",
  "maximum_label",
  "source_clause_path",
  "severity_resolved",
  "Người hưởng",
  "Số tiền (đồng)",
]);
function table(raw: unknown) {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((row) => row && typeof row === "object")
    .map((row) =>
      Object.fromEntries(
        Object.entries(row).filter(
          ([key, value]) =>
            publicColumns.has(key) &&
            (value === null || ["string", "number", "boolean"].includes(typeof value)),
        ),
      ),
    );
}
function proof(a?: SymbolicAnchor) {
  if (!a || typeof a !== "object") return;
  return {
    mode: string(a.mode),
    status: string(a.status),
    verdict: string(a.verdict),
    arithmetic_steps: list(a.arithmetic_steps),
    state_escheat_622_vnd: number(a.state_escheat_622_vnd),
    structured_table: table(a.structured_table),
    assumptions: list(a.assumptions),
    citations: list(a.citations),
    scenarios: Array.isArray(a.scenarios)
      ? a.scenarios.filter(Boolean).map((s) => ({
          condition: string(s.condition) ?? "",
          structured_table: table(s.structured_table),
        }))
      : [],
  };
}

function sanitizeCompareSide(raw: unknown): CompareSide | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const s = raw as Record<string, unknown>;
  const modelKey = string(s.model_key);
  const answer = string(s.answer);
  if (!modelKey || answer === undefined) return undefined;
  return {
    model_key: modelKey,
    model_name: string(s.model_name) ?? modelKey,
    model_label: string(s.model_label) ?? modelKey,
    prompt_format: string(s.prompt_format),
    mode: string(s.mode) ?? "AUTO",
    status: s.status === "abstain" || s.status === "error" ? s.status : "answer",
    symbolic_status: string(s.symbolic_status) ?? "NOT_APPLICABLE",
    repaired: Boolean(s.repaired),
    answer,
    error_detail: string(s.error_detail),
    latency_ms: number(s.latency_ms) ?? 0,
    verified_citations_count: number(s.verified_citations_count) ?? 0,
    total_citations_count: number(s.total_citations_count) ?? 0,
    unverified_citations: list(s.unverified_citations),
    citations: Array.isArray(s.citations)
      ? s.citations.filter((c): c is NonNullable<CompareSide["citations"]>[number] => Boolean(c && typeof c === "object"))
      : [],
  };
}

function sanitizeCompareResult(raw?: CompareResult): CompareResult | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const left = sanitizeCompareSide(raw.left_7b);
  const right = sanitizeCompareSide(raw.right_14b);
  const results = Array.isArray(raw.results)
    ? raw.results.map(sanitizeCompareSide).filter((x): x is CompareSide => Boolean(x))
    : undefined;
  const fallbackLeft = left ?? results?.[0];
  const fallbackRight = right ?? results?.[1] ?? results?.[0];
  if (!fallbackLeft || !fallbackRight) return undefined;
  return {
    query: string(raw.query) ?? "",
    mode: string(raw.mode) ?? "AUTO",
    left_7b: fallbackLeft,
    right_14b: fallbackRight,
    ...(results && results.length ? { results } : {}),
  };
}

export function publicTurn(t: Turn): Turn {
  const m = t.telemetry;
  const p = m?.final_provenance ?? t.provenance;
  const cmp = sanitizeCompareResult(t.compareResult);
  return {
    id: t.id,
    query: t.query,
    mode: string(t.mode) || "AUTO",
    state: t.state,
    action: action(t.action),
    modelType: string(t.modelType),
    notice: string(t.notice),
    expired: t.expired === true,
    sessionId: string(t.sessionId),
    requestId: validRequestId(t.requestId ?? m?.request_id ?? p?.request_id),
    rating: t.rating === 1 || t.rating === -1 ? t.rating : undefined,
    answer: string(t.answer)?.replace(
      /(?:<\{?think\b[^>]*>|\{think>)[\s\S]*?(?:<\/\{?think\s*>|$)/gi,
      "",
    ),
    ...(cmp ? { compareResult: cmp } : {}),
    anchor: proof(p?.symbolic_proof ?? m?.symbolic_proof ?? t.anchor),
    telemetry: m && {
      ...modelUse(m),
      ...publicChatMetadata(m),
      raw_llm_used: typeof m.raw_llm_used === "boolean" ? m.raw_llm_used : undefined,
      warnings: [...new Set([...list(m.warnings), ...list(p?.warnings)])],
      model_queue_ms: number(m.model_queue_ms),
      as_of: string(m.as_of),
      guardrail:
        ((m.outcome === "answer" && m.guardrail?.audit_target === undefined) ||
          m.guardrail?.audit_target === "final_answer") &&
        m.guardrail &&
        typeof m.guardrail === "object"
          ? {
              audit_target:
                m.guardrail.audit_target === "final_answer" ? "final_answer" : undefined,
              claim_entailment:
                m.guardrail.claim_entailment === "CONTRADICTED" ? "CONTRADICTED" : undefined,
              grounding_issue: Boolean(m.guardrail.grounding_issue),
              unverified:
                m.guardrail.unverified === true ||
                (Array.isArray(m.guardrail.citations) &&
                  m.guardrail.citations.some((c) => c?.verified === false)),
              citations: (Array.isArray(m.guardrail.citations) ? m.guardrail.citations : [])
                .filter(
                  (c) => c?.verified === true && c.article_id && parseClauseNumber(c.clause_number) != null,
                )
                .map((c) => ({
                  article_id: string(c.article_id),
                  verified: true,
                  clause_number: parseClauseNumber(c.clause_number),
                })),
            }
          : undefined,
      mode: string(m.mode),
      turn_id: number(m.turn_id),
      outcome: string(m.outcome),
      total_ms: number(m.total_ms),
      answer_source: string(m.answer_source),
      extraction_missing_fields: list(m.extraction_missing_fields),
    },
    provenance: p && {
      ...modelUse(p),
      ...publicChatMetadata(p),
      warnings: list(p.warnings),
      exam: examMetadata(p.exam, t.query),
      session_id: string(p.session_id),
      mode: string(p.mode),
      answer_source: string(p.answer_source),
      as_of: string(p.as_of ?? m?.as_of),
      ...legalUpdate(p),
      quick_summary:
        p.quick_summary && typeof p.quick_summary === "object"
          ? {
              verdict: string(p.quick_summary.verdict) || "",
              conclusion_type: string(p.quick_summary.conclusion_type),
              key_points: list(p.quick_summary.key_points),
              legal_basis: list(p.quick_summary.legal_basis),
            }
          : undefined,
      claim_links: Array.isArray(p.claim_links)
        ? p.claim_links
            .filter((l) => l && string(l.source_id) && string(l.quote) && string(l.claim))
            .map(({ source_id, source_type, quote, claim, clause_number, point }) => ({
              source_id,
              ...(source_type === "article" || source_type === "textbook" ? { source_type } : {}),
              quote,
              claim,
              clause_number: parseClauseNumber(clause_number),
              point: string(point),
            }))
        : [],
      missing_citations: list(p.missing_citations),
      statutory_hits: hits(p.statutory_hits),
      textbook_hits: hits(p.textbook_hits),
      ...(p.textbook298 && {
        textbook298: bookTrace(p.textbook298, t.state === "done" && !/<\{?think\b/i.test(t.answer || "") ? t.answer : undefined),
      }),
      expanded_evidence: hits(p.expanded_evidence),
      extraction_missing_fields: list(p.extraction_missing_fields),
      abstain: { should_abstain: p.abstain?.should_abstain === true },
      verified_parts: {
        textbook_ids: list(p.verified_parts?.textbook_ids),
        source_ids: list(p.verified_parts?.source_ids),
        symbolic_calculation: string(p.verified_parts?.symbolic_calculation),
      },
    },
  };
}
export function finishTurn(t: Turn, result: ChatResult): Turn {
  const failed =
    result.error ||
    ["error", "truncated", "empty"].includes(result.telemetry.outcome ?? "") ||
    !result.answer.trim();
  return publicTurn({
    ...t,
    ...result,
    state: failed ? "failed" : "done",
    notice:
      result.error?.code === "HISTORY_UNCONFIRMED"
        ? "Máy chủ chưa xác nhận đã lưu bài. Kiểm tra lịch sử trước khi gửi lại."
        : failed
          ? "Máy chủ chưa trả được lời giải hoàn chỉnh."
          : undefined,
  });
}
// A locally failed POST has no row in the account history. Keep failures
// with server IDs (and partial replies) in the sequence we must verify.
export function localFailure(turn: Turn) {
  return turn.state === "failed" && turn.telemetry?.turn_id == null && !turn.answer;
}

export function historyPrefix(turns: Turn[]) {
  return turns.filter((turn) => !localFailure(turn));
}

// Recover only a direct successor. A repeated question can have multiple
// answers and a late read from another tab must not replace the current one.
export function savedReply(
  stored: Session,
  previous: Session,
  query: string,
  lastId?: number,
  requestId?: string,
  requireRequestMatch = false,
): Turn | undefined {
  const prefix = historyPrefix(previous.turns);
  if (
    !previous.serverId ||
    stored.serverId !== previous.serverId ||
    (previous.recordId != null && stored.recordId !== previous.recordId) ||
    !Number.isSafeInteger(lastId) ||
    !lastId ||
    lastId < 1 ||
    stored.turns.length !== prefix.length + 1
  )
    return;
  for (const [index, earlier] of prefix.entries()) {
    const id = earlier.telemetry?.turn_id;
    const row = stored.turns[index];
    if (!id || id >= lastId || id !== row.telemetry?.turn_id || earlier.query !== row.query) return;
  }
  const answer = stored.turns[stored.turns.length - 1];
  if (
    answer.query !== query ||
    (requestId && (requireRequestMatch || answer.requestId) && answer.requestId !== requestId) ||
    answer.state !== "done" ||
    !answer.answer?.trim() ||
    answer.telemetry?.turn_id !== lastId ||
    ["error", "empty", "truncated"].includes(answer.telemetry?.outcome ?? "")
  )
    return;
  return answer;
}

export function priorHistory(session: Session) {
  return session.turns
    .filter(
      (t) =>
        t.state === "done" &&
        t.answer &&
        t.telemetry?.outcome !== "fallback" &&
        !evidenceOnly(t) &&
        !sourceMismatch(t),
    )
    .slice(-4)
    .flatMap((t) => [
      { role: "user", content: t.query },
      { role: "assistant", content: t.answer! },
    ]);
}
function check(value: unknown): asserts value {
  if (!value) throw new Error("invalid session");
}
type OldMessage = {
  id: string;
  role: string;
  content?: string;
  answer?: string;
  isStreaming?: boolean;
  telemetry?: Telemetry;
  provenance?: Provenance;
  symbolicAnchor?: SymbolicAnchor;
  feedbackSubmitted?: 1 | -1;
};
function migrate(messages: OldMessage[], sid: string) {
  const turns: Turn[] = [];
  for (const m of messages) {
    if (m.id === "welcome") continue;
    if (m.role === "user") {
      check(typeof m.content === "string");
      turns.push({ id: m.id, query: m.content, state: "waiting", mode: "AUTO", action: "auto" });
    } else {
      check(m.role === "assistant");
      const last = turns[turns.length - 1];
      const t =
        last?.state === "waiting"
          ? last
          : {
              id: m.id,
              query: "",
              state: "waiting" as const,
              mode: "AUTO",
              action: "auto" as const,
            };
      if (last !== t) turns.push(t);
      Object.assign(t, {
        id: m.id,
        sessionId: sid,
        answer: m.answer,
        telemetry: m.telemetry,
        provenance: m.provenance,
        anchor: m.symbolicAnchor,
        rating: m.feedbackSubmitted,
        state: m.isStreaming || !m.answer ? "waiting" : "done",
      });
    }
  }
  return turns;
}
// A read started before the last chat POST completed can arrive after it.
export function mergeSaved(local: Session, incoming: Session, lastId?: number): Session {
  const latest = local.turns[local.turns.length - 1];
  const end = incoming.turns[incoming.turns.length - 1];
  const remoteId = lastId ?? end?.telemetry?.turn_id;
  const localId = latest?.telemetry?.turn_id;
  if (latest?.state === "waiting") return local;
  let draft = local.draft;
  if (latest?.state === "failed") {
    const previous = { ...local, turns: historyPrefix(local.turns.slice(0, -1)) };
    const priorId = previous.turns[previous.turns.length - 1]?.telemetry?.turn_id;
    // A delayed read must not discard the failed turn, its message or retry controls.
    const recovered = savedReply(incoming, previous, latest.query, remoteId, latest.requestId);
    if (
      !recovered &&
      incoming.turns.length < local.turns.length &&
      (remoteId == null || priorId == null || remoteId <= priorId)
    ) return local;
    if (draft === latest.query && recovered) draft = "";
  }
  if (
    latest?.state === "done" &&
    ((localId != null && remoteId != null && localId > remoteId) ||
      (remoteId == null && local.turns.length > incoming.turns.length))
  )
    return local;
  return {
    ...incoming,
    id: local.id,
    draft,
    pinned: local.pinned,
    ...(local.custom ? { custom: true, title: local.title } : {}),
  };
}

export function restore(read: (key: string) => string | null, storageKey: string = currentKey) {
  const fallback = fresh();
  const initial = { sessions: [fallback], activeId: fallback.id, locked: false };
  try {
    const raw = read(storageKey);
    const legacy = raw === null && storageKey === currentKey && currentKey.endsWith("_v3") ? read(previousKey) : null;
    if (raw === null && legacy === null) return initial;
    const data = JSON.parse(raw ?? legacy!);
    const rows = legacy !== null ? data : data.sessions;
    check(Array.isArray(rows) && rows.length);
    const ids = new Set<string>();
    const sessions: Session[] = rows.map((s) => {
      check(string(s.id) && !ids.has(s.id) && string(s.title));
      ids.add(s.id);
      const turns: Turn[] = legacy !== null ? migrate(s.messages, s.id) : s.turns;
      check(Array.isArray(turns));
      let draft = string(s.draft) ?? "";
      const clean = turns.map((t) => {
        check(
          string(t.id) &&
            typeof t.query === "string" &&
            ["done", "waiting", "failed"].includes(t.state),
        );
        if (t.state === "waiting") {
          draft ||= t.query;
          return publicTurn({
            ...t,
            state: "failed",
            notice: "Lượt bị gián đoạn. Máy chủ có thể đã lưu câu hỏi.",
          });
        }
        check(t.state !== "done" || typeof t.answer === "string" || Boolean(t.compareResult));
        return publicTurn(t);
      });
      return {
        id: s.id,
        title: s.title,
        custom: Boolean(s.custom ?? s.isCustomTitle),
        pinned: !!s.pinned,
        mode: string(s.mode) || "AUTO",
        action: action(s.action),
        draft,
        turns: clean,
        serverId: legacy !== null ? s.id : string(s.serverId),
      };
    });
    return {
      sessions,
      activeId: ids.has(data.activeId) ? data.activeId : sessions[0].id,
      locked: false,
    };
  } catch {
    return { ...initial, locked: true };
  }
}

export function storageKeyForUser(username?: string | null): string {
  const norm = (username ?? "").trim().toLowerCase();
  return norm ? `${currentKey}::u:${encodeURIComponent(norm)}` : `${currentKey}::guest`;
}

function compactHitList(items: Hit[] | undefined, maxChars: number): Hit[] | undefined {
  if (!Array.isArray(items) || !items.length) return items;
  return items.map((h) => ({
    ...h,
    content: maxChars <= 0 ? undefined : h.content && h.content.length > maxChars ? h.content.slice(0, maxChars) + "…" : h.content,
  }));
}

export function compactSessionsForStorage(
  sessions: Session[],
  opts: { aggressive?: boolean } = {},
): Session[] {
  const aggressive = Boolean(opts.aggressive);
  return sessions.map((s, sIdx) => ({
    ...s,
    turns: s.turns.map((t, tIdx) => {
      if (!t.provenance) return t;
      const keepContentChars = aggressive && (!s.pinned && (sIdx > 2 || tIdx < s.turns.length - 1)) ? 0 : 1200;
      return {
        ...t,
        provenance: {
          ...t.provenance,
          statutory_hits: compactHitList(t.provenance.statutory_hits, keepContentChars),
          textbook_hits: compactHitList(t.provenance.textbook_hits, keepContentChars),
          expanded_evidence: aggressive
            ? undefined
            : compactHitList(t.provenance.expanded_evidence, keepContentChars),
        },
      };
    }),
  }));
}

export function serializeNotebook(sessions: Session[], activeId: string, owner?: string): string {
  return JSON.stringify({
    version: 4,
    ...(owner ? { owner } : {}),
    updatedAt: new Date().toISOString(),
    sessions,
    activeId,
  });
}

export function restoreScoped(read: (key: string) => string | null, storageKey: string) {
  return restore(read, storageKey);
}

export function exportAllHistoryJson(sessions: Session[]): string {
  const meaningful = sessions.filter((s) => s.custom || s.pinned || s.draft || s.turns.length);
  return JSON.stringify(
    {
      format: "vietlaw-history-backup-v1",
      exportedAt: new Date().toISOString(),
      sessions: meaningful.map((s) => ({
        ...s,
        serverId: undefined,
        recordId: undefined,
      })),
    },
    null,
    2,
  );
}

export function importHistoryJson(raw: string): Session[] {
  if (!raw || raw.length > 5_000_000) {
    throw new Error("Tệp sao lưu quá lớn (tối đa 5MB) hoặc trống.");
  }
  const parsed = JSON.parse(raw) as unknown;
  const rows = Array.isArray(parsed)
    ? parsed
    : parsed && typeof parsed === "object" && Array.isArray((parsed as { sessions?: unknown }).sessions)
      ? (parsed as { sessions: unknown[] }).sessions
      : null;
  if (!rows || !rows.length || rows.length > 200) {
    throw new Error("Định dạng tệp sao lưu không hợp lệ hoặc không có bài học nào.");
  }
  return rows.map((item) => {
    check(item && typeof item === "object");
    const s = item as Record<string, unknown>;
    check(string(s.title) && Array.isArray(s.turns));
    const cleanTurns: Turn[] = (s.turns as unknown[]).map((rawTurn) => {
      check(rawTurn && typeof rawTurn === "object");
      const t = rawTurn as Turn;
      check(typeof t.query === "string");
      const normalizedState = t.state === "waiting" ? "failed" : t.state === "failed" ? "failed" : "done";
      return publicTurn({
        ...t,
        id: string(t.id) ?? localId(),
        state: normalizedState,
        sessionId: undefined,
      });
    });
    return {
      id: localId(),
      title: String(s.title).slice(0, 120),
      custom: Boolean(s.custom),
      pinned: Boolean(s.pinned),
      draft: string(s.draft) ?? "",
      mode: string(s.mode) || "AUTO",
      action: action(s.action),
      turns: cleanTurns,
      // Never reuse serverId from imported backups to avoid cross-account ownership conflicts
      serverId: undefined,
    };
  });
}

export function reconcileRemoteNotebook(
  localSessions: Session[],
  localActiveId: string,
  remoteRaw: string,
  streamingIds: Set<string>,
): { sessions: Session[]; activeId: string; conflict: boolean } {
  const parsed = restore((k) => (k === currentKey ? remoteRaw : null), currentKey);
  if (parsed.locked) {
    return { sessions: localSessions, activeId: localActiveId, conflict: true };
  }
  const activeLocal = localSessions.find((s) => s.id === localActiveId);
  if (activeLocal && (streamingIds.has(activeLocal.id) || activeLocal.draft.trim())) {
    const remoteActive = parsed.sessions.find((s) => s.id === activeLocal.id);
    if (remoteActive && remoteActive.draft !== activeLocal.draft) {
      return { sessions: localSessions, activeId: localActiveId, conflict: true };
    }
  }
  const byId = new Map(parsed.sessions.map((s) => [s.id, s]));
  for (const s of localSessions) {
    if (streamingIds.has(s.id)) byId.set(s.id, s);
  }
  const merged = Array.from(byId.values());
  const nextActive = byId.has(localActiveId) ? localActiveId : parsed.activeId;
  return { sessions: merged, activeId: nextActive, conflict: false };
}

// Preserve any new work written by a second tab during a successful DELETE.
// Never merge an entire stale notebook back into localStorage.
export function reconcileDeletedSession(latest: string, removed: Session) {
  const notebook = JSON.parse(latest);
  check(Array.isArray(notebook?.sessions));
  const sessions: Session[] = notebook.sessions;
  const entry = sessions.find((row) => row.id === removed.id);
  if (!entry || entry.serverId !== removed.serverId) return latest;
  check(Array.isArray(entry.turns) && typeof entry.draft === "string");
  const rest = sessions.filter((row) => row.id !== removed.id);
  const newerTurns = entry.turns.filter((t) => !removed.turns.some((prev) => prev.id === t.id));
  const draft = entry.draft !== removed.draft ? entry.draft : "";
  if (newerTurns.length || draft) {
    const kept = fresh(draft);
    kept.turns = newerTurns.map(publicTurn);
    kept.title = "Bản lưu · " + titleFrom(draft || kept.turns[0].query);
    rest.unshift(kept);
  }
  if (!rest.length) rest.push(fresh());
  if (notebook.activeId === removed.id) notebook.activeId = rest[0].id;
  return JSON.stringify({ ...notebook, sessions: rest });
}

export type HistoryModelFilter = "ALL" | "7B" | "14B" | "COMPARE" | "BETA";

export function sessionMatchesModelFilter(session: Session, filter: HistoryModelFilter): boolean {
  if (filter === "ALL") return true;
  if (!session.turns.length) return false;
  return session.turns.some((t) => {
    const tel = t.telemetry as Record<string, unknown> | undefined;
    const modelType = String(t.modelType || tel?.model_type || "").toLowerCase();
    const modelLabel = String(tel?.model_label || "").toLowerCase();
    if (filter === "COMPARE") {
      return Boolean(t.compareResult) || modelType === "compare";
    }
    if (filter === "14B") {
      return (
        modelType === "vietlaw-14b" ||
        modelLabel.includes("14b") ||
        Boolean(t.compareResult?.results?.some((r) => r.model_key === "vietlaw-14b"))
      );
    }
    if (filter === "7B") {
      return (
        modelType === "vietlaw-7b" ||
        modelLabel.includes("7b - tiêu chuẩn") ||
        Boolean(t.compareResult?.results?.some((r) => r.model_key === "vietlaw-7b"))
      );
    }
    if (filter === "BETA") {
      return (
        /beta|3b|7b-beta/.test(modelType) ||
        modelLabel.includes("beta") ||
        Boolean(t.compareResult?.results?.some((r) => /beta|3b/.test(String(r.model_key || "").toLowerCase())))
      );
    }
    return false;
  });
}
