import type { ClauseNumber, CourseSource, ExamPart, Hit } from "../api/types";
import type { Turn } from "./history";
import { examHeading, examPreambleSources, examSourceTargets, type ExamSourceTarget } from "./exam-response.ts";
import { evidenceOnly, sourceMismatch } from "./answer-origin.ts";
import { bookTrace } from "./textbook.ts";
import {
  articleNumbers,
  clausePattern,
  parseClauseNumber,
  listedArticles,
  qualifiedArticles,
  readAhead,
  sharedClauses,
  locationLabel,
  type Location,
} from "./article-lookup.ts";

function https(value?: string) {
  if (!value) return;
  try {
    const url = new URL(value);
    if (url.protocol === "https:" && !url.username && !url.password) return url;
  } catch {
    /* Descriptive source labels are plain text. */
  }
}

export function officialUrl(value?: string) {
  const url = https(value);
  if (url && /(^|\.)(?:gov\.vn|vbpl\.vn|quochoi\.vn|chinhphu\.vn)$/i.test(url.hostname))
    return url.href;
}
// The corpus also contains bibliographic descriptions with one or more
// government PDF links. Treat each complete URL as a separate candidate.
export function articleUrl(hit: Hit) {
  for (const description of [hit.verification_source, hit.source_url, hit.source_doc]) {
    if (typeof description !== "string") continue;
    for (const token of description.split(/[\s|]+/u)) {
      const href = officialUrl(token);
      if (href) return href;
    }
  }
}

export function courseUrl(source: CourseSource) {
  const url = https(source.source_url);
  if (
    !url ||
    !source.page_verified ||
    !source.license ||
    !Number.isInteger(source.page) ||
    source.page! < 1
  )
    return;
  url.hash = "page=" + source.page;
  return url.href;
}
export function sourceId(h: Hit) {
  return h.article_id || h.doc_id;
}
export function lawHit(h: Hit) {
  return h.doc_type === "article" || (!h.doc_type && Boolean(h.article_id));
}
const studyId = /^F-LEARNING:section:([0-9]+(?:\.[0-9]+)*)$/u;

export function studySection(hit: Hit) {
  if (hit.doc_type === "textbook" && hit.doc_id && hit.content?.trim())
    return studyId.exec(hit.doc_id)?.[1];
}

const family: Record<string, string> = {
  "bộ luật dân sự": "BLDS",
  "bộ luật hình sự": "BLHS",
  "luật hôn nhân và gia đình": "HNGD",
  "bộ luật lao động": "BLLĐ",
  "luật ban hành văn bản quy phạm pháp luật": "VBQPPL",
  lbhvbqppl: "VBQPPL",
  "luật phòng, chống tham nhũng": "PCTN",
  "luật phòng chống tham nhũng": "PCTN",
};
function compact(value: string) {
  return value
    .toUpperCase()
    .replace(/Đ/g, "D")
    .replace(/[^A-Z0-9]/g, "");
}
function matchesLaw(hit: Hit, name?: string, year?: string) {
  if (!name) return true;
  const code = compact(family[name.toLowerCase()] || name);
  const candidate = compact(hit.law_code || "");
  if (
    candidate.replace(/\d+$/, "") !== code &&
    !hit.law_name?.toLowerCase().includes(name.toLowerCase())
  )
    return false;
  return !year || candidate.includes(year) || hit.law_name?.includes(year);
}

