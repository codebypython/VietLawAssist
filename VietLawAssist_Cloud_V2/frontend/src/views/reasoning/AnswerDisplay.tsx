import React from "react";
import { AlertTriangle, Copy, Eye, FileDown, Lock, RotateCcw, ThumbsDown, ThumbsUp } from "lucide-react";
import type { ChatMessage, HighlightedEvidence, StatuteRequest } from "@/api/types";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import { Badge } from "@/components/ui/badge";
import { CardSkeleton } from "@/components/ui/skeleton";
import { CitationPanel } from "@/views/reasoning/CitationPanel";
import { PipelineTracePanel } from "@/views/reasoning/PipelineTracePanel";

export interface AnswerDisplayProps {
  message: ChatMessage;
  pairedUserQuery: string;
  isInspected: boolean;
  isThinkOpen: boolean;
  isDiffOpen: boolean;
  isStreamingGlobal: boolean;
  actionFeedback?: string;
  highlightedEvidence: HighlightedEvidence | null;
  onToggleThink: () => void;
  onToggleDiff: () => void;
  onCopyAnswer: () => void;
  onExportAuditMarkdown: () => void;
  onRerunQuery: () => void;
  onInspectXray: () => void;
  onSubmitFeedback?: (rating: 1 | -1) => void;
  onOpenStatute: (req: StatuteRequest) => void;
  onHighlightEvidence: (ev: HighlightedEvidence) => void;
  onClearHighlight: () => void;
  onSelectEvidence: (ev: HighlightedEvidence, req: StatuteRequest) => void;
}

