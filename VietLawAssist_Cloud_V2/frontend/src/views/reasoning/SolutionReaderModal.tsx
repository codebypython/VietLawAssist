import { useEffect, useId, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  ArrowLeft,
  BookOpen,
  Check,
  Clipboard,
  Copy,
  Download,
  FileText,
  Minus,
  Plus,
  Printer,
  Sun,
  X,
} from "lucide-react";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import {
  answerClipboardHtml,
  answerPlainText,
  answerSnapshot,
  prepareAnswerExport,
  printAnswer,
  suggestedWordName,
} from "@/components/answer-document";
import { modeLabel } from "@/lib/displayLabels";

const FONT_SIZES = [15, 17, 19, 21] as const;
const LS_FONT = "vietlaw_reader_font_size";
const LS_HANDCOPY = "vietlaw_reader_handcopy";
const LS_PAPER = "vietlaw_reader_paper";

function readPrefBool(key: string, fallback: boolean): boolean {
  try {
    const raw = localStorage.getItem(key);
    if (raw === "1") return true;
    if (raw === "0") return false;
  } catch {
    /* ignore */
  }
  return fallback;
}

function readPrefFont(): number {
  try {
    const n = Number(localStorage.getItem(LS_FONT));
    if (FONT_SIZES.includes(n as (typeof FONT_SIZES)[number])) return n;
  } catch {
    /* ignore */
  }
  return 17;
}

export interface CompareSwitcherItem {
  key: string;
  label: string;
  active: boolean;
  onSelect: () => void;
}

export interface SolutionReaderModalProps {
  open: boolean;
  onClose: () => void;
  title?: string;
  subtitle?: string;
  mode?: string;
  badge?: string;
  markdown: string;
  preview?: string;
  originalQuestion?: string;
  exportTitle?: string;
  citationsNode?: ReactNode;
  onCitationClick?: (href: string) => boolean;
  onBackToCompare?: () => void;
  compareSwitchers?: CompareSwitcherItem[];
}