export interface Reference {
  href: string;
  text: string;
  index: number;
  point?: string;
  clause?: ClauseNumber;
  quote?: string;
  grouped?: boolean;
  groupedArticle?: number;
}
// Keep the original answer immutable for follow-up. Only annotate unambiguous references,
// and never infer a source from its rank or from a matching number in another code.
const cite = new RegExp(
  String.raw`(?:điểm[ \t]+([a-zđ])\)?[ \t]+)?(?:khoản[ \t]+(${clausePattern})[ \t]+)?điều[ \t]+(${articleNumbers})(?![\p{L}\d])(?:[ \t]+khoản[ \t]+(${clausePattern})(?![\p{L}\d]))?(?:[ \t]+(?:của[ \t]+)?(BLDS|BLHS|BLLĐ|BLLD|LBHVBQPPL|VBQPPL|PCTN|HNGD|Luật Hôn nhân và gia đình|Luật Phòng,?[ \t]+chống tham nhũng|Bộ luật Dân sự|Bộ luật Hình sự|Bộ luật Lao động|Luật Ban hành văn bản quy phạm pháp luật)(?!\p{L})(?:[ \t]*(?:năm[ \t]+)?(\d{4}))?)?`,
  "giu",
);
function presentedAnswer(turn: Turn) {
  const text = turn.answer || "";
  if ((turn.telemetry?.answer_source || turn.provenance?.answer_source) !== "retrieval_abstain")
    return text;
  // This is a fixed response from the retrieval gate. Keep the full
  // diagnostic in the unmodified turn, never change quoted student text.
  return text
    .replace(
      /^\*\*\[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC\]\*\*/,
      "**Chưa đủ căn cứ để trả lời**",
    )
    .replace(/^- \*\*Lý do \(ABSTAIN_[A-Z_]+\):\*\*/m, "- **Lý do**")
    .replace(/\bBLDS2015\b/g, "Bộ luật Dân sự 2015")
    .replace(/\bBLHS2015\b/g, "Bộ luật Hình sự 2015")
    .replace(/\bBLLD2019\b/g, "Bộ luật Lao động 2019")
    .replace(/\bBLTTHS2015\b/g, "Bộ luật Tố tụng hình sự 2015")
    .replace(/\bHNGD2014\b/g, "Luật Hôn nhân và gia đình 2014")
    .replace(/\bHP2013\b/g, "Hiến pháp 2013");
}