export function AnswerDisplay({
  message,
  pairedUserQuery,
  isInspected,
  isThinkOpen,
  isDiffOpen,
  isStreamingGlobal,
  actionFeedback,
  highlightedEvidence,
  onToggleThink,
  onToggleDiff,
  onCopyAnswer,
  onExportAuditMarkdown,
  onRerunQuery,
  onInspectXray,
  onSubmitFeedback,
  onOpenStatute,
  onHighlightEvidence,
  onClearHighlight,
  onSelectEvidence,
}: AnswerDisplayProps) {
  const telem = message.telemetry;
  const prov = message.provenance || telem?.provenance;
  const anchor = message.symbolicAnchor;
  const tables = anchor?.scenarios ?? [
    { condition: "", structured_table: anchor?.structured_table ?? [] },
  ];
  const streamError = message.streamError;

  return (
    <article
      className={`fm-glow-card space-y-3.5 rounded-2xl transition-all ${
        isInspected
          ? "border-l-2 border-frost-accent bg-frost-surface/40 pl-3.5 sm:pl-4 pr-3 py-3 ring-1 ring-frost-accent/20"
          : "p-1"
      }`}
    >
      {message.id !== "welcome" && (
        <PipelineTracePanel
          message={message}
          isThinkOpen={isThinkOpen}
          onToggleThink={onToggleThink}
        />
      )}

      {/* Optimistic Symbolic Anchor (locked before first LLM token) */}
      {anchor && (
        <div
          aria-label="Symbolic Anchor tất định"
          className="rounded-xl border border-frost-accent/35 bg-frost-accent/5 p-3.5 space-y-2.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Lock className="h-3.5 w-3.5 stroke-[1.5] text-frost-accent" aria-hidden="true" />
              <span className="text-xs font-semibold text-frost-primary">
                Symbolic Anchor (Đã khóa trước suy luận LLM)
              </span>
            </div>
            <Badge variant="accent">{anchor.mode}</Badge>
          </div>
          <div className="text-xs font-medium text-frost-primary">{anchor.verdict}</div>
          {anchor.scenarios?.length && anchor.assumptions?.length ? (
            <div className="text-xs text-frost-secondary">
              Giả định chung: {anchor.assumptions.join(", ")}.
            </div>
          ) : null}
          {tables.map(({ condition, structured_table: rows }) => rows.length > 0 && (
            <div key={condition} className="overflow-x-auto space-y-1.5">
              {condition && (
                <p className="text-xs font-medium text-frost-primary">{condition}</p>
              )}
              <table className="w-full text-[11px] font-mono border-collapse">
                <thead>
                  <tr className="border-b border-frost-border text-frost-muted text-left">
                    {Object.keys(rows[0]).map((col) => (
                      <th key={col} className="py-1 pr-3 font-medium">
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, idx) => (
                    <tr key={idx} className="border-b border-frost-border/40 text-frost-secondary">
                      {Object.values(row).map((val, cIdx) => (
                        <td key={cIdx} className="py-1 pr-3 tabular-nums">
                          {typeof val === "number" ? val.toLocaleString("vi-VN") : String(val)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
          {anchor.citations?.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {anchor.citations.map((cit) => (
                <Badge key={cit} variant="muted">
                  {cit}
                </Badge>
              ))}
            </div>
          )}
        </div>
      )}

      {streamError && (
        <div
          role="alert"
          className="rounded-xl border border-frost-danger/40 bg-frost-danger/10 p-3 flex items-start gap-2.5 text-xs text-frost-danger"
        >
          <AlertTriangle className="h-4 w-4 stroke-[1.5] shrink-0 mt-0.5" aria-hidden="true" />
          <div className="space-y-0.5">
            <div className="font-semibold">
              [{streamError.code}] {streamError.retryable ? "Lỗi tạm thời" : "Lỗi luồng suy luận"}
            </div>
            <div className="text-frost-secondary">{streamError.message}</div>
          </div>
        </div>
      )}

      {message.id !== "welcome" && (
        <CitationPanel
          message={message}
          isInspected={isInspected}
          highlightedEvidence={highlightedEvidence}
          isDiffOpen={isDiffOpen}
          onToggleDiff={onToggleDiff}
          onClearHighlight={onClearHighlight}
          onSelectEvidence={onSelectEvidence}
          onOpenStatute={onOpenStatute}
        />
      )}

      {message.answer ? (
        <LegalMarkdownRenderer
          content={message.answer}
          onOpenStatute={onOpenStatute}
          highlightedEvidence={isInspected ? highlightedEvidence : null}
          onHighlightEvidence={onHighlightEvidence}
        />
      ) : message.isStreaming ? (
        <CardSkeleton lines={4} />
      ) : null}

      {message.id !== "welcome" && (
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-frost-border/60">
          <div className="flex flex-wrap items-center gap-1.5">
            {(prov?.mode || prov?.routing?.archetype) && (
              <Badge variant="accent">{prov?.mode || prov?.routing?.archetype}</Badge>
            )}
            {(anchor || prov?.symbolic_proof) && (
              <Badge variant="success">Symbolic Anchor</Badge>
            )}
            {actionFeedback && <Badge variant="accent">{actionFeedback}</Badge>}
          </div>

          <div className="flex flex-wrap items-center gap-1">
            {!message.isStreaming && message.answer && (
              <>
                {onSubmitFeedback && (
                  <>
                    <button
                      type="button"
                      onClick={() => onSubmitFeedback(1)}
                      aria-label="Đánh giá hữu ích"
                      className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs transition-colors cursor-pointer ${
                        message.feedbackSubmitted === 1
                          ? "bg-frost-success/15 text-frost-success"
                          : "text-frost-muted hover:text-frost-primary hover:bg-frost-elevated"
                      }`}
                    >
                      <ThumbsUp className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => onSubmitFeedback(-1)}
                      aria-label="Báo lỗi câu trả lời"
                      className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs transition-colors cursor-pointer ${
                        message.feedbackSubmitted === -1
                          ? "bg-frost-danger/15 text-frost-danger"
                          : "text-frost-muted hover:text-frost-primary hover:bg-frost-elevated"
                      }`}
                    >
                      <ThumbsDown className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={onCopyAnswer}
                  aria-label="Sao chép bài giải"
                  className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs text-frost-muted hover:text-frost-primary hover:bg-frost-elevated active:scale-[0.98] transition-all cursor-pointer"
                >
                  <Copy className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Sao chép</span>
                </button>
                <button
                  type="button"
                  onClick={onExportAuditMarkdown}
                  aria-label="Xuất hồ sơ kiểm toán Markdown"
                  className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs text-frost-muted hover:text-frost-primary hover:bg-frost-elevated active:scale-[0.98] transition-all cursor-pointer"
                >
                  <FileDown className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Xuất .md</span>
                </button>
                {pairedUserQuery && (
                  <button
                    type="button"
                    disabled={isStreamingGlobal}
                    onClick={onRerunQuery}
                    aria-label="Chạy lại truy vấn"
                    className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs text-frost-muted hover:text-frost-primary hover:bg-frost-elevated active:scale-[0.98] transition-all cursor-pointer disabled:opacity-40"
                  >
                    <RotateCcw className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    <span>Chạy lại</span>
                  </button>
                )}
              </>
            )}
            <button
              type="button"
              onClick={onInspectXray}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium active:scale-[0.98] transition-all cursor-pointer ${
                isInspected
                  ? "bg-frost-accent/15 text-frost-accent"
                  : "text-frost-muted hover:text-frost-primary hover:bg-frost-elevated"
              }`}
            >
              <Eye className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
              <span>{isInspected ? "Đang xem X-Ray" : "Xem X-Ray"}</span>
            </button>
          </div>
        </div>
      )}
    </article>
  );
}
