import type { StatuteArticle } from "../api/types";

const editions: Record<string, [string, string]> = {
  "bộ luật dân sự": ["BLDS", "2015"],
  "bộ luật hình sự": ["BLHS", "2015"],
  "bộ luật lao động": ["BLLD", "2019"],
  "luật ban hành văn bản quy phạm pháp luật": ["VBQPPL", "2025"],
};
const codes = new Map<string, [string, string]>();
for (const [name, pair] of Object.entries(editions)) {
  codes.set(name, pair);
  codes.set(pair[0].toLowerCase(), pair);
}
codes.set("bllđ", editions["bộ luật lao động"]!);
codes.set("lbhvbqppl", editions["luật ban hành văn bản quy phạm pháp luật"]!);
type Location = { articleNumber: number; lawCode?: string; clause?: number; point?: string };
const law = Array.from(codes.keys()).join("|");
const suffix = "(?: (?:của )?(" + law + ")(?: *(?:năm )?(\\d{4}))?)?";
const article =
  "(?:(?:điểm ([a-zđ])\\)? )?khoản ([1-9]\\d{0,2}) )?điều ([1-9]\\d{0,3})(?: khoản ([1-9]\\d{0,2}))?";
const exact = new RegExp("^" + article + suffix + "[.]?$", "iu");
const within = new RegExp(
  "(?<![\\p{L}\\d])" + article + suffix + "(?![\\p{L}\\d]| (?:năm |sửa đổi|\\d{4}))",
  "giu",
);
const normalize = (s: string) => s.normalize("NFC").trim().replace(/\s+/gu, " ");
function position([, point, before, number, after, name, year]: RegExpMatchArray):
  Location | undefined {
  const code = name && codes.get(name.toLowerCase());
  if (Number(number) > 2500 || (before && after) || (year && (!code || code[1] !== year))) return;
  return {
    articleNumber: Number(number),
    lawCode: code ? code.join("") : undefined,
    clause: before || after ? Number(before || after) : undefined,
    point: point?.toLowerCase(),
  };
}
export function parseLookup(text: string) {
  const m = normalize(text)
    .replace(/^(?=\d)/u, "Điều ")
    .match(exact);
  return m ? position(m) : undefined;
}
// Do not forward a private question or infer a law from a bare article number.
export function readAhead(text: string) {
  const refs = new Map<string, Location>();
  for (const m of normalize(text).matchAll(within)) {
    const ref = position(m);
    if (!ref?.lawCode) continue;
    refs.set(locationLabel(ref), ref);
    if (refs.size === 4) break;
  }
  return [...refs.values()];
}
export function locationLabel(ref: Location) {
  const name = ref.lawCode?.replace(/(\d{4})$/, " $1").replace("BLLD", "BLLĐ");
  const label = [
    ref.point && "điểm " + ref.point,
    ref.clause && "khoản " + ref.clause,
    "điều " + ref.articleNumber,
    name,
  ]
    .filter(Boolean)
    .join(" ");
  return label.charAt(0).toUpperCase() + label.slice(1);
}
export function lookupRows(data: unknown, ref: Location, filter = ""): StatuteArticle[] {
  if (!data || typeof data !== "object") return [];
  const rows = "alternatives" in data ? data.alternatives : [data];
  if (!Array.isArray(rows)) return [];
  return rows.filter(
    (h) =>
      h &&
      typeof h.article_id === "string" &&
      h.article_id.trim() &&
      h.article_number === ref.articleNumber &&
      typeof h.law_code === "string" &&
      h.law_code &&
      (!ref.lawCode || ref.lawCode === h.law_code) &&
      (!filter || filter === h.law_code),
  );
}
