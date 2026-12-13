// Keep display metadata and page geometry. OCR, local paths and URLs stay out.
export interface BookVersion {
  source_id: string;
  source_sha256: string;
  corpus_sha256: string;
}
export interface Catalog extends BookVersion {
  mode: "fixture" | "offline" | "catalog" | "private_modal";
  chapters: number;
  pages: number;
  chunks: number;
  pending: number;
  study_sections?: number;
  rag_enabled?: boolean;
  edition?: { authors: string; title: string; year: number; publisher: string; isbn: string };
  dimensions?: Record<string, [number, number]>;
}
export interface BookUnit extends BookVersion {
  doc_id: string;
  chapter_number: number;
  chapter_title: string;
  section_title: string;
  section?: string;
  review: string;
  sha256: string;
  is_current_law: false;
  page_verified: false;
  prompt_sha256?: string;
  spans: Span[];
}
export interface Span {
  pdf: number;
  printed: number | null;
  x0?: number;
  y0?: number;
  x1?: number;
  y1?: number;
}
export interface BookCitation extends BookUnit {
  match_type: "literal";
  match_sha256: string;
  answer_start: number;
  answer_end: number;
}
export interface BookTrace extends BookVersion {
  mode: Catalog["mode"];
  hits: BookUnit[];
  citations: BookCitation[];
  prompted: boolean;
}

const hash = (s: unknown) => typeof s === "string" && /^[0-9a-f]{64}$/i.test(s);
const within = (n: number, upper: number) => Number.isSafeInteger(n) && n >= 1 && n <= upper;
const checked = new WeakMap<BookTrace, string>();
const label = (s: unknown) =>
  typeof s === "string" &&
  !!s.trim() &&
  s.length <= 300 &&
  !/[\u0000-\u001f\u202a-\u202e\u2066-\u2069]/.test(s);
export function sameBook(x: BookVersion, v: BookVersion) {
  return (
    !!x &&
    !!v &&
    x.source_id === v.source_id &&
    x.source_sha256 === v.source_sha256 &&
    x.corpus_sha256 === v.corpus_sha256 &&
    hash(x.corpus_sha256) &&
    hash(x.source_sha256)
  );
}
export function isBook(v?: BookVersion & { mode: string }): v is Catalog | BookTrace {
  return (
    !!v &&
    sameBook(v, v) &&
    (v.mode === "fixture"
      ? label(v.source_id)
      : v.source_id === "textbook_2023" &&
        v.source_sha256 === pdfDigest &&
        (v.mode === "catalog" || v.mode === "offline" || v.mode === "private_modal"))
  );
}
// This catalog identifies the bundled study guide, independent of the PDF and OCR.
const guideDigest = "f53711c5a8010fef3656ca2e8c5b3d376dc1e7b893dfb7bf68c61e6e224ffd8a";

export function catalogKind(book: Catalog): "guide" | "corpus" | undefined {
  if (
    !isBook(book) ||
    ![book.chapters, book.pages, book.chunks, book.pending].every(Number.isSafeInteger) ||
    book.chapters < 1 ||
    book.pages < 1 ||
    book.pending < 0 ||
    book.pending > book.chunks ||
    (book.mode !== "fixture" && (book.chapters !== 7 || book.pages !== 298))
  ) return;

  if (book.study_sections !== undefined || book.corpus_sha256 === guideDigest) {
    if (
      book.mode === "catalog" &&
      book.corpus_sha256 === guideDigest &&
      book.study_sections === 185 &&
      book.chunks === 0 &&
      book.rag_enabled === false
    ) return "guide";
    return;
  }
  if (book.chunks > 0) return "corpus";
}

export function unitMeta(row: unknown, v: BookVersion): BookUnit | undefined {
  const u = row as BookUnit;
  if (
    !sameBook(u, v) ||
    !hash(u.sha256) ||
    typeof u.doc_id !== "string" ||
    !/^[A-Za-z0-9_.-]{1,120}$/.test(u.doc_id) ||
    !within(u.chapter_number, 7) ||
    !label(u.chapter_title) ||
    !label(u.section_title) ||
    u.page_verified !== false ||
    u.is_current_law !== false ||
    !Array.isArray(u.spans) ||
    !u.spans.length ||
    u.spans.length > 298 ||
    !u.spans.every((s) => s && within(s.pdf, 298) && (s.printed === null || within(s.printed, 295)))
  )
    return;
  return {
    source_id: u.source_id,
    source_sha256: u.source_sha256,
    corpus_sha256: u.corpus_sha256,
    doc_id: u.doc_id,
    sha256: u.sha256,
    chapter_number: u.chapter_number,
    section: label(u.section) ? u.section : undefined,
    chapter_title: u.chapter_title,
    section_title: u.section_title,
    is_current_law: false,
    page_verified: false,
    review: u.review === "image_checked_by_C" ? u.review : "pending",
    prompt_sha256: hash(u.prompt_sha256) ? u.prompt_sha256 : undefined,
    spans: u.spans.map((s) => {
      const { pdf, printed } = s;
      return hasBounds(s)
        ? { pdf, printed, x0: s.x0, y0: s.y0, x1: s.x1, y1: s.y1 }
        : { pdf, printed };
    }),
  };
}
function hasBounds(s: Span): s is Span & { x0: number; y0: number; x1: number; y1: number } {
  return (
    [s.x0, s.y0, s.x1, s.y1].every(Number.isFinite) &&
    s.x0! >= 0 &&
    s.y0! >= 0 &&
    s.x1! > s.x0! &&
    s.y1! > s.y0!
  );
}
function supportsSpan(hit: Span, cited: Span) {
  if (hit.pdf !== cited.pdf || hit.printed !== cited.printed) return false;
  if (!hasBounds(cited)) return true;
  return (
    hasBounds(hit) &&
    cited.x0 >= hit.x0 &&
    cited.y0 >= hit.y0 &&
    cited.x1 <= hit.x1 &&
    cited.y1 <= hit.y1
  );
}
export function cleanSection(u: BookUnit) {
  return u.section_title.split(" · " + u.doc_id)[0];
}
export const byline =
  "Nguyễn Thị Tuyết Mai, Nguyễn Minh Thu, Võ Thị Mỹ Hương, Nguyễn Thị Tuyết Nga (chủ biên) · 2023";