export function annotate(turn: Turn) {
  const p = turn.provenance;
  const sources: Hit[] = [];
  for (const h of [
    ...(p?.statutory_hits ?? []),
    ...(p?.expanded_evidence ?? []),
    ...(p?.textbook_hits ?? []),
  ]) {
    if (
      !sourceId(h) ||
      !sources.some((x) => lawHit(x) === lawHit(h) && sourceId(x) === sourceId(h) &&
        (!p?.exam || sameSavedSource(x, h)))
    )
      sources.push(h);
  }
  const links: Reference[] = [];
  let unresolved = 0;
  const datedMentions: { candidates: Hit[]; clauses: (ClauseNumber | undefined)[] }[] = [];
  const answer = presentedAnswer(turn);
  // Use positions in the original answer. Inserting markers before matching
  // claims changes their text and loses the exact quote for the citation.
  const claims = p?.claim_links || [];
  const prefix = "#cite-" + turn.id.replace(/[^\w-]/g, "") + "-";
  function marker(reference: Omit<Reference, "href">) {
    const href = prefix + (links.length + 1);
    links.push({ ...reference, href });
    const label = reference.groupedArticle
      ? " · Điều " + reference.groupedArticle
      : reference.grouped
        ? " · khoản " + reference.clause
        : "";
    return " [⁽" + (reference.index + 1) + label + "⁾](" + href + ")";
  }
  const books =
    answer === turn.answer && !interruptedTurn(turn)
      ? bookTrace(p?.textbook298, answer)?.citations
      : undefined;
  const studyIndices = new Map<string, number>();
  if (answer === turn.answer && !interruptedTurn(turn)) {
    const verified = new Set(p?.verified_parts?.textbook_ids);
    sources.forEach((source, index) => {
      if (studySection(source) && verified.has(source.doc_id!))
        studyIndices.set(source.doc_id!.toLowerCase(), index);
    });
  }
  let offset = 0;
  let currentPart: ExamPart | undefined;
  const examParts = new Map(p?.exam?.parts.map((part) => [examHeading(part.label), part]));
  const examMode = Boolean(examParts.size);
  const allowedCache = new Map<ExamPart, Set<Hit>>();
  const preamble = examPreambleSources(p?.exam?.preamble_sources);
  const preambleEnd = /^#{2,6}[ \t]+/m.exec(answer)?.index;
  const commonSources = new Set(
    preamble?.as_of === p?.as_of && preamble && preambleEnd !== undefined
      ? preamble.source_ids
        .map((id) => examPartSource(sources, { id, asOf: preamble.as_of, explicitDate: true }))
        .filter((hit): hit is Hit => Boolean(hit && checkedArticle(hit, p)))
      : [],
  );
  function allowed(hit: Hit, part: ExamPart | undefined, offset: number) {
    if (!examMode) return true;
    if (!part) return preambleEnd !== undefined && offset < preambleEnd && commonSources.has(hit);
    let members = allowedCache.get(part);
    if (!members) {
      members = new Set(examSourceTargets(part)
        .map((target) => examPartSource(sources, target))
        .filter((item) => item !== undefined));
      allowedCache.set(part, members);
    }
    return members.has(hit);
  }
  const markdown = answer
    .split(/(\x60{3}[\s\S]*?\x60{3}|~~~[\s\S]*?~~~|\x60[^\x60\n]*\x60|\[[^\]\n]*\]\([^)\n]*\))/g)
    .map((part, i) => {
      const base = offset;
      offset += part.length;
      if (i % 2) {
        const id = part.startsWith("\x60") && part.endsWith("\x60") ? part.slice(1, -1) : "";
        const index = studyIndices.get(id.toLowerCase());
        return index === undefined ? part : part + marker({ text: id, index });
      }
      const headings = examMode
        ? [...part.matchAll(/^ {0,3}##[\t ]+([^\r\n]+)$/gm)].map((match) => ({
            at: match.index,
            label: examHeading(match[1]),
          })).filter(({ at }) => at > 0 || base === 0 || answer[base - 1] === "\n")
        : [];
      // The split above excludes code blocks. Scope a reference to the
      // most recent section heading that exactly matches the exam output.
      function partAt(at: number) {
        let candidate = currentPart;
        for (const heading of headings) {
          if (heading.at > at) break;
          candidate = examParts.get(heading.label);
        }
        return candidate;
      }
      const inserts = new Map<number, string>();
      const covered = new Set<number>();
      function add(pos: number, ref: Omit<Reference, "href">) {
        inserts.set(pos, (inserts.get(pos) || "") + marker(ref));
      }
      const spans = claims.flatMap((item, key) => {
        const { claim, source_id } = item;
        if (!claim.trim() || /[\n\x60\[\]]/.test(claim)) return [];
        const found = [];
        let start = part.indexOf(claim);
        while (start >= 0) {
          const scope = partAt(start);
          const candidates = sources.filter((h) =>
            sourceId(h) === source_id && lawHit(h) && allowed(h, scope, base + start));
          const index = candidates.length === 1 ? sources.indexOf(candidates[0]) : -1;
          const hit = sources[index];
          if (hit && (typeof item.clause_number !== "string" || (
            item.quote && matchesExcerpt(hit, item) &&
            hit.verification_status === "verified_official" && hit.verification_source?.trim()
          ))) {
            found.push({ item, index, key, start, end: start + claim.length });
          }
          start = part.indexOf(claim, start + claim.length);
        }
        return found;
      });
      for (const match of qualifiedArticles(part, cite)) {
        const [text, rawPoint, firstClause, no, lastClause, name, year] = match;
        const rawClause = firstClause || lastClause;
        const offset = match.index!;
        const end = offset + text.length;
        const rest = part.slice(end);
        const point = rawPoint?.toLowerCase();
        const clause = parseClauseNumber(rawClause);
        const unknownLaw =
          !name &&
          (/^[ \t]+(?:của[ \t]+)?(?:bộ luật|luật|hiến pháp|pháp lệnh|nghị quyết|nghị định|thông tư|quyết định|BL\p{Lu})/iu.test(
            rest,
          ) ||
            /^[ \t]+(?:của[ \t]+)?(?:L?HNGĐ|BHXH|VBQPPL|XLVPHC|HP|LĐĐ|LĐT|PCTN|TCTAND)(?!\p{L})/iu.test(
              rest,
            ));
        const numbers = listedArticles(no);
        const local = spans.filter((s) => s.start <= offset && s.end >= end);
        const scope = partAt(offset);
        const group =
          !point && !lastClause ? sharedClauses(part, offset + text.search(/điều/i)) : undefined;
        if (
          unknownLaw ||
          !numbers.length ||
          (firstClause && lastClause) ||
          group?.length === 0 ||
          (numbers.length > 1 && (point || rawClause || group || (!name && !/điều/iu.test(no))))
        ) {
          unresolved++;
          for (const s of local) covered.add(s.key);
          continue;
        }
        for (const number of numbers) {
          const candidates = sources.filter(
            (h) =>
              lawHit(h) &&
              sourceId(h) &&
              h.article_number === Number(number) &&
              matchesLaw(h, name, year) && allowed(h, scope, base + offset),
          );
          const id = candidates[0] && sourceId(candidates[0]);
          const expectedDates = scope && id
            ? examSourceTargets(scope).filter((target) => target.id === id && target.explicitDate)
            : [];
          if (candidates.length !== 1 || expectedDates.length > 1) {
            const clauses = group ?? [clause];
            if (expectedDates.length > 1 && expectedDates.length === candidates.length && !point &&
              expectedDates.every((target) => {
                const hit = examPartSource(sources, target);
                return hit && candidates.includes(hit) && clauses.every((item) =>
                  item == null || (typeof item === "number" && extractSegment(hit, item)));
              })) {
              // The outline has an exact control for each edition. Leave the
              // inline citation unlinked because the text does not specify one.
              datedMentions.push({ candidates, clauses });
            }
            unresolved++;
            for (const s of local) covered.add(s.key);
            continue;
          }
          const index = sources.indexOf(candidates[0]);
          for (const member of group ?? [clause]) {
            const exact = local.find(
              (s) =>
                s.index === index &&
                (s.item.clause_number ?? undefined) === member &&
                s.item.point?.toLowerCase() === point,
            );
            if (typeof member === "string" && (!name || !exact)) {
              unresolved++;
              for (const span of local) covered.add(span.key);
              continue;
            }
            if (exact) covered.add(exact.key);
            add(end, {
              text: group ? "Khoản " + member + " " + text.slice(text.search(/điều/i)) : text,
              index,
              point,
              clause: member,
              quote: exact?.item.quote,
              grouped: !!group,
              groupedArticle: numbers.length > 1 ? Number(number) : undefined,
            });
          }
        }
      }
      for (const { item, key, index, start, end } of spans) {
        if (covered.has(key) || item.claim.includes("|")) continue;
        if (answer.indexOf(item.claim) !== answer.lastIndexOf(item.claim)) continue;
        if ([...part.slice(start, end).matchAll(cite)].length) {
          // In a list like “điểm a và điểm đ khoản 1 Điều …”, retain
          // the other backend-provided point only for this article/clause.
          if (
            !item.point ||
            !spans.some(
              (s) =>
                s.start === start &&
                s.end === end &&
                s.index === index &&
                covered.has(s.key) &&
                s.item.clause_number === item.clause_number &&
                s.item.point &&
                s.item.point !== item.point,
            )
          )
            continue;
        }
        add(end, {
          text: item.claim,
          index,
          clause: item.clause_number,
          point: item.point,
          quote: item.quote,
        });
      }
      const math = books?.length || studyIndices.size
        ? [...part.matchAll(/\${2}[\s\S]*?\${2}|\$[^$\n]+\$/gu)] : [];
      if (studyIndices.size) {
        const studyRefs = /(?<![\p{L}\p{M}\p{N}_:.-])F-LEARNING:section:[\p{L}\p{M}\p{N}_:.-]+/giu;
        for (const match of part.matchAll(studyRefs)) {
          const id = match[0].replace(/\.+$/u, "");
          const end = match.index + id.length;
          const index = studyIndices.get(id.toLowerCase());
          if (index === undefined || math.some((m) => m.index < end && m.index + m[0].length > match.index))
            continue;
          const closingEmphasis = part.slice(end).match(/^(?:\*{1,3}|_{1,3})(?![\p{L}\p{N}])/u);
          add(end + (closingEmphasis?.[0].length ?? 0), { text: id, index });
        }
      }
      for (const book of books ?? []) {
        const start = book.answer_start - base;
        const end = book.answer_end - base;
        if (start < 0 || end > part.length || /[|\r\n]/.test(part.slice(start, end))) continue;
        if (math.some((m) => m.index < end && m.index + m[0].length > start)) continue;
        const text = part.slice(start, end);
        const index = sources.length;
        sources.push({
          doc_id: book.doc_id, doc_type: "textbook298", title: book.section_title,
          book, fixture: p?.textbook298?.mode === "fixture",
        });
        // Do not split emphasis, a word or inline math to insert a reference.
        const lineEnd = part.indexOf("\n",end);
        const tail = part.slice(end, lineEnd < 0 ? undefined : lineEnd);
        const extra = tail.match(/^[\p{L}\p{M}\d_*]*/u)?.[0].length ?? 0;
        add(end + extra, { text, index });
      }
      let output = "",
        cursor = 0;
      for (const [end, text] of [...inserts].sort(([a], [b]) => a - b)) {
        output += part.slice(cursor, end) + text;
        cursor = end;
      }
      currentPart = partAt(Number.POSITIVE_INFINITY);
      return output + part.slice(cursor);
    })
    .join("");
  const conflicts = sources.map((h) => conflictingVersions(h, p));
  return { markdown, preview: answer, sources, links, unresolved, datedMentions, conflicts };
}
export type Evidence = ReturnType<typeof annotate>;

