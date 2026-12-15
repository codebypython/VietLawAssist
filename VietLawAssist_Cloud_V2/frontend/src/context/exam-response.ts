import type { ExamPart, ExamPartStatus, ExamProvenance } from "../api/types";

const statuses: ReadonlySet<ExamPartStatus> = new Set([
  "answer", "clarification", "abstain", "error", "partial",
]);

function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function label(value: unknown, max = 96): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= max &&
    value.trim() === value && !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(value);
}

function labels(value: unknown, limit = 64): value is string[] {
  return Array.isArray(value) && value.length <= limit &&
    value.every((item) => label(item, 128)) && new Set(value).size === value.length;
}

function day(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value);
  return Number.isFinite(date.valueOf()) && date.toISOString().slice(0, 10) === value;
}

function offset(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

export function examMetadata(raw: unknown, query: string): ExamProvenance | undefined {
  if (!object(raw) || raw.version !== 1 || typeof raw.complete !== "boolean" ||
    !Array.isArray(raw.parts) || raw.parts.length < 2 || raw.parts.length > 32) return;

  const length = Array.from(query).length;
  const parts: ExamPart[] = [];
  const names = new Set<string>();
  let lastEnd = 0;
  for (const part of raw.parts) {
    if (!object(part) || !label(part.label) || names.has(part.label) ||
      typeof part.mode !== "string" || !/^[A-Z][A-Z_0-9]{0,39}$/.test(part.mode) ||
      typeof part.status !== "string" || !statuses.has(part.status as ExamPartStatus) ||
      typeof part.source !== "string" || !/^[a-z][a-z_0-9]{0,59}$/.test(part.source) ||
      !labels(part.source_ids) || !labels(part.depends_on, 32) ||
      (part.as_of != null && !day(part.as_of)) ||
      !offset(part.start) || !offset(part.end) ||
      part.start < lastEnd || part.end <= part.start || part.end > length) return;

    names.add(part.label);
    lastEnd = part.end;
    parts.push({
      label: part.label,
      mode: part.mode,
      status: part.status as ExamPartStatus,
      source: part.source,
      source_ids: [...part.source_ids],
      ...(day(part.as_of) ? { as_of: part.as_of } : {}),
      depends_on: [...part.depends_on],
      start: part.start,
      end: part.end,
    });
  }
  if (parts.some((part) => part.depends_on.some((name) => name === part.label || !names.has(name)))) return;
  return {
    version: 1,
    complete: raw.complete && parts.every(({ status }) => status === "answer"),
    parts,
  };
}

export function examExcerpt(query: string, part: Pick<ExamPart, "start" | "end">): string | undefined {
  const characters = Array.from(query);
  if (!offset(part.start) || !offset(part.end) || part.start >= part.end || part.end > characters.length) return;
  return characters.slice(part.start, part.end).join("").trim() || undefined;
}

export function examHeading(label: string) {
  return label.normalize("NFC").trim().replace(/\s+/gu, " ");
}
