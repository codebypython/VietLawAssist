import type { Span } from "./textbook";
export interface Section {
  id: string;
  toc_number: string;
  start_pdf: number;
  end_pdf: number;
  title: string;
  study: string;
  example: string;
}
export interface Learning {
  author: string;
  publisher: string;
  year: number;
  chapters: { number: number; title: string; overview: string; sections: Section[] }[];
}
export type Progress = { id: string; pdf: number; marks: string[]; notes: Record<string, string> };
export const localBookKey = (user: string, edition: string) =>
  "vietlaw.reader.1." + encodeURIComponent(user) + "." + edition;
export function readProgress(value: string | null): Progress {
  try {
    const s = JSON.parse(value || "{}");
    return {
      id: typeof s.id === "string" ? s.id : "",
      pdf: Number.isInteger(s.pdf) && s.pdf > 0 && s.pdf <= 298 ? s.pdf : 1,
      marks: Array.isArray(s.marks) ? s.marks.filter((v: unknown) => typeof v === "string") : [],
      notes:
        s.notes && typeof s.notes === "object"
          ? Object.fromEntries(
              Object.entries(s.notes).filter(
                (p): p is [string, string] => typeof p[1] === "string",
              ),
            )
          : {},
    };
  } catch {
    return { id: "", pdf: 1, marks: [], notes: {} };
  }
}
// Several headings can share a page. An explicit choice takes precedence.
// Otherwise prefer the deepest heading covering that page in reading order.
export function sectionForPage<T extends { section?: Section }>(
  entries: T[],
  pdf: number,
  preferred?: T,
) {
  const covers = (e: T) => e.section && e.section.start_pdf <= pdf && pdf <= e.section.end_pdf;
  if (preferred && covers(preferred)) return preferred;
  let best: T | undefined,
    depth = 0;
  for (const entry of entries) {
    if (!covers(entry)) continue;
    const level = entry.section!.id.split(".").length;
    if (level > depth) {
      best = entry;
      depth = level;
    }
  }
  return best;
}
// Page through the current ordering, including a list that was re-ranked
// after the reader picked a local result. A passage is not a lesson ID.
export function readerWindow<T extends { key: string }>(
  entries: T[],
  focused: string,
  remembered: string,
  size: number,
) {
  const selected = entries.find((e) => e.key === focused) ??
    entries.find((e) => e.key === remembered) ?? entries[0];
  const index = selected ? entries.indexOf(selected) : 0;
  return { selected, start: Math.floor(index / size) * size };
}

export type StudyEdit = { id: string; pdf: number; note?: string; marked?: boolean };
export function reviseProgress(current: Progress, { id, pdf, note, marked }: StudyEdit): Progress {
  const next = { ...current, id, pdf };
  if (note !== undefined) {
    next.notes = { ...current.notes };
    if (note) next.notes[id] = note;
    else delete next.notes[id];
  }
  if (marked !== undefined) {
    next.marks = current.marks.filter((k) => k !== id);
    if (marked) next.marks.push(id);
  }
  return next;
}

const flat = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/đ/g, "d")
    .replace(/\s+/g, " ")
    .trim();
export const findStudy = (text: string, q: string) => flat(text).includes(flat(q));
export function overlay(s: Span, dims?: [number, number]) {
  if (!dims || !Array.isArray(dims)) return;
  const [w, h] = dims;
  const { x0: a, y0: b, x1: c, y1: d } = s;
  if (
    a == null ||
    b == null ||
    c == null ||
    d == null ||
    ![w, h, a, b, c, d].every(Number.isFinite) ||
    a < 0 ||
    b < 0 ||
    c <= a ||
    d <= b ||
    c > w ||
    d > h
  )
    return;
  return [(100 * a) / w, (100 * b) / h, (100 * (c - a)) / w, (100 * (d - b)) / h];
}
