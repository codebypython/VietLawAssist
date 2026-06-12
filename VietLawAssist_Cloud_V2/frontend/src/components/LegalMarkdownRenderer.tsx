import React, { useState } from "react";
import { Check, Copy } from "lucide-react";
import type { HighlightedEvidence, StatuteRequest } from "@/api/types";

const LAW_SUFFIX_SOURCE =
  "(?:(?:của\\s+)?(?:Hiến\\s+pháp(?:\\s+(?:năm\\s+)?\\d{4})?|(?:Nghị\\s+định|NĐ)(?:\\s+số)?\\s*144(?:\\/\\d{4}\\/(?:NĐ-CP|ND-CP))?|(?:Bộ\\s+luật|Luật)\\s+(?:Dân\\s+sự|Hình\\s+sự|Lao\\s+động|Hôn\\s+nhân\\s+và\\s+Gia\\s+đình|Xử\\s+lý\\s+vi\\s+phạm\\s+hành\\s+chính|Đất\\s+đai|Ban\\s+hành\\s+văn\\s+bản\\s+quy\\s+phạm\\s+pháp\\s+luật|Phòng,?\\s*chống\\s+tham\\s+nhũng)(?:\\s+(?:năm\\s+)?\\d{4})?|(?:BLDS|BLHS|BLLĐ|BLĐ|HNGĐ|LHNGĐ|HP|XLVPHC|VBQPPL|PCTN|LĐĐ)(?:\\s+(?:năm\\s+)?\\d{4})?))";

const STATUTE_GROUP_REGEX = new RegExp(
  `((Điều\\s+\\d+(?:\\s*(?:,|và|hoặc|cùng)\\s*(?:Điều\\s+)?\\d+)*)(?:\\s+${LAW_SUFFIX_SOURCE})?)`,
  "gi"
);

const CONTRACTUAL_PROSE_FOLLOW_REGEX =
  /^\s*(?:trong\s+hợp\s+đồng|của\s+hợp\s+đồng|hợp\s+đồng|của\s+thỏa\s+thuận|của\s+biên\s+bản|của\s+điều\s+lệ|của\s+nội\s+quy)\b/i;

const EXTERNAL_STATUTE_CONTEXT_REGEX =
  /\b(?:(?:bộ\s+luật\s+)?tố\s+tụng\s+(?:hình\s+sự|dân\s+sự|hành\s+chính)|bltths|blttds|bltthc|ltths|lttds|ltthc|blhh|(?:luật\s+)?tổ\s+chức\s+(?:tòa\s+án\s+nhân\s+dân|viện\s+kiểm\s+sát\s+nhân\s+dân|quốc\s+hội|chính\s+phủ|chính\s+quyền\s+địa\s+phương)|(?:luật\s+)?cán\s+bộ,?\s*công\s+chức|(?:luật\s+)?viên\s+chức|(?:luật\s+)?(?:doanh\s+nghiệp|thương\s+mại|đầu\s+tư|giáo\s+dục|nhà\s+ở|xây\s+dựng|giao\s+thông\s+đường\s+bộ|an\s+ninh\s+mạng|cư\s+trú|quản\s+lý\s+thuế)|(?:nghị\s+định|nđ)(?:\s+số)?\s*(?!144\b)\d+(?:\/\d{4}\/[^\s,;)]+)?|(?:thông\s+tư|nghị\s+quyết|quyết\s+định)(?:\s+số)?\s*\d+(?:\/\d{4}\/[^\s,;)]+)?)\b/gi;

const EXTERNAL_STATUTE_FOLLOW_REGEX =
  /^\s*(?:của\s+)?(?:(?:bộ\s+luật|luật|pháp\s+lệnh)\s+(?:tố\s+tụng|tổ\s+chức|cán\s+bộ|viên\s+chức|giao\s+thông|doanh\s+nghiệp|thương\s+mại|đầu\s+tư|bảo\s+hiểm|an\s+ninh|cư\s+trú|phòng\s+cháy|quản\s+lý\s+thuế|giáo\s+dục|nhà\s+ở|xây\s+dựng|thi\s+hành\s+án|ngân\s+sách)|(?:bltths|blttds|bltthc|ltths|lttds|ltthc|blhh)\b|(?:nghị\s+định|nđ)(?:\s+số)?\s*(?!144\b)\d+|(?:thông\s+tư|tt|nghị\s+quyết|nq|quyết\s+định|qđ)(?:\s+số)?\s*\d+)/i;

