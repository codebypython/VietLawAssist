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
  if (url && /(^|\.)(?:gov\.vn|vbpl\.vn|quochoi\.vn|toaan\.gov\.vn)$/i.test(url.hostname))
    return url.href;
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
}
// Keep the original answer immutable for follow-up. Only annotate unambiguous references,
// and never infer a source from its rank or from a matching number in another code.
const cite =
  /(?:điểm[ \t]+([a-zđ])\)?[ \t]+)?(?:khoản[ \t]+(\d+)[ \t]+)?điều[ \t]+(\d+)(?![\p{L}\d])(?:[ \t]+(?:của[ \t]+)?(BLDS|BLHS|BLLĐ|BLLD|LBHVBQPPL|Bộ luật Dân sự|Bộ luật Hình sự|Bộ luật Lao động|Luật Ban hành văn bản quy phạm pháp luật)(?!\p{L})(?:[ \t]*(?:năm[ \t]+)?(\d{4}))?)?/giu;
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
  let markdown = (turn.answer || "")
    .split(/(\x60{3}[\s\S]*?\x60{3}|~~~[\s\S]*?~~~|\x60[^\x60\n]*\x60|\[[^\]\n]*\]\([^)\n]*\))/g)
    .map((part, i) =>
      i % 2
        ? part
        : part.replace(cite, (text, point, clause, no, name, year, offset) => {
            const rest = part.slice(offset + text.length);
            const unknownLaw =
              !name && /^\s+(?:của\s+)?(?:bộ luật|luật|nghị định|thông tư|BL\p{Lu})/iu.test(rest);
            const candidates = sources.filter(
              (h) =>
                lawHit(h) &&
                sourceId(h) &&
                h.article_number === Number(no) &&
                matchesLaw(h, name, year),
            );
            if (unknownLaw || candidates.length !== 1) {
              unresolved++;
              return text;
            }
            const index = sources.indexOf(candidates[0]);
            const href = "#cite-" + turn.id.replace(/[^\w-]/g, "") + "-" + (links.length + 1);
            links.push({ href, text, index, point, clause: clause ? Number(clause) : undefined });
            return text + " [⁽" + (index + 1) + "⁾](" + href + ")";
          }),
    )
    .join("");
  for (const claim of p?.claim_links || []) {
    const index = sources.findIndex((h) => sourceId(h) === claim.source_id && lawHit(h));
    const at = markdown.indexOf(claim.claim);
    if (
      index < 0 ||
      at < 0 ||
      !claim.claim.trim() ||
      markdown.indexOf(claim.claim, at + 1) !== -1 ||
      /[\n\x60\[\]|]/.test(claim.claim) ||
      /^ \[⁽/.test(markdown.slice(at + claim.claim.length))
    )
      continue;
    const href = "#cite-" + turn.id.replace(/[^\w-]/g, "") + "-" + (links.length + 1);
    links.push({ href, text: claim.claim, index, clause: claim.clause_number, point: claim.point });
    const end = at + claim.claim.length;
    markdown =
      markdown.slice(0, end) + " [⁽" + (index + 1) + "⁾](" + href + ")" + markdown.slice(end);
  }
  return { markdown, sources, links, unresolved };
}
export type Evidence = ReturnType<typeof annotate>;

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
  const law = ids.length > 0;
  const day =
    p?.as_of?.slice(0, 10) ||
    new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Ho_Chi_Minh" }).format();
  const used = evidence.sources.filter(
    (h, index) =>
      lawHit(h) && (ids.includes(sourceId(h)!) || evidence.links.some((l) => l.index === index)),
  );
  if (guard?.claim_entailment === "CONTRADICTED" || guard?.grounding_issue)
    reasons.push("Có dấu hiệu mâu thuẫn giữa lập luận và căn cứ.");
  if (
    used.some(
      (h) =>
        h.deprecation_warning ||
        (h.as_of_status && h.as_of_status !== "active_in_snapshot") ||
        h.is_active === 0 ||
        h.is_active === false ||
        (h.effective_date &&
          /^\d{4}-\d{2}-\d{2}/.test(h.effective_date) &&
          h.effective_date.slice(0, 10) > day),
    )
  )
    reasons.push("Cần kiểm tra lại hiệu lực văn bản tại ngày làm bài.");
  if (
    guard?.unverified ||
    p?.missing_citations?.length ||
    evidence.unresolved ||
    used.some(
      (h) =>
        !ids.includes(sourceId(h)!) ||
        (h.verification_status && h.verification_status !== "verified_official"),
    ) ||
    ids.some((id) => !used.some((h) => sourceId(h) === id))
  )
    reasons.push("Có trích dẫn chưa đối chiếu được đầy đủ với văn bản chính thức.");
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
