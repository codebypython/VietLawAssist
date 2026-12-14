import type { ChatInterpretation, ChatMetadata, EvidenceCoverage, InterpretedFact } from "../api/types";

const object = (value: unknown): value is Record<string, unknown> =>
  Boolean(value && typeof value === "object" && !Array.isArray(value));
const text = (value: unknown, max = 240) =>
  typeof value === "string" && value.trim() ? value.trim().slice(0, max) : undefined;
const amount = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : undefined;
const count = (value: unknown) =>
  Number.isSafeInteger(value) ? amount(value) : undefined;
const list = (value: unknown) =>
  Array.isArray(value)
    ? value.slice(0, 24).flatMap((entry) => {
        const name = text(entry, 480);
        return name ? [name] : [];
      })
    : [];

function fact(label: unknown, value: unknown, status?: unknown, spans?: unknown, savedOrigin?: unknown): InterpretedFact[] {
  const name = text(label, 100);
  const state = text(status, 80);
  const unknown = value == null && state && ["not_stated", "ambiguous", "invalid"].includes(state);
  const content = unknown ? null
    : typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value)) ? value
    : Array.isArray(value) ? list(value).join(", ") || undefined : text(value, 480);
  const fromPrevious = savedOrigin === true || status === "carry_forward" ||
    (Array.isArray(spans) && spans.length > 0 && spans.every((span) => object(span) && span.source === "previous"));
  return name && content !== undefined ? [{ label: name, value: content, status: state, fromPrevious }] : [];
}
function demands(raw: unknown) {
  if (!Array.isArray(raw)) return [];
  return raw.slice(0, 24).flatMap((entry) => {
    if (!object(entry)) return list([entry]);
    const spanText = object(entry.span) ? entry.span.text : undefined;
    return list([entry.question ?? entry.text ?? spanText ?? entry.summary ?? entry.intent]);
  });
}

function interpretation(raw: unknown): ChatInterpretation | undefined {
  if (!object(raw)) return;
  const facts = Array.isArray(raw.facts)
    ? raw.facts.slice(0, 24).flatMap((entry) => object(entry)
        ? fact(entry.label ?? entry.key ?? entry.name ?? entry.field, entry.value, entry.status, entry.spans, entry.fromPrevious)
        : [])
    : object(raw.facts)
      ? Object.entries(raw.facts).slice(0, 24).flatMap(([key, entry]) =>
          object(entry) ? fact(entry.label ?? key, entry.value, entry.status, entry.spans, entry.fromPrevious) : fact(key, entry))
      : [];
  const data = {
    mode: text(raw.mode, 50),
    intent: text(raw.intent),
    summary: text(raw.summary, 480),
    facts,
    assumptions: list(raw.assumptions),
    sub_questions: demands(raw.sub_questions ?? raw.demands),
  };
  if (data.mode || data.intent || data.summary || facts.length ||
      data.assumptions.length || data.sub_questions.length) return data;
}

function coverage(raw: unknown): EvidenceCoverage | undefined {
  if (!object(raw)) return;
  const data = {
    packed: count(raw.packed ?? raw.packed_count),
    total: count(raw.total ?? raw.retrieved_count ?? raw.available),
    required: count(raw.required_total ?? raw.required ?? raw.required_count),
    available: count(raw.required_retained ?? raw.kept_required_count ??
      (raw.total != null ? raw.available : undefined)),
    missing: list(raw.missing_ids ?? raw.missing ?? raw.missing_required),
  };
  if ([data.packed, data.total, data.required, data.available].some((v) => v !== undefined) ||
      data.missing.length) return data;
}

export function validRequestId(value: unknown): string | undefined {
  return typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value)
    ? value : undefined;
}

export function createRequestId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (v) => v.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

export function publicChatMetadata(raw: unknown): ChatMetadata {
  if (!object(raw)) return {};
  const timings = object(raw.stage_timings_ms)
    ? Object.entries(raw.stage_timings_ms).slice(0, 20).flatMap(([key, value]) => {
        const millis = amount(value);
        return /^[a-zA-Z][a-zA-Z_0-9-]{0,39}$/.test(key) && millis !== undefined
          ? [[key, millis] as const] : [];
      })
    : [];
  return {
    request_id: validRequestId(raw.request_id),
    interpretation: interpretation(raw.interpretation),
    evidence_coverage: coverage(raw.evidence_coverage),
    model_revision: text(raw.model_revision, 100),
    adapter_id: raw.adapter_id === null ? null : text(raw.adapter_id, 100),
    stage_timings_ms: timings.length ? Object.fromEntries(timings) : undefined,
    repaired: typeof raw.repaired === "boolean" ? raw.repaired : undefined,
    fallback_reason: text(raw.fallback_reason, 80),
  };
}