function matchLawCodeDirect(text: string): string {
  if (!text) return "";
  const sanitized = text.replace(EXTERNAL_STATUTE_CONTEXT_REGEX, " ");
  const low = sanitized.toLowerCase();
  if (low.includes("hiến pháp") || /(?:^|\W)hp(?:\s*\d{4})?(?:$|\W)/i.test(sanitized)) return "HP2013";
  if (low.includes("144")) return "ND1442021";
  if (low.includes("xử lý vi phạm hành chính") || low.includes("xlvphc")) return "XLVPHC2012";
  if (low.includes("tham nhũng") || low.includes("pctn")) return "PCTN2018";
  if (low.includes("quy phạm pháp luật") || low.includes("vbqppl")) return "VBQPPL2015";
  if (low.includes("đất đai") || low.includes("lđđ")) return "LDD2013";
  if (low.includes("hôn nhân") || low.includes("hngđ")) return "HNGD2014";
  if (low.includes("lao động") || low.includes("bllđ")) return "BLLD2019";
  if (low.includes("dân sự") || low.includes("blds")) return "BLDS2015";
  if (low.includes("hình sự") || low.includes("blhs")) return "BLHS2015";
  return "";
}

function inferLawCodeFromSnippet(
  snippet: string,
  localAfter = "",
  localClause = "",
  fullContext = ""
): string {
  const direct = matchLawCodeDirect(snippet);
  if (direct) return direct;

  const afterCut = (localAfter || "").split(/[.;\n]|(?:\bvà\s+Điều\b)|(?:\bcùng\s+Điều\b)/i)[0];
  if (EXTERNAL_STATUTE_FOLLOW_REGEX.test(afterCut)) return "";
  const afterMatch = matchLawCodeDirect(afterCut);
  if (afterMatch) return afterMatch;

  const clauseMatch = matchLawCodeDirect(localClause);
  if (clauseMatch) return clauseMatch;
  if (new RegExp(EXTERNAL_STATUTE_CONTEXT_REGEX.source, "i").test(localClause || "")) return "";

  const globalDirect = matchLawCodeDirect(fullContext);
  if (globalDirect) return globalDirect;

  const s = `${snippet} ${fullContext}`.toLowerCase();
  if (s.includes("thừa kế") || s.includes("di chúc") || s.includes("di sản")) return "BLDS2015";
  if (s.includes("trách nhiệm hình sự") || s.includes("tội phạm")) return "BLHS2015";
  return "";
}

function isCitationHighlighted(
  highlightedEvidence: HighlightedEvidence | null,
  artNum: number,
  inferredCode: string
): boolean {
  if (!highlightedEvidence || !Number.isFinite(artNum)) return false;
  if (Number(highlightedEvidence.articleNumber) !== artNum) return false;
  if (highlightedEvidence.lawCode && inferredCode && highlightedEvidence.lawCode !== inferredCode) {
    return false;
  }
  return true;
}

