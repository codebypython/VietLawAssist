import type { CourseSource, Hit } from "../api/types";
import type { Turn } from "./history";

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

const family: Record<string, string> = {
  "bộ luật dân sự": "BLDS",
  "bộ luật hình sự": "BLHS",
  "bộ luật lao động": "BLLĐ",
  "luật ban hành văn bản quy phạm pháp luật": "LBHVBQPPL",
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
  clause?: number;
  quote?: string;
}
// Keep the original answer immutable for follow-up. Only annotate unambiguous references,
// and never infer a source from its rank or from a matching number in another code.
const cite =
  /(?:điểm[ \t]+([a-zđ])\)?[ \t]+)?(?:khoản[ \t]+(\d+)[ \t]+)?điều[ \t]+(\d+)(?![\p{L}\d])(?:[ \t]+khoản[ \t]+(\d+)(?![\p{L}\d]))?(?:[ \t]+(?:của[ \t]+)?(BLDS|BLHS|BLLĐ|BLLD|LBHVBQPPL|Bộ luật Dân sự|Bộ luật Hình sự|Bộ luật Lao động|Luật Ban hành văn bản quy phạm pháp luật)(?!\p{L})(?:[ \t]*(?:năm[ \t]+)?(\d{4}))?)?/giu;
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
      !sources.some((x) => lawHit(x) === lawHit(h) && sourceId(x) === sourceId(h))
    )
      sources.push(h);
  }
  const links: Reference[] = [];
  let unresolved = 0;
  const answer = presentedAnswer(turn);
  // Use positions in the original answer. Inserting markers before matching
  // claims changes their text and loses the exact quote for the citation.
  const claims = p?.claim_links || [];
  const prefix = "#cite-" + turn.id.replace(/[^\w-]/g, "") + "-";
  function marker(reference: Omit<Reference, "href">) {
    const href = prefix + (links.length + 1);
    links.push({ ...reference, href });
    return " [⁽" + (reference.index + 1) + "⁾](" + href + ")";
  }
  const markdown = answer
    .split(/(\x60{3}[\s\S]*?\x60{3}|~~~[\s\S]*?~~~|\x60[^\x60\n]*\x60|\[[^\]\n]*\]\([^)\n]*\))/g)
    .map((part, i) => {
      if (i % 2) return part;
      const inserts = new Map<number, string>();
      const covered = new Set<number>();
      function add(pos: number, ref: Omit<Reference, "href">) {
        inserts.set(pos, (inserts.get(pos) || "") + marker(ref));
      }
      const spans = claims.flatMap((item, key) => {
        const { claim, source_id } = item;
        if (!claim.trim() || /[\n\x60\[\]]/.test(claim)) return [];
        const index = sources.findIndex((h) => sourceId(h) === source_id && lawHit(h));
        if (index < 0) return [];
        const found = [];
        let start = part.indexOf(claim);
        while (start >= 0) {
          found.push({ item, index, key, start, end: start + claim.length });
          start = part.indexOf(claim, start + claim.length);
        }
        return found;
      });
      for (const match of part.matchAll(cite)) {
        const [text, rawPoint, firstClause, no, lastClause, name, year] = match;
        const rawClause = firstClause || lastClause;
        const offset = match.index!;
        const end = offset + text.length;
        const rest = part.slice(end);
        const point = rawPoint?.toLowerCase();
        const clause = rawClause ? Number(rawClause) : undefined;
        const unknownLaw =
          !name &&
          (/^[ \t]+(?:của[ \t]+)?(?:bộ luật|luật|hiến pháp|pháp lệnh|nghị quyết|nghị định|thông tư|quyết định|BL\p{Lu})/iu.test(
            rest,
          ) ||
            /^[ \t]+(?:của[ \t]+)?(?:L?HNGĐ|BHXH|VBQPPL|XLVPHC|HP|LĐĐ|LĐT|PCTN|TCTAND)(?!\p{L})/iu.test(
              rest,
            ));
        const candidates = sources.filter(
          (h) =>
            lawHit(h) &&
            sourceId(h) &&
            h.article_number === Number(no) &&
            matchesLaw(h, name, year),
        );
        const local = spans.filter((s) => s.start <= offset && s.end >= end);
        if (unknownLaw || candidates.length !== 1 || (firstClause && lastClause)) {
          unresolved++;
          for (const s of local) covered.add(s.key);
          continue;
        }
        const index = sources.indexOf(candidates[0]);
        const exact = local.find(
          (s) =>
            s.index === index &&
            (s.item.clause_number ?? undefined) === clause &&
            s.item.point?.toLowerCase() === point,
        );
        if (exact) covered.add(exact.key);
        add(end, { text, index, point, clause, quote: exact?.item.quote });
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
      let output = "",
        cursor = 0;
      for (const [end, text] of [...inserts].sort(([a], [b]) => a - b)) {
        output += part.slice(cursor, end) + text;
        cursor = end;
      }
      return output + part.slice(cursor);
    })
    .join("");
  return { markdown, sources, links, unresolved };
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

export function needsDateReview(h: Hit, asOf?: string) {
  const day =
    asOf?.slice(0, 10) ||
    new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Ho_Chi_Minh" }).format();
  return Boolean(
    h.deprecation_warning ||
    (h.as_of_status && h.as_of_status !== "active_in_snapshot") ||
    h.is_active === 0 ||
    h.is_active === false ||
    (h.effective_date &&
      /^\d{4}-\d{2}-\d{2}/.test(h.effective_date) &&
      h.effective_date.slice(0, 10) > day),
  );
}

export function checkedArticle(h: Hit, p?: Turn["provenance"]) {
  const id = sourceId(h);
  return Boolean(
    id &&
    lawHit(h) &&
    p?.verified_parts?.source_ids?.includes(id) &&
    h.verification_status === "verified_official" &&
    h.verification_source?.trim() &&
    h.effective_date &&
    /^\d{4}-\d{2}-\d{2}$/.test(h.effective_date) &&
    Number.isFinite(Date.parse(h.effective_date)) &&
    !needsDateReview(h, p?.as_of),
  );
}

export function assess(t: Turn, evidence = annotate(t)) {
  const p = t.provenance,
    m = t.telemetry;
  if (
    ["scope_abstain", "model_identity", "scope_greeting"].includes(
      m?.answer_source || p?.answer_source || "",
    )
  )
    return { law: false, math: false, reasons: [] as string[] };
  const guard =
    m?.guardrail?.audit_target && m.guardrail.audit_target !== "final_answer"
      ? undefined
      : m?.guardrail;
  const ids = p?.verified_parts?.source_ids ?? [];
  const math =
    p?.verified_parts?.symbolic_calculation === "complete" &&
    t.anchor?.status !== "CONDITIONAL" &&
    t.anchor?.status !== "PARTIAL_EXTRACTION";
  const reasons: string[] = (m?.warnings ?? [])
    .map((v) => v.replace(/^Câu trả lời có thể chưa chính xác[.:\s]*/, ""))
    .filter(Boolean);
  const used = evidence.sources.filter(
    (h, index) =>
      lawHit(h) && (ids.includes(sourceId(h)!) || evidence.links.some((l) => l.index === index)),
  );
  if (guard?.claim_entailment === "CONTRADICTED" || guard?.grounding_issue)
    reasons.push("Có dấu hiệu mâu thuẫn giữa lập luận và căn cứ.");
  if (used.some((h) => needsDateReview(h, p?.as_of)))
    reasons.push("Cần kiểm tra lại hiệu lực văn bản tại ngày làm bài.");
  const incomplete = Boolean(
    guard?.unverified ||
    p?.missing_citations?.length ||
    evidence.unresolved ||
    used.some((h) => !ids.includes(sourceId(h)!) || !checkedArticle(h, p)) ||
    ids.some((id) => !used.some((h) => sourceId(h) === id)),
  );
  const law = ids.length > 0 && !incomplete;
  if (incomplete) reasons.push("Có trích dẫn chưa đối chiếu được đầy đủ với văn bản chính thức.");
  if (math && !law)
    reasons.push("Chỉ kiểm chứng được phép tính. Căn cứ pháp lý và kết luận cần xem xét.");
  if (
    t.anchor?.status === "CONDITIONAL" ||
    t.anchor?.status === "PARTIAL_EXTRACTION" ||
    p?.verified_parts?.symbolic_calculation === "partial"
  )
    reasons.push("Kết quả phụ thuộc vào dữ kiện hoặc giả định chưa xác nhận.");
  if (m?.outcome === "fallback" || t.state === "failed")
    reasons.push("Lời giải có thể chưa đầy đủ.");
  if (
    !law &&
    !math &&
    (m?.mode || t.mode) !== "FREE_CHAT" &&
    m?.outcome === "answer" &&
    !p?.verified_parts?.textbook_ids?.length &&
    !["greeting", "identity", "out_of_scope", "scope", "model_identity"].includes(
      m.answer_source || p?.answer_source || "",
    )
  )
    reasons.push("Chưa có căn cứ đã đối chiếu cho lời giải này.");
  return { law, math, reasons };
}