export function sourceChanged(before: Hit, now: Hit) {
  const normalize = (s?: string) => s?.trim().replace(/\r\n?/g, "\n");
  return (
    (Boolean(before.content) && normalize(before.content) !== normalize(now.content)) ||
    (before.is_active != null &&
      now.is_active != null &&
      Boolean(before.is_active) !== Boolean(now.is_active)) ||
    (
      ["effective_date", "law_code", "article_number", "verification_status", "source_doc"] as const
    ).some((key) => before[key] != null && before[key] !== now[key])
  );
}

function sameSavedSource(h: Hit, other: Hit) {
  return h.as_of === other.as_of &&
    h.as_of_status === other.as_of_status &&
    h.applicability_note === other.applicability_note &&
    h.deprecation_warning === other.deprecation_warning &&
    h.document_number === other.document_number &&
    !sourceChanged(h, other) && !sourceChanged(other, h);
}

/** A part can share an article ID with a different legal snapshot elsewhere in the answer. */
export function selectPartSource(hits: Hit[], id: string, asOf?: string): Hit | undefined {
  const exact = hits.filter((hit) => sourceId(hit) === id && (!asOf || !lawHit(hit) || hit.as_of === asOf));
  const [first] = exact;
  if (!first || !first.content?.trim()) return;
  if (hits.some((hit) => sourceId(hit) === id && lawHit(hit) !== lawHit(first))) return;
  if (exact.some((hit) => !hit.content?.trim() || !sameSavedSource(first, hit))) return;
  return first;
}