function renderWithCitations(
  text: string,
  fullContext: string,
  onOpenStatute: ((req: StatuteRequest) => void) | undefined,
  keyPrefix: string,
  highlightedEvidence: HighlightedEvidence | null = null,
  onHighlightEvidence: ((ev: HighlightedEvidence) => void) | null = null
): React.ReactNode {
  if (!text) return null;
  if (!onOpenStatute) return text;

  const nodes: React.ReactNode[] = [];
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  STATUTE_GROUP_REGEX.lastIndex = 0;

  while ((match = STATUTE_GROUP_REGEX.exec(text)) !== null) {
    const groupText = match[1];
    const afterText = text.slice(match.index + groupText.length, match.index + groupText.length + 95);
    const clauseWindow = text.slice(
      Math.max(0, match.index - 45),
      Math.min(text.length, match.index + groupText.length + 95)
    );

    if (match.index > lastIdx) {
      nodes.push(text.slice(lastIdx, match.index));
    }

    const explicitLaw = matchLawCodeDirect(groupText);
    if (
      (!explicitLaw &&
        (CONTRACTUAL_PROSE_FOLLOW_REGEX.test(afterText) ||
          EXTERNAL_STATUTE_FOLLOW_REGEX.test(afterText))) ||
      /^\/\d{4}\//.test(afterText)
    ) {
      nodes.push(groupText);
      lastIdx = match.index + groupText.length;
      continue;
    }

    const inferredCode = inferLawCodeFromSnippet(groupText, afterText, clauseWindow, fullContext);
    const artPrefix = match[2] || "";
    const numberItems = [...artPrefix.matchAll(/(?:Điều\s+)?(\d+)/gi)];
    if (numberItems.length <= 1) {
      const artNum = numberItems[0] ? parseInt(numberItems[0][1], 10) : NaN;
      if (Number.isFinite(artNum) && artNum >= 1 && artNum <= 2500) {
        const isHighlighted = isCitationHighlighted(highlightedEvidence, artNum, inferredCode);
        nodes.push(
          <button
            key={`${keyPrefix}-cite-${match.index}`}
            type="button"
            onClick={() => {
              if (onHighlightEvidence) {
                onHighlightEvidence({
                  articleNumber: artNum,
                  lawCode: inferredCode,
                  label: groupText,
                });
              }
              onOpenStatute({
                articleNumber: artNum,
                lawCode: inferredCode,
                context: `${groupText} ${afterText}`,
                label: groupText,
              });
            }}
            title="Nhấn để đối chiếu nguyên văn điều luật thực định và đồng bộ X-Ray"
            className={`inline font-sans text-[13px] font-medium px-2 py-0.5 mx-0.5 rounded-full border transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer ${
              isHighlighted
                ? "border-frost-accent bg-frost-accent/20 text-frost-primary font-semibold"
                : "border-frost-accent/35 bg-frost-accent/10 text-frost-accent hover:bg-frost-accent/20 hover:border-frost-accent"
            }`}
          >
            {groupText}
          </button>
        );
      } else {
        nodes.push(groupText);
      }
    } else {
      let subCursor = 0;
      numberItems.forEach((nm, nIdx) => {
        const rawTok = nm[0];
        const artNum = parseInt(nm[1], 10);
        const tokIdx = nm.index ?? 0;

        if (tokIdx > subCursor) {
          nodes.push(groupText.slice(subCursor, tokIdx));
        }
        const isLastStatute = nIdx === numberItems.length - 1;

        if (Number.isFinite(artNum) && artNum >= 1 && artNum <= 2500) {
          const isHighlighted = isCitationHighlighted(highlightedEvidence, artNum, inferredCode);
          nodes.push(
            <button
              key={`${keyPrefix}-mcite-${match!.index}-${nIdx}`}
              type="button"
              onClick={() => {
                if (onHighlightEvidence) {
                  onHighlightEvidence({
                    articleNumber: artNum,
                    lawCode: inferredCode,
                    label: `${rawTok.toLowerCase().startsWith("điều") ? rawTok : `Điều ${artNum}`}${
                      inferredCode ? ` (${inferredCode})` : ""
                    }`,
                  });
                }
                onOpenStatute({
                  articleNumber: artNum,
                  lawCode: inferredCode,
                  context: `${groupText} ${afterText}`,
                  label: `${rawTok.toLowerCase().startsWith("điều") ? rawTok : `Điều ${artNum}`}${
                    inferredCode ? ` (${inferredCode})` : ""
                  }`,
                });
              }}
              title="Nhấn để đối chiếu nguyên văn điều luật thực định và đồng bộ X-Ray"
              className={`inline font-sans text-[13px] font-medium px-2 py-0.5 mx-0.5 rounded-full border transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer ${
                isHighlighted
                  ? "border-frost-accent bg-frost-accent/20 text-frost-primary font-semibold"
                  : "border-frost-accent/35 bg-frost-accent/10 text-frost-accent hover:bg-frost-accent/20 hover:border-frost-accent"
              }`}
            >
              {isLastStatute ? groupText.slice(tokIdx) : rawTok}
            </button>
          );
          subCursor = isLastStatute ? groupText.length : tokIdx + rawTok.length;
        } else if (subCursor < groupText.length) {
          nodes.push(rawTok);
          subCursor = tokIdx + rawTok.length;
        }
      });
      if (subCursor < groupText.length) {
        nodes.push(groupText.slice(subCursor));
      }
    }

    lastIdx = match.index + groupText.length;
  }

  if (lastIdx < text.length) {
    nodes.push(text.slice(lastIdx));
  }
  return nodes;
}