export default function SolutionReaderModal({
  open,
  onClose,
  title = "Lời giải hoàn chỉnh",
  subtitle,
  mode,
  badge,
  markdown,
  preview,
  originalQuestion,
  exportTitle,
  citationsNode,
  onCitationClick,
  onBackToCompare,
  compareSwitchers,
}: SolutionReaderModalProps) {
  const reactId = useId().replace(/:/g, "");
  const sheetId = `reader-sheet-${reactId}`;
  const [fontSize, setFontSize] = useState<number>(readPrefFont);
  const [handCopy, setHandCopy] = useState<boolean>(() => readPrefBool(LS_HANDCOPY, false));
  const [paperMode, setPaperMode] = useState<boolean>(() => readPrefBool(LS_PAPER, false));
  const [notice, setNotice] = useState("");
  const [copiedText, setCopiedText] = useState(false);

  useEffect(() => {
    if (!open) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // Do not close if a higher-layer Radix dialog (StatuteDrawer) is open.
      const topDialog = document.querySelector(
        '[role="dialog"][data-state="open"], .statute[role="dialog"]',
      );
      if (topDialog) return;
      e.preventDefault();
      onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);

  if (!open || typeof document === "undefined") return null;

  function stepFont(delta: -1 | 1) {
    const idx = FONT_SIZES.indexOf(fontSize as (typeof FONT_SIZES)[number]);
    const current = idx >= 0 ? idx : 1;
    const next = FONT_SIZES[Math.min(FONT_SIZES.length - 1, Math.max(0, current + delta))];
    setFontSize(next);
    try {
      localStorage.setItem(LS_FONT, String(next));
    } catch {
      /* ignore */
    }
  }

  function toggleHandCopy() {
    setHandCopy((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(LS_HANDCOPY, next ? "1" : "0");
      } catch {
        /* ignore */
      }
      return next;
    });
  }

  function togglePaperMode() {
    setPaperMode((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(LS_PAPER, next ? "1" : "0");
      } catch {
        /* ignore */
      }
      return next;
    });
  }

  async function runAction(kind: "text" | "html" | "print" | "word") {
    setNotice("");
    try {
      const snapshot = answerSnapshot(sheetId);
      const docTitle = exportTitle || originalQuestion?.slice(0, 100) || title;
      if (kind === "text") {
        await navigator.clipboard.writeText(answerPlainText(snapshot));
        setCopiedText(true);
        setNotice("Đã sao chép văn bản.");
        setTimeout(() => setCopiedText(false), 2000);
      } else if (kind === "html") {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/plain": new Blob([answerPlainText(snapshot)], { type: "text/plain" }),
            "text/html": new Blob([answerClipboardHtml(snapshot)], { type: "text/html" }),
          }),
        ]);
        setNotice("Đã sao chép có định dạng.");
      } else if (kind === "print") {
        const prepared = prepareAnswerExport(snapshot, docTitle, originalQuestion);
        await printAnswer(prepared.snapshot, prepared.title);
        setNotice("Chọn Lưu dưới dạng PDF trong hộp thoại in.");
      } else {
        const prepared = prepareAnswerExport(snapshot, docTitle, originalQuestion);
        const { answerWordFile } = await import("@/components/answer-word");
        const file = await answerWordFile(prepared.snapshot, prepared.title);
        const url = URL.createObjectURL(file);
        const a = document.createElement("a");
        a.href = url;
        a.download = suggestedWordName(docTitle);
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 10_000);
        setNotice("Đã tạo tài liệu Word.");
      }
    } catch {
      setNotice("Không thể thực hiện thao tác này. Bạn có thể bôi đen và dùng Ctrl+C.");
    }
  }

  return createPortal(
    <div
      className="reader-modal-backdrop"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className={"reader-modal-shell" + (paperMode ? " reader-paper-mode" : "")}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <header className="reader-modal-header">
          <div className="reader-modal-title-row">
            {onBackToCompare && (
              <button type="button" className="soft small" onClick={onBackToCompare}>
                <ArrowLeft size={14} /> Quay lại bảng so sánh
              </button>
            )}
            <div className="reader-modal-heading">
              <FileText size={18} className="shrink-0 text-emerald-500" />
              <h2>{title}</h2>
              {mode && <span className="solution-mode-pill">{modeLabel(mode)}</span>}
              {badge && <span className="solution-verified-pill">{badge}</span>}
              {subtitle && <span className="sub text-xs">{subtitle}</span>}
            </div>
            <button
              type="button"
              className="icon reader-close-btn"
              aria-label="Đóng khung đọc lời giải"
              onClick={onClose}
            >
              <X size={18} />
            </button>
          </div>

          {compareSwitchers && compareSwitchers.length > 1 && (
            <div className="reader-model-switcher" role="tablist" aria-label="Chuyển mô hình đang xem">
              {compareSwitchers.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  role="tab"
                  aria-selected={item.active}
                  className={item.active ? "primary small" : "soft small"}
                  onClick={item.onSelect}
                >
                  {item.label}
                </button>
              ))}
            </div>
          )}

          <div className="reader-modal-toolbar">
            <div className="reader-toolbar-group" role="group" aria-label="Tùy chỉnh hiển thị để đọc và chép tay">
              <button
                type="button"
                className="quiet small"
                onClick={() => stepFont(-1)}
                disabled={fontSize <= FONT_SIZES[0]}
                title="Giảm cỡ chữ"
              >
                <Minus size={13} /> A-
              </button>
              <span className="reader-font-indicator">{fontSize}px</span>
              <button
                type="button"
                className="quiet small"
                onClick={() => stepFont(1)}
                disabled={fontSize >= FONT_SIZES[FONT_SIZES.length - 1]}
                title="Tăng cỡ chữ"
              >
                <Plus size={13} /> A+
              </button>
              <button
                type="button"
                className={handCopy ? "primary small" : "soft small"}
                onClick={toggleHandCopy}
                title="Giãn dòng rộng và tăng khoảng cách đoạn để dễ chép tay ra giấy"
              >
                <BookOpen size={13} /> Chép tay
              </button>
              <button
                type="button"
                className={paperMode ? "primary small" : "soft small"}
                onClick={togglePaperMode}
                title="Nền giấy sáng dịu mắt để đọc và chép lại"
              >
                <Sun size={13} /> Nền giấy
              </button>
            </div>

            <div className="reader-toolbar-group" role="group" aria-label="Sao chép và xuất tài liệu">
              <button type="button" className="soft small" onClick={() => void runAction("text")}>
                {copiedText ? <Check size={13} /> : <Copy size={13} />}
                {copiedText ? "Đã sao chép" : "Sao chép"}
              </button>
              <button type="button" className="quiet small" onClick={() => void runAction("html")}>
                <Clipboard size={13} /> Có định dạng
              </button>
              <button type="button" className="quiet small" onClick={() => void runAction("word")}>
                <Download size={13} /> Tải Word
              </button>
              <button type="button" className="quiet small" onClick={() => void runAction("print")}>
                <Printer size={13} /> In / PDF
              </button>
            </div>
          </div>
          {notice && (
            <div className="reader-toolbar-notice" role="status">
              {notice}
            </div>
          )}
        </header>

        <div
          className={
            "reader-modal-scroll" +
            (handCopy ? " reader-handcopy-mode" : "") +
            (paperMode ? " reader-paper-surface" : "")
          }
          style={{ ["--reader-font-size" as string]: `${fontSize}px` }}
        >
          <div className="reader-sheet-inner">
            {originalQuestion && (
              <details className="reader-question-box">
                <summary>Đề bài gốc</summary>
                <p>{originalQuestion}</p>
              </details>
            )}
            <div id={sheetId} className="answer-body reader-sheet-body">
              <LegalMarkdownRenderer
                content={markdown}
                preview={preview}
                onCitationClick={onCitationClick}
              />
            </div>
            {citationsNode && (
              <details className="reader-citations-box">
                <summary>Nguồn và căn cứ pháp lý (bấm để tra cứu)</summary>
                <div className="mt-2">{citationsNode}</div>
              </details>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