export function examPartSource(hits: Hit[], target: ExamSourceTarget): Hit | undefined {
  const hit = selectPartSource(hits, target.id, target.asOf);
  if (target.explicitDate && (!hit || !lawHit(hit) || hit.as_of !== target.asOf)) return;
  return hit;
}

function validDay(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const day = new Date(value);
  return Number.isFinite(day.valueOf()) && day.toISOString().slice(0, 10) === value;
}

export function needsDateReview(h: Hit, asOf?: string) {
  const day =
    asOf?.slice(0, 10) ??
    new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Ho_Chi_Minh" }).format();
  return Boolean(
    h.deprecation_warning ||
    (h.as_of_status && h.as_of_status !== "active_in_snapshot") ||
    (h.is_active != null && h.is_active !== 1 && h.is_active !== true) ||
    !validDay(day) ||
    !h.effective_date ||
    !validDay(h.effective_date) ||
    h.effective_date > day,
  );
}

type Claim = NonNullable<NonNullable<Turn["provenance"]>["claim_links"]>[number];

// Compare against the saved statute, never against a different edition obtained later.
function extractSegment(hit: Hit, clause?: ClauseNumber, point?: string) {
  const text = hit.content?.replace(/\r\n?/g, "\n").trim();
  if (!text) return;
  let block = text;
  if (clause != null) {
    const clauses = block
      .split(/\n(?=[ \t]*\d+[a-zđ]?[.)][ \t]+)/iu)
      .filter((part) => parseClauseNumber(part.trim().match(/^(\d+[a-zđ]?)[.)][ \t]+/i)?.[1]) === clause);
    if (clauses.length !== 1) return;
    block = clauses[0];
  }
  if (point) {
    const points = block.split(/\n(?=[ \t]*[a-zđ]\)[ \t]+)/iu).filter(
      (part) =>
        part
          .trim()
          .match(/^([a-zđ])\)[ \t]+/iu)?.[1]
          ?.toLowerCase() === point.toLowerCase(),
    );
    if (points.length !== 1) return;
    block = points[0];
  }
  return block;
}