function renderInlineFormatting(
  text: string,
  fullContext: string,
  onOpenStatute: ((req: StatuteRequest) => void) | undefined,
  keyPrefix = "inl",
  highlightedEvidence: HighlightedEvidence | null = null,
  onHighlightEvidence: ((ev: HighlightedEvidence) => void) | null = null
): React.ReactNode {
  if (!text) return null;
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*(?!\s)[^*\n]+?(?<!\s)\*)/g);
  return tokens.map((tok, i) => {
    if (!tok) return null;
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      const inner = tok.slice(2, -2);
      return (
        <strong key={`${keyPrefix}-b-${i}`} className="font-semibold text-frost-primary">
          {renderWithCitations(
            inner,
            fullContext,
            onOpenStatute,
            `${keyPrefix}-b-${i}`,
            highlightedEvidence,
            onHighlightEvidence
          )}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code
          key={`${keyPrefix}-c-${i}`}
          className="font-mono text-[12px] px-1.5 py-0.5 bg-frost-canvas border border-frost-border text-frost-accent break-words"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    if (
      tok.startsWith("*") &&
      tok.endsWith("*") &&
      !tok.startsWith("**") &&
      tok.length > 2
    ) {
      const inner = tok.slice(1, -1);
      return (
        <em key={`${keyPrefix}-em-${i}`} className="italic text-frost-secondary">
          {renderWithCitations(
            inner,
            fullContext,
            onOpenStatute,
            `${keyPrefix}-em-${i}`,
            highlightedEvidence,
            onHighlightEvidence
          )}
        </em>
      );
    }
    return (
      <React.Fragment key={`${keyPrefix}-t-${i}`}>
        {renderWithCitations(
          tok,
          fullContext,
          onOpenStatute,
          `${keyPrefix}-t-${i}`,
          highlightedEvidence,
          onHighlightEvidence
        )}
      </React.Fragment>
    );
  });
}

