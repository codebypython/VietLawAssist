import React, { useState } from "react";
import { Check, Copy } from "lucide-react";
import type { HighlightedEvidence, StatuteRequest } from "@/api/types";

// Citations are listed by the session response, never inferred from prose.
function renderWithCitations(text:string, ..._unused:unknown[]) {return text}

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
  const lines = rawText.replace(/\r\n/g, "\n").split("\n");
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
      !(lines[i].includes("|") && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i+1]??"")) &&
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
    <div className="legal space-y-3.5 font-serif text-[17px] leading-7 text-frost-primary break-words">
      {blocks.map((block, idx) => {
        if (block.type === "hr") {
          return <hr key={idx} className="border-t border-frost-border my-4" />;
        }

        if (block.type === "heading") {
          return (
            <div
              key={idx}
              role="heading" aria-level={block.level + 1} className={`font-sans font-semibold text-frost-primary tracking-tight ${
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
            <div key={idx} role="region" aria-label="Bảng trong lời giải" tabIndex={0} className="overflow-x-auto rounded-xl border border-frost-border my-2 font-sans">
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