export function matchesExcerpt(hit: Hit, link: Claim) {
  const quote = link.quote.replace(/\r\n?/g, "\n").trim();
  return Boolean(
    quote &&
    link.source_id === sourceId(hit) &&
    extractSegment(hit, link.clause_number, link.point)?.includes(quote),
  );
}

export function conflictingVersions(h: Hit, p?: Turn["provenance"]) {
  if (!lawHit(h) || !sourceId(h)) return false;
  return [...(p?.statutory_hits ?? []), ...(p?.expanded_evidence ?? [])].some(
    (other) =>
      other !== h &&
      lawHit(other) &&
      sourceId(other) === sourceId(h) &&
      (!p?.exam || !h.as_of || !other.as_of || h.as_of === other.as_of) &&
      (sourceChanged(h, other) ||
        sourceChanged(other, h) ||
        h.as_of_status !== other.as_of_status ||
        h.applicability_note !== other.applicability_note ||
        h.deprecation_warning !== other.deprecation_warning ||
        h.document_number !== other.document_number),
  );
}

export function sourceReviewDay(hit: Hit, p?: Turn["provenance"]) {
  return p?.exam ? hit.as_of ?? p.as_of : p?.as_of;
}

export function checkedArticle(h: Hit, p?: Turn["provenance"]) {
  const id = sourceId(h);
  return Boolean(
    id &&
    lawHit(h) &&
    p?.verified_parts?.source_ids?.includes(id) &&
    h.verification_status === "verified_official" &&
    h.verification_source?.trim() &&
    !conflictingVersions(h, p) &&
    !p.claim_links?.some((c) => c.source_id === id && !matchesExcerpt(h, c)) &&
    !needsDateReview(h, sourceReviewDay(h, p)),
  );
}