function sanitizeLeakedArtifacts(rawText: string): string {
  if (!rawText) return "";
  return String(rawText)
    .replace(/<\{?think>[\s\S]*?<\/\{?think>/gi, "")
    .replace(/\{think>[\s\S]*?<\/\{?think>/gi, "")
    .replace(/<\/?\{?think>/gi, "")
    .replace(/\buniform_user_input\b/gi, "")
    .replace(/([.!?\s])[a-z]+(?:_[a-z0-9]+){2,}\s*$/gm, "$1")
    .trim();
}

type MarkdownBlock =
  | { type: "hr" }
  | { type: "heading"; level: number; content: string }
  | { type: "blockquote"; content: string }
  | { type: "code"; lang: string; content: string }
  | { type: "table"; headers: string[]; rows: string[][] }
  | { type: "list"; items: Array<{ indent: number; marker: string; content: string }> }
  | { type: "paragraph"; content: string };

function isNumericOrCurrencyValue(text: string): boolean {
  const clean = text.replace(/[*`]/g, "").trim();
  if (!clean) return false;
  return /^(?:[+-]?\d[\d.,\s]*%?|\d[\d.,\s]*(?:vnđ|đồng|tỷ|triệu|nghìn|người|năm|tháng|ngày|suất|điểm))/i.test(
    clean
  );
}

function isNumericHeaderLabel(text: string): boolean {
  const clean = text.replace(/[*`]/g, "").trim().toLowerCase();
  return /(?:số tiền|mức hưởng|tổng|tỷ lệ|điểm|vnđ|giá trị|phần hưởng|thực nhận|suất|độ tuổi)/.test(
    clean
  );
}

function CodeBlockCard({ lang, content }: { lang: string; content: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopyCode = async () => {
    if (!content) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(content);
      }
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch (_e) {
      // ignore clipboard errors
    }
  };

  return (
    <div className="group fm-glow-card rounded-xl border border-frost-border bg-frost-rail overflow-hidden font-sans">
      <div className="px-3.5 py-1.5 bg-frost-elevated border-b border-frost-border flex items-center justify-between gap-2">
        <span className="text-[11px] font-medium text-frost-secondary">
          Mã kiểm chứng ({lang})
        </span>
        <div className="flex items-center gap-2">
          <span className="font-mono text-[10.5px] text-frost-muted">AST Sandbox</span>
          <button
            type="button"
            onClick={handleCopyCode}
            aria-label="Sao chép khối mã"
            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium border border-frost-border bg-frost-surface text-frost-secondary hover:text-frost-primary hover:border-frost-accent/60 transition-opacity sm:opacity-0 sm:group-hover:opacity-100 focus-visible:opacity-100 fm-touch-reveal cursor-pointer"
          >
            {copied ? (
              <Check className="h-3 w-3 stroke-[1.75] text-frost-success" aria-hidden="true" />
            ) : (
              <Copy className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
            )}
            <span>{copied ? "Đã chép" : "Sao chép"}</span>
          </button>
        </div>
      </div>
      <pre className="p-3.5 font-mono text-[12.5px] leading-relaxed text-frost-primary overflow-x-auto">
        {content}
      </pre>
    </div>
  );
}

function parseBlocks(rawText: string): MarkdownBlock[] {
  const lines = sanitizeLeakedArtifacts(rawText).replace(/\r\n/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim() || "code";
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push({ type: "code", lang, content: codeLines.join("\n") });
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push({ type: "hr" });
      i += 1;
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push({ type: "blockquote", content: quoteLines.join("\n") });
      continue;
    }

    if (
      trimmed.includes("|") &&
      i + 1 < lines.length &&
      /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])
    ) {
      const parseRow = (r: string) =>
        r
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const headers = parseRow(trimmed);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim().includes("|")) {
        rows.push(parseRow(lines[i]));
        i += 1;
      }
      blocks.push({ type: "table", headers, rows });
      continue;
    }

    const mdHeading = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (mdHeading) {
      blocks.push({
        type: "heading",
        level: mdHeading[1].length,
        content: mdHeading[2],
      });
      i += 1;
      continue;
    }

    if (/^(?:[IVX]+\.\s+[A-ZÀ-Ỹ]|Phần\s+\d+\s*[:/-])/u.test(trimmed)) {
      blocks.push({
        type: "heading",
        level: 2,
        content: trimmed,
      });
      i += 1;
      continue;
    }

    if (/^(\s*)([-*+•]|\d+[.)])\s+/.test(line)) {
      const items: Array<{ indent: number; marker: string; content: string }> = [];
      while (i < lines.length && /^(\s*)([-*+•]|\d+[.)])\s+/.test(lines[i])) {
        const m = lines[i].match(/^(\s*)([-*+•]|\d+[.)])\s+(.+)$/);
        if (m) {
          items.push({
            indent: Math.min(2, Math.floor(m[1].length / 2)),
            marker: m[2],
            content: m[3],
          });
        }
        i += 1;
      }
      blocks.push({ type: "list", items });
      continue;
    }

    const paraLines = [trimmed];
    i += 1;
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith("```") &&
      !lines[i].trim().startsWith(">") &&
      !/^(#{1,4})\s+/.test(lines[i].trim()) &&
      !/^(?:[IVX]+\.\s+[A-ZÀ-Ỹ]|Phần\s+\d+\s*[:/-])/u.test(lines[i].trim()) &&
      !/^(\s*)([-*+•]|\d+[.)])\s+/.test(lines[i]) &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    blocks.push({ type: "paragraph", content: paraLines.join("\n") });
  }

  return blocks;
}

export interface LegalMarkdownRendererProps {
  content: string;
  onOpenStatute?: (req: StatuteRequest) => void;
  highlightedEvidence?: HighlightedEvidence | null;
  onHighlightEvidence?: ((ev: HighlightedEvidence) => void) | null;
}

