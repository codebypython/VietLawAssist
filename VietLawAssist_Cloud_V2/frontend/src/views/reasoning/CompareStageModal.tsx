import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  Clock,
  Copy,
  Download,
  LoaderCircle,
  Scale,
  ShieldCheck,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import type { CompareBranchStub, CompareSide } from "@/api/types";
import { modeLabel, modelDisplayLabel, promptFormatLabel, symbolicStatusLabel } from "@/lib/displayLabels";

export interface CompareStageCardItem {
  stub: CompareBranchStub;
  side?: CompareSide;
}

export interface CompareStageModalProps {
  open: boolean;
  onClose: () => void;
  query: string;
  mode: string;
  retrievalDone: boolean;
  evidenceCount?: number;
  items: CompareStageCardItem[];
  onSelectForReading: (modelKey: string) => void;
  onExportMarkdown: () => void;
}

function tierAccent(modelKey: string, side?: CompareSide): "pro" | "standard" | "team" | "error" {
  if (side?.status === "error") return "error";
  if (modelKey === "vietlaw-14b") return "pro";
  if (modelKey === "vietlaw-7b") return "standard";
  return "team";
}

function tierIcon(modelKey: string, side?: CompareSide) {
  if (side?.status === "error") return <AlertTriangle size={15} />;
  if (modelKey === "vietlaw-14b") return <Sparkles size={15} />;
  return <Zap size={15} />;
}

export default function CompareStageModal({
  open,
  onClose,
  query,
  mode,
  retrievalDone,
  evidenceCount,
  items,
  onSelectForReading,
  onExportMarkdown,
}: CompareStageModalProps) {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  const completedCount = items.filter((i) => Boolean(i.side)).length;
  const totalCount = items.length;
  const allDone = totalCount > 0 && completedCount === totalCount;

  useEffect(() => {
    if (!open || allDone) return;
    const start = Date.now();
    const timer = setInterval(() => {
      setElapsedSec(Math.max(0, Math.floor((Date.now() - start) / 1000)));
    }, 1000);
    return () => clearInterval(timer);
  }, [open, allDone]);

  useEffect(() => {
    if (!open) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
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

  async function copySide(side: CompareSide) {
    try {
      await navigator.clipboard.writeText(side.answer || "");
      setCopiedKey(side.model_key);
      setTimeout(() => setCopiedKey(null), 1800);
    } catch {
      /* ignore */
    }
  }

  const colClass =
    totalCount <= 2
      ? "compare-tft-cols-2"
      : totalCount === 3
        ? "compare-tft-cols-3"
        : "compare-tft-cols-4";

  return createPortal(
    <div
      className="compare-tft-backdrop"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="compare-tft-shell"
        role="dialog"
        aria-modal="true"
        aria-label={`So sánh song song ${totalCount} mô hình`}
      >
        <header className="compare-tft-header">
          <div className="compare-tft-header-main">
            <div className="compare-tft-title-group">
              <span className="compare-tft-emblem">
                <Scale size={18} />
              </span>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2>So sánh song song {totalCount} mô hình</h2>
                  <span className="solution-mode-pill">{modeLabel(mode)}</span>
                  <span className={allDone ? "solution-verified-pill" : "compare-tft-progress-pill"}>
                    {!allDone && <LoaderCircle size={12} className="animate-spin" />}
                    {allDone
                      ? `Hoàn tất ${totalCount}/${totalCount} mô hình`
                      : `Đã xong ${completedCount}/${totalCount} mô hình · ${elapsedSec}s`}
                  </span>
                </div>
                <p className="compare-tft-query" title={query}>
                  <strong>Đề bài:</strong> {query}
                </p>
              </div>
            </div>

            <div className="compare-tft-header-actions">
              <button
                type="button"
                className="soft small"
                disabled={completedCount === 0}
                onClick={onExportMarkdown}
              >
                <Download size={14} /> Xuất báo cáo (.md)
              </button>
              <button type="button" className="quiet small" onClick={onClose}>
                <X size={16} /> Thu gọn
              </button>
            </div>
          </div>
        </header>

        <div className={`compare-tft-grid ${colClass}`}>
          {items.map(({ stub, side }) => {
            const accent = tierAccent(stub.model_key, side);
            const icon = tierIcon(stub.model_key, side);
            const label = modelDisplayLabel(stub.model_key, side?.model_label || stub.model_label);
            const fmt = side?.prompt_format || stub.prompt_format;

            return (
              <section
                key={stub.model_key}
                className={`compare-tft-card compare-tft-accent-${accent}`}
                aria-label={label}
              >
                <div className="compare-tft-card-head">
                  <div className="compare-tft-card-title">
                    {icon}
                    <span>{label}</span>
                  </div>
                  <div className="compare-tft-card-meta">
                    {fmt && <span className="compare-meta-chip">{promptFormatLabel(fmt)}</span>}
                    {side ? (
                      <>
                        <span className="compare-meta-chip">
                          <Clock size={11} /> {(side.latency_ms / 1000).toFixed(2)}s
                        </span>
                        <span className="compare-meta-chip">
                          <ShieldCheck size={11} /> {side.verified_citations_count}/{side.total_citations_count} căn cứ
                        </span>
                        {side.symbolic_status && side.symbolic_status !== "NOT_APPLICABLE" && (
                          <span className="compare-meta-chip">{symbolicStatusLabel(side.symbolic_status)}</span>
                        )}
                      </>
                    ) : (
                      <span className="compare-meta-chip loading">
                        <LoaderCircle size={11} className="animate-spin" />
                        {retrievalDone ? "Đang phân tích..." : "Đang truy xuất..."}
                      </span>
                    )}
                  </div>
                </div>

                <div className="compare-tft-card-body">
                  {side ? (
                    <div className="answer-body text-sm">
                      <LegalMarkdownRenderer content={side.answer || ""} />
                    </div>
                  ) : (
                    <div className="compare-tft-skeleton">
                      <p className="sub">
                        {retrievalDone
                          ? `Đã nạp ${evidenceCount ?? "đủ"} căn cứ pháp lý. Mô hình đang viết lời giải chuẩn barem…`
                          : "Đang truy xuất điều luật & giáo trình liên quan…"}
                      </p>
                      <div className="skeleton-line w-11/12" />
                      <div className="skeleton-line w-4/5" />
                      <div className="skeleton-line w-full" />
                      <div className="skeleton-line w-3/4" />
                      <div className="skeleton-line w-5/6" />
                    </div>
                  )}
                </div>

                <footer className="compare-tft-card-foot">
                  <button
                    type="button"
                    className="primary small flex-1"
                    disabled={!side || side.status === "error"}
                    onClick={() => onSelectForReading(stub.model_key)}
                  >
                    <span>Chọn &amp; Mở đọc toàn trang</span>
                    <ArrowUpRight size={14} />
                  </button>
                  <button
                    type="button"
                    className="soft small"
                    disabled={!side || !side.answer}
                    onClick={() => side && void copySide(side)}
                    title="Sao chép lời giải của mô hình này"
                  >
                    {copiedKey === stub.model_key ? <Check size={14} /> : <Copy size={14} />}
                  </button>
                </footer>
              </section>
            );
          })}
        </div>
      </div>
    </div>,
    document.body,
  );
}