function interruptedTurn(t: Turn) {
  return (
    evidenceOnly(t) ||
    sourceMismatch(t) ||
    t.state === "failed" ||
    t.state === "waiting" ||
    ["fallback", "error", "empty", "truncated"].includes(t.telemetry?.outcome ?? "")
  );
}
export function isStatement(t: Turn) {
  return (t.telemetry?.mode || t.provenance?.mode || t.anchor?.mode || t.mode) === "TRUE_FALSE";
}

// The wire field covers both propositional rules and numerical solvers.
export function verifiedRule(t: Turn) {
  return (
    !interruptedTurn(t) &&
    t.provenance?.verified_parts?.symbolic_calculation === "complete" &&
    (t.anchor?.status == null || t.anchor.status === "VERIFIED")
  );
}

export function assess(t: Turn, evidence = annotate(t)) {
  const p = t.provenance,
    m = t.telemetry;
  if (
    !sourceMismatch(t) &&
    ["scope_abstain", "model_identity", "scope_greeting"].includes(
      m?.answer_source || p?.answer_source || "",
    )
  )
    return {
      law: false,
      math: false,
      statement: false,
      articleOnly: false,
      reasons: [] as string[],
      gaps: [] as Location[],
    };
  const guard =
    m?.guardrail?.audit_target && m.guardrail.audit_target !== "final_answer"
      ? undefined
      : m?.guardrail;
  const ids = p?.verified_parts?.source_ids ?? [];
  const verified = verifiedRule(t);
  const statement = verified && isStatement(t);
  const math = verified && !statement;
  const warnings = [...new Set([...(m?.warnings ?? []), ...(p?.warnings ?? [])])];
  const reasons: string[] = warnings
    .map((v) => v.replace(/^Câu trả lời có thể chưa chính xác[.:\s]*/, ""))
    .filter(Boolean);
  if (warnings.some((v) => v.trim()) && !reasons.length)
    reasons.push("Máy chủ yêu cầu kiểm tra lại lời giải.");
  const cited = new Set(evidence.links.map((link) => link.index));
  const dated = new Set(evidence.datedMentions.flatMap((mention) => mention.candidates));
  const used = evidence.sources.filter((hit, index) =>
    lawHit(hit) && (ids.includes(sourceId(hit)!) || cited.has(index) || dated.has(hit)));
  const missingDated = p?.exam?.parts.some((examPart) => examPart.status === "answer" &&
    examSourceTargets(examPart).some((target) => target.explicitDate && !examPartSource(evidence.sources, target)));
  const conflict = guard?.claim_entailment === "CONTRADICTED" || !!guard?.grounding_issue;
  if (conflict) reasons.push("Có dấu hiệu mâu thuẫn giữa lập luận và căn cứ.");
  if (used.some((h) => needsDateReview(h, sourceReviewDay(h, p))))
    reasons.push("Cần kiểm tra lại hiệu lực văn bản tại ngày làm bài.");
  if (p?.claim_links?.some((c) => !used.some((h) => matchesExcerpt(h, c))))
    reasons.push(
      "Không khớp trích đoạn với văn bản đã lưu. Cần kiểm tra lại điều, khoản và điểm được dẫn.",
    );
  const interrupted = interruptedTurn(t);
  if (used.some((h) => conflictingVersions(h, p)))
    reasons.push(
      "Có nhiều phiên bản khác nhau của cùng một điều luật. Cần xác nhận bản áp dụng tại ngày làm bài.",
    );
  const detailed = evidence.links.filter((l) => l.clause != null || l.point);
  const missingSegment = detailed.some((l) => {
    const h = evidence.sources[l.index];
    return !!h.content?.trim() && !extractSegment(h, l.clause, l.point);
  });
  const articleOnly = detailed.some(
    (l) =>
      !l.quote &&
      (l.point ||
        !guard?.citations?.some(
          (c) =>
            c.verified &&
            c.article_id === sourceId(evidence.sources[l.index]) &&
            c.clause_number === l.clause,
        )),
  );
  if (articleOnly && detailed.some((l) => l.grouped))
    reasons.push("Chưa đối chiếu đủ từng khoản được dẫn cùng một điều luật.");
  if (missingSegment) reasons.push("Không tìm thấy khoản hoặc điểm đã dẫn trong bản lưu.");
  // Retrieval alone does not evidence a claim. Check the locations the learner
  // named against links bound to this answer, independently of retrieval rank.
  const gaps =
    !interrupted && t.state === "done" && (!m?.outcome || m.outcome === "answer")
      ? readAhead(t.query || "", 32).filter(
          (ref) =>
            !evidence.links.some((link) => {
              const hit = evidence.sources[link.index];
              return (
                hit.article_number === ref.articleNumber &&
                hit.law_code === ref.lawCode &&
                (!ref.clause || link.clause === ref.clause) &&
                (!ref.point || link.point?.toLowerCase() === ref.point)
              );
            }) && !evidence.datedMentions.some(({ candidates, clauses }) =>
              !ref.point && (!ref.clause || clauses.includes(ref.clause)) &&
              candidates.some((hit) => hit.article_number === ref.articleNumber && hit.law_code === ref.lawCode)),
        )
      : [];
  if (gaps.length)
    reasons.push(
      "Chưa thấy liên kết trong lời giải đến căn cứ nêu trong đề (" +
        gaps.map(locationLabel).join(", ") +
        "). Hãy kiểm tra lại văn bản và phạm vi áp dụng.",
    );
  const unlinked =
    ids.length > 0 && !dated.size && !evidence.links.some((link) => lawHit(evidence.sources[link.index]));
  if (unlinked && !gaps.length && !interrupted)
    reasons.push("Chưa có nhận định nào trong lời giải được liên kết với điều luật đã tìm thấy.");
  const incomplete = Boolean(
    missingSegment ||
    p?.claim_links?.some((c) => !ids.includes(c.source_id)) ||
    guard?.unverified ||
    p?.missing_citations?.length ||
    missingDated ||
    evidence.unresolved > evidence.datedMentions.length ||
    used.some((h) => !ids.includes(sourceId(h)!) || !checkedArticle(h, p)) ||
    ids.some((id) => !used.some((h) => sourceId(h) === id)),
  );
  const law =
    ids.length > 0 && !unlinked && !gaps.length && !incomplete && !conflict && !interrupted;
  if (incomplete) reasons.push("Có trích dẫn chưa đối chiếu được đầy đủ với văn bản chính thức.");
  if (math && !law)
    reasons.push("Chỉ kiểm chứng được phép tính. Căn cứ pháp lý và kết luận cần xem xét.");
  if (
    t.anchor?.status === "CONDITIONAL" ||
    t.anchor?.status === "PARTIAL_EXTRACTION" ||
    p?.verified_parts?.symbolic_calculation === "partial"
  )
    reasons.push("Kết quả phụ thuộc vào dữ kiện hoặc giả định chưa xác nhận.");
  if (sourceMismatch(t)) reasons.push("Thông tin về nguồn phản hồi không nhất quán.");
  else if (interrupted && !evidenceOnly(t)) reasons.push("Lời giải có thể chưa đầy đủ.");
  if (
    !law &&
    !math &&
    !interrupted &&
    m?.outcome === "answer" &&
    !evidence.sources.some(
      (h) =>
        !lawHit(h) &&
        h.content?.trim() &&
        p?.verified_parts?.textbook_ids?.includes(sourceId(h) ?? ""),
    ) &&
    !["greeting", "identity", "out_of_scope", "scope", "model_identity"].includes(
      m.answer_source || p?.answer_source || "",
    )
  )
    reasons.push("Chưa có căn cứ đã đối chiếu cho lời giải này.");
  return { law, math, statement, articleOnly, reasons, gaps };
}