export const pdfDigest = "021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff";
export async function sha256(data: ArrayBuffer) {
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(bytes, (n) => n.toString(16).padStart(2, "0")).join("");
}
// A malformed citation must never suppress delivery of the answer itself.
export async function checkCitations(owner?: { textbook298?: BookTrace }, answer?: string) {
  const raw = owner?.textbook298;
  if (!raw || !owner) return;
  const clean = sanitizeTrace(raw, answer);
  if (!clean || !answer) {
    owner.textbook298 = clean;
    return;
  }
  const valid = await Promise.all(
    clean.citations.map(async (c) => {
      const text = answer.slice(c.answer_start, c.answer_end);
      try {
        return (await sha256(new TextEncoder().encode(text).buffer)) === c.match_sha256;
      } catch {
        return false;
      }
    }),
  );
  clean.citations = clean.citations.filter((_, i) => valid[i]);
  checked.set(clean, answer);
  owner.textbook298 = clean;
}
export function locator(u: BookUnit) {
  return [
    ...new Set(
      u.spans.map((s) =>
        s.printed === null ? "PDF " + s.pdf : "Trang in " + s.printed + " · PDF " + s.pdf,
      ),
    ),
  ].join(" / ");
}
export function reviewLabel(u: BookUnit) {
  return u.review === "image_checked_by_C"
    ? "Đã rà chữ theo ảnh, trang chưa xác minh"
    : "Bản nhận dạng chữ đang chờ rà soát";
}
// History snapshots pass through this again before display. A deserialized trace must be
// checked against its answer at the transport boundary, just like a live reply.
export function bookTrace(raw: BookTrace | undefined, answer?: string): BookTrace | undefined {
  const verified = raw && answer !== undefined && checked.get(raw) === answer;
  const clean = sanitizeTrace(raw, verified ? answer : undefined);
  if (clean && verified && answer !== undefined) checked.set(clean, answer);
  return clean;
}
function sanitizeTrace(raw: BookTrace | undefined, answer?: string): BookTrace | undefined {
  if (!raw || !isBook(raw) || !Array.isArray(raw.hits) || !Array.isArray(raw.citations)) return;
  const { source_id, source_sha256, corpus_sha256, mode } = raw;
  const hits = raw.hits
    .slice(0, 30)
    .map((h) => unitMeta(h, raw))
    .filter((u): u is BookUnit => !!u);
  const prompted = raw.prompted === true && mode !== "catalog";
  const citations: BookCitation[] = [];
  if (prompted && answer) {
    for (const c of raw.citations.slice(0, 60)) {
      const u = unitMeta(c, raw);
      if (!u) continue;
      const found = hits.filter((h) => h.doc_id === u.doc_id);
      const h = found[0];
      if (
        found.length !== 1 ||
        h.sha256 !== u.sha256 ||
        !h.prompt_sha256 ||
        h.prompt_sha256 !== u.prompt_sha256 ||
        h.chapter_number !== u.chapter_number ||
        h.chapter_title !== u.chapter_title ||
        h.section !== u.section ||
        h.section_title !== u.section_title ||
        !u.spans.every((s) => h.spans.some((t) => supportsSpan(t, s))) ||
        c.match_type !== "literal" ||
        !hash(c.match_sha256)
      )
        continue;
      const { answer_start: start, answer_end: end } = c;
      if (
        !Number.isSafeInteger(start) ||
        start < 0 ||
        !within(end, answer.length) ||
        end <= start ||
        /[\uDC00-\uDFFF]/.test(answer.charAt(start)) ||
        /[\uD800-\uDBFF]/.test(answer.charAt(end - 1))
      )
        continue;
      const literal = answer.slice(start, end);
      const length = [...literal].length;
      if (length < 20 || length > 200 || literal.trim() !== literal) continue;
      if (
        !citations.some(
          (x) => x.doc_id === h.doc_id && x.answer_start === start && x.answer_end === end,
        )
      )
        citations.push({
          ...h,
          spans: u.spans,
          answer_start: start,
          answer_end: end,
          match_sha256: c.match_sha256.toLowerCase(),
          match_type: c.match_type,
        });
    }
  }
  return { source_id, source_sha256, corpus_sha256, mode, prompted, hits, citations };
}
