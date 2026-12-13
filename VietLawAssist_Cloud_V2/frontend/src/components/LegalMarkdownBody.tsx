import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import { useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import type { LegalMarkdownRendererProps } from "./LegalMarkdownRenderer";
import "katex/dist/katex.min.css";
import "./legal-markdown.css";

const markerFence = /^ {0,3}(\x60{3,}|~{3,})(.*)$/;
const examHeading = /^(?:[IVX]+\.\s+[A-ZÀ-Ỹ]|Phần\s+\d+\s*[:/-])/u;

function normalizeMarkdown(content: string): string {
  let fence: string | null = null;
  let math = false;
  return content.replace(/^\uFEFF/, "").split(/\r?\n/).map((line) => {
    const match = markerFence.exec(line);
    if (fence) {
      if (match && match[1][0] === fence[0] && match[1].length >= fence.length && !match[2].trim())
        fence = null;
      return line;
    }
    if (match) {
      fence = match[1];
      return line;
    }
    if (/^(?: {4}|\t)/.test(line)) return line;
    const trimmed = line.trim();
    if (trimmed === "\\[" || trimmed === "\\]") {
      math = trimmed === "\\[";
      return "$$";
    }
    if (trimmed === "$$") {
      math = !math;
      return line;
    }
    if (math) return line;
    if (/^\\\[(.*)\\\]$/.test(trimmed))
      return trimmed.replace(/^\\\[(.*)\\\]$/, "$$$$\n$1\n$$$$");
    // Some legal answers use a comparison or a Unicode bullet at the start of a line.
    const examLine = examHeading.test(trimmed)
      ? "## " + trimmed
      : line.replace(/^(\s*)•\s+/, "$1- ").replace(/^(\s*)>(?=\s*(?:[+\-]?\s*\d|=))/, "$1\\>");
    return examLine.split(/(\x60+[^ \x60]?.*?\x60+|\$[^$]+\$|\\\(.+?\\\))/).map((part, index) =>
      index % 2 ? part.replace(/^\\\((.+?)\\\)$/, "$$$1$$") : part.replace(/(\d)\*(?=\d)/g, "$1\\*"),
    ).join("");
  }).join("\n");
}

type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[] };
const hiddenHtml = /^\s*<\s*(\/?)\s*(script|style|template|iframe|object|noscript)\b/i;

function removeHiddenHtml() {
  return (root: MarkdownNode) => {
    function visit(node: MarkdownNode) {
      if (!node.children) return;
      const opened: string[] = [];
      node.children = node.children.filter((child) => {
        if (child.type === "html") {
          const tag = hiddenHtml.exec(child.value ?? "");
          if (tag) {
            const name = tag[2].toLowerCase();
            if (tag[1] === "/") {
              if (opened[opened.length - 1] === name) opened.pop();
            } else if (!new RegExp("</\\s*" + name + "\\s*>", "i").test(child.value ?? "")) {
              opened.push(name);
            }
          }
          return false;
        }
        return opened.length === 0;
      });
      node.children.forEach(visit);
    }
    visit(root);
  };
}

function safeUrl(url: string): string {
  if (/^#[\w.-]+$/.test(url)) return url;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && !parsed.username && !parsed.password ? parsed.href : "";
  } catch {
    return "";
  }
}

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  async function copy(button: HTMLButtonElement) {
    try {
      const value = button.closest(".legal-code")?.querySelector("code")?.textContent;
      await navigator.clipboard.writeText(value ?? "");
      setCopied(true);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }
  return (
    <div className="legal-code">
      <button
        type="button"
        className="quiet"
        onClick={(event) => void copy(event.currentTarget)}
        aria-label="Sao chép khối mã"
      >
        {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
        {copied ? "Đã chép" : "Sao chép"}
      </button>
      {failed && <span role="status" data-no-export>Không thể sao chép tự động.</span>}
      <pre>{children}</pre>
    </div>
  );
}

export default function LegalMarkdownBody({ content, onCitationClick }: LegalMarkdownRendererProps) {
  return (
    <div className="legal legal-markdown">
      <ReactMarkdown
        skipHtml
        remarkPlugins={[remarkGfm, remarkMath, removeHiddenHtml]}
        rehypePlugins={[[rehypeKatex, { trust: false, maxExpand: 100, maxSize: 20 }]]}
        urlTransform={safeUrl}
        components={{
          a: ({ node, href, children }) => href ? (
            <a
              href={href}
              target={href.startsWith("#") ? undefined : "_blank"}
              rel={href.startsWith("#") ? undefined : "noopener noreferrer"}
              onClick={(event) => {
                if (href.startsWith("#") && onCitationClick?.(href)) event.preventDefault();
              }}
            >
              {children}
            </a>
          ) : <span>{children}</span>,
          img: ({ alt }) => alt ? <span>{alt}</span> : null,
          h1: ({ children }) => <h2>{children}</h2>,
          h2: ({ children }) => <h3>{children}</h3>,
          h3: ({ children }) => <h4>{children}</h4>,
          h4: ({ children }) => <h5>{children}</h5>,
          h5: ({ children }) => <h6>{children}</h6>,
          pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
          table: ({ node, ...props }) => (
            <div role="region" aria-label="Bảng trong lời giải" tabIndex={0} className="legal-table">
              <table {...props} />
            </div>
          ),
          th: ({ node, ...props }) => <th scope="col" {...props} />,
        }}
      >
        {normalizeMarkdown(content)}
      </ReactMarkdown>
    </div>
  );
}
