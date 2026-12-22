import type { Hit } from "../../api/types";

const LAW_PREFIX_MAP: Array<[RegExp, string]> = [
  [/^BLHS(\d{4})?$/i, "BLHS"],
  [/^BLDS(\d{4})?$/i, "BLDS"],
  [/^BLL[DĐ](\d{4})?$/i, "BLLĐ"],
  [/^BLTTDS(\d{4})?$/i, "BLTTDS"],
  [/^BLTTHS(\d{4})?$/i, "BLTTHS"],
  [/^HP(\d{4})?$/i, "Hiến pháp"],
  [/^HNG[DĐ](\d{4})?$/i, "Luật HNGĐ"],
  [/^LHT(\d{4})?$/i, "Luật Hộ tịch"],
  [/^PCTN(\d{4})?$/i, "Luật PCTN"],
  [/^XLVPHC(\d{4})?$/i, "Luật XLVPHC"],
  [/^(?:LBH)?VBQPPL(\d{4})?$/i, "Luật Ban hành VBQPPL"],
  [/^LDN(\d{4})?$/i, "Luật Doanh nghiệp"],
  [/^LTM(\d{4})?$/i, "Luật Thương mại"],
  [/^LDD(\d{4})?$/i, "Luật Đất đai"],
  [/^LGD(\d{4})?$/i, "Luật Giáo dục"],
];

const LAW_NAME_MAP: Array<[RegExp, string]> = [
  [/bộ luật hình sự/i, "BLHS"],
  [/bộ luật dân sự/i, "BLDS"],
  [/bộ luật lao động/i, "BLLĐ"],
  [/bộ luật tố tụng dân sự/i, "BLTTDS"],
  [/bộ luật tố tụng hình sự/i, "BLTTHS"],
  [/hiến pháp/i, "Hiến pháp"],
  [/luật hôn nhân và gia đình/i, "Luật HNGĐ"],
  [/luật hộ tịch/i, "Luật Hộ tịch"],
  [/luật phòng,?\s*chống tham nhũng/i, "Luật PCTN"],
  [/luật xử lý vi phạm hành chính/i, "Luật XLVPHC"],
  [/luật ban hành văn bản quy phạm pháp luật/i, "Luật Ban hành VBQPPL"],
  [/luật doanh nghiệp/i, "Luật Doanh nghiệp"],
  [/luật thương mại/i, "Luật Thương mại"],
  [/luật đất đai/i, "Luật Đất đai"],
];

function extractYear(text?: string): string {
  if (!text) return "";
  const match = /\b(19\d{2}|20\d{2})\b/.exec(text);
  return match ? match[1] : "";
}

function mapCodePrefix(prefix: string): string {
  for (const [pattern, label] of LAW_PREFIX_MAP) {
    if (pattern.test(prefix)) return label;
  }
  return prefix.toUpperCase();
}

export function shortLawName(lawName?: string, lawCode?: string): string {
  const year = extractYear(lawName) || extractYear(lawCode);
  if (lawName) {
    for (const [pattern, short] of LAW_NAME_MAP) {
      if (pattern.test(lawName)) {
        return year ? `${short} ${year}` : short;
      }
    }
  }
  if (lawCode) {
    const cleanCode = lawCode.trim();
    const mapped = mapCodePrefix(cleanCode);
    if (mapped !== cleanCode.toUpperCase()) {
      return year && !mapped.includes(year) ? `${mapped} ${year}` : mapped;
    }
  }
  return lawName?.trim() || lawCode?.trim() || "Văn bản pháp luật";
}

function truncateText(value: string, maxLength: number): string {
  const clean = value.replace(/\s+/g, " ").trim();
  if (clean.length <= maxLength) return clean;
  return clean.slice(0, maxLength - 1).trimEnd() + "…";
}

function findHit(id: string, hits?: Hit[]): Hit | undefined {
  if (!hits?.length) return undefined;
  return hits.find((hit) => hit.article_id === id || hit.doc_id === id);
}

const F_LEARNING_RE = /^F-LEARNING:section:([0-9]+(?:\.[0-9]+)*)$/i;
const ARTICLE_ID_RE = /^([A-ZĐ]+)(\d{4})?_D(\d+[a-z]?)$/i;
const TB_CH_RE = /^TB_CH0?(\d+)_(.+)$/i;
const TH_CH_RE = /^TH_CH0?(\d+)(?:_SEC0?(\d+))?(?:_.*)?$/i;
const PR_GT_RE = /^PR_GT_PLDC_(.*)$/i;

export function isTextbookSourceId(id: string, hits?: Hit[]): boolean {
  const hit = findHit(id, hits);
  if (hit) {
    return hit.doc_type !== "article" && hit.article_number == null;
  }
  return (
    F_LEARNING_RE.test(id) ||
    TB_CH_RE.test(id) ||
    TH_CH_RE.test(id) ||
    /^PR_|^GT_|^TB_|^TH_/i.test(id)
  );
}

export function friendlySourceLabel(id: string, hits?: Hit[]): string {
  const trimmed = (id || "").trim();
  if (!trimmed) return "Căn cứ";

  const hit = findHit(trimmed, hits);
  if (hit) {
    if (hit.article_number != null) {
      const law = shortLawName(hit.law_name, hit.law_code);
      return `Điều ${hit.article_number} ${law}`;
    }
    const secMatch = F_LEARNING_RE.exec(trimmed);
    const cleanTitle = (hit.title || hit.chapter || "").trim();
    if (secMatch) {
      return cleanTitle
        ? `Mục ${secMatch[1]} · ${truncateText(cleanTitle, 44)}`
        : `Học liệu mục ${secMatch[1]}`;
    }
    if (cleanTitle) {
      return `Giáo trình: ${truncateText(cleanTitle, 52)}`;
    }
    return "Tài liệu giáo trình";
  }

  const artMatch = ARTICLE_ID_RE.exec(trimmed);
  if (artMatch) {
    const [, prefix, year, num] = artMatch;
    const short = mapCodePrefix(prefix);
    return year ? `Điều ${num} ${short} ${year}` : `Điều ${num} ${short}`;
  }

  const fLearnMatch = F_LEARNING_RE.exec(trimmed);
  if (fLearnMatch) {
    return `Học liệu mục ${fLearnMatch[1]}`;
  }

  const tbMatch = TB_CH_RE.exec(trimmed);
  if (tbMatch) {
    const [, ch, rest] = tbMatch;
    return `Giáo trình Chương ${ch} (${rest.replace(/_/g, ", ")})`;
  }

  const thMatch = TH_CH_RE.exec(trimmed);
  if (thMatch) {
    const [, ch, sec] = thMatch;
    return sec ? `Giáo trình Chương ${ch} · Mục ${sec}` : `Giáo trình Chương ${ch}`;
  }

  if (PR_GT_RE.test(trimmed)) {
    return "Giáo trình Pháp luật đại cương";
  }

  return trimmed;
}