export default function LegalMarkdownRenderer({
  content,
  onOpenStatute,
  highlightedEvidence = null,
  onHighlightEvidence = null,
}: LegalMarkdownRendererProps) {
  if (!content) return null;
  const blocks = parseBlocks(content);

  return (
    <div className="space-y-3.5 font-serif text-[15px] leading-7 text-frost-primary break-words">
      {blocks.map((block, idx) => {
        if (block.type === "hr") {
          return <hr key={idx} className="border-t border-frost-border my-4" />;
        }

        if (block.type === "heading") {
          return (
            <div
              key={idx}
              className={`font-sans font-semibold text-frost-primary tracking-tight ${
                block.level <= 2
                  ? "text-base border-b border-frost-border pb-1.5 pt-2"
                  : "text-[14.5px] pt-1"
              }`}
            >
              {renderInlineFormatting(
                block.content,
                content,
                onOpenStatute,
                `hd-${idx}`,
                highlightedEvidence,
                onHighlightEvidence
              )}
            </div>
          );
        }

        if (block.type === "blockquote") {
          return (
            <blockquote
              key={idx}
              className="border-l-2 border-frost-accent bg-frost-rail/60 pl-3.5 pr-3 py-2 rounded-r-lg text-frost-secondary whitespace-pre-line break-words"
            >
              {renderInlineFormatting(
                block.content,
                content,
                onOpenStatute,
                `bq-${idx}`,
                highlightedEvidence,
                onHighlightEvidence
              )}
            </blockquote>
          );
        }

        if (block.type === "code") {
          return <CodeBlockCard key={idx} lang={block.lang} content={block.content} />;
        }

        if (block.type === "table") {
          const numericCols = block.headers.map(
            (h, ci) =>
              isNumericHeaderLabel(h) ||
              block.rows.some((r) => isNumericOrCurrencyValue(r[ci] || ""))
          );
          return (
            <div key={idx} className="overflow-x-auto rounded-xl border border-frost-border my-2 font-sans">
              <table className="w-full text-left border-collapse text-[13px]">
                <thead>
                  <tr className="bg-frost-rail border-b border-frost-border">
                    {block.headers.map((h, hi) => (
                      <th
                        key={hi}
                        className={`px-3.5 py-2.5 font-semibold text-xs text-frost-secondary ${
                          numericCols[hi] ? "tabular-nums font-mono" : ""
                        }`}
                      >
                        {renderInlineFormatting(
                          h,
                          content,
                          onOpenStatute,
                          `th-${idx}-${hi}`,
                          highlightedEvidence,
                          onHighlightEvidence
                        )}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-frost-border">
                  {block.rows.map((row, ri) => (
                    <tr key={ri} className="bg-frost-surface hover:bg-frost-elevated/60">
                      {row.map((cell, ci) => {
                        const isNumCell = numericCols[ci] || isNumericOrCurrencyValue(cell);
                        return (
                          <td
                            key={ci}
                            className={`px-3.5 py-2.5 text-frost-primary align-top ${
                              isNumCell ? "tabular-nums font-mono text-[12.5px]" : ""
                            }`}
                          >
                            {renderInlineFormatting(
                              cell,
                              content,
                              onOpenStatute,
                              `td-${idx}-${ri}-${ci}`,
                              highlightedEvidence,
                              onHighlightEvidence
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        if (block.type === "list") {
          return (
            <ul key={idx} className="space-y-1.5">
              {block.items.map((item, li) => (
                <li
                  key={li}
                  style={{ paddingLeft: `${item.indent * 16}px` }}
                  className="flex items-start gap-2"
                >
                  <span className="font-mono text-[11.5px] text-frost-accent shrink-0 mt-0.5 select-none">
                    {/\d/.test(item.marker) ? item.marker : "•"}
                  </span>
                  <div className="flex-1 min-w-0 break-words">
                    {renderInlineFormatting(
                      item.content,
                      content,
                      onOpenStatute,
                      `li-${idx}-${li}`,
                      highlightedEvidence,
                      onHighlightEvidence
                    )}
                  </div>
                </li>
              ))}
            </ul>
          );
        }

        return (
          <p key={idx} className="whitespace-pre-line break-words">
            {renderInlineFormatting(
              block.content,
              content,
              onOpenStatute,
              `p-${idx}`,
              highlightedEvidence,
              onHighlightEvidence
            )}
          </p>
        );
      })}
    </div>
  );
}
