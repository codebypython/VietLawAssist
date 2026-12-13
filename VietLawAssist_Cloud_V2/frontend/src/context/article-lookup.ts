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
export type Location = { articleNumber: number; lawCode?: string; clause?: number; point?: string };
const law = Array.from(codes.keys()).join("|");
const suffix = "(?: (?:của )?(" + law + ")(?: *(?:năm )?(\\d{4}))?)?";
const article =
  "(?:(?:điểm ([a-zđ])\\)? )?khoản ([1-9]\\d{0,2}) )?điều ([1-9]\\d{0,3})(?: khoản ([1-9]\\d{0,2}))?";
const exact = new RegExp("^" + article + suffix + "[.]?$", "iu");
// A trailing code may qualify several listed articles. Ranges are intentionally
// excluded from lookup, since intermediate members were not explicitly named.
export const articleNumbers = String.raw`\d+(?:(?:[ \t]*,[ \t]*|[ \t]+(?:và|hoặc|đến|tới)[ \t]+|[ \t]*[-–][ \t]*)(?:điều[ \t]+)?\d+)*`;
export function listedArticles(raw: string) {
  if (/đến|tới|[-–]/iu.test(raw)) return [];
  const numbers = raw.match(/\d+/g) ?? [];
  return numbers.some((n) => !/^[1-9]\d{0,3}$/.test(n) || Number(n) > 2500)
    ? []
    : [...new Set(numbers)];
}
const within = new RegExp(
  "(?<![\\p{L}\\d])" +
    article.replace("([1-9]\\d{0,3})", "(" + articleNumbers + ")") +
    suffix +
    "(?![\\p{L}\\d]| (?:năm |sửa đổi|\\d{4}))",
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
// Only the final clause may carry the word “Điều”. Resolve explicit lists,
// not an implied range such as “khoản 1 đến khoản 5”.
export function sharedClauses(part: string, articleOffset: number) {
  const prefix = part.slice(Math.max(0, articleOffset - 256), articleOffset).trimEnd();
  const match = prefix.match(
    /khoản[ \t]+\d+(?:(?:[ \t]*,[ \t]*|[ \t]+(?:và|hoặc|đến|tới)[ \t]+|[ \t]*[-–][ \t]*)(?:khoản[ \t]+)?\d+)+$/iu,
  );
  if (!match) return;
  if (/đến|tới|[-–]/iu.test(match[0])) return [];
  return [...new Set(Array.from(match[0].matchAll(/\d+/g), (m) => Number(m[0])))];
}

// Carry a trailing law name back across an uninterrupted list only.
// Preserve offsets so answer markers remain bound to the original clauses.
export function qualifiedArticles(text: string, pattern: RegExp) {
  const matches = [...text.matchAll(pattern)];
  for (let i = matches.length - 2; i >= 0; i--) {
    const current = matches[i];
    const next = matches[i + 1];
    if (current[5] || !next[5]) continue;
    const join = text.slice(current.index! + current[0].length, next.index!);
    if (/^[ \t]*,?[ \t]*(?:và|hoặc|với|so với)[ \t]+$|^[ \t]*,[ \t]*$/iu.test(join)) {
      current[5] = next[5];
      current[6] = next[6];
    }
  }
  return matches;
}

function excluded(input: string, match: RegExpMatchArray) {
  // Only standalone scope directions qualify. A question about why a rule
  // was excluded, a negated assertion, or a later mention still needs proof.
  const start = match.index!;
  const before = input.slice(Math.max(0, start - 64), start);
  const after = input.slice(start + match[0].length);
  return (
    /(?:^|[.!?;] *)(?:không xét|bỏ qua|không xem xét) (?:các )?$/iu.test(before) &&
    /^(?:[.;!]|$)/u.test(after)
  );
}

export function readAhead(text: string, limit = 4) {
  const refs = new Map<string, Location>();
  const input = normalize(text);
  for (const m of qualifiedArticles(input, within)) {
    if (excluded(input, m)) continue;
    const numbers = listedArticles(m[3]);
    if (!numbers.length || (numbers.length > 1 && (m[1] || m[2] || m[4]))) continue;
    const ref = position([m[0], m[1], m[2], numbers[0], m[4], m[5], m[6]]);
    if (!ref?.lawCode) continue;
    const clauses =
      !ref.point && !m[4] ? sharedClauses(input, m.index! + m[0].search(/điều/iu)) : undefined;
    for (const number of numbers) {
      for (const clause of clauses ?? [ref.clause]) {
        if (clause != null && (!Number.isInteger(clause) || clause < 1 || clause > 999)) continue;
        const item = { ...ref, articleNumber: Number(number), clause };
        refs.set(locationLabel(item), item);
        if (refs.size >= limit) return [...refs.values()];
      }
    }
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
