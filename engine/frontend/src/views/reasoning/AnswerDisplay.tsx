import React from "react";
import { Copy, Eye, FileDown, RotateCcw } from "lucide-react";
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
  onOpenStatute,
  onHighlightEvidence,
  onClearHighlight,
  onSelectEvidence,
}: AnswerDisplayProps) {
  const telem = message.telemetry;
  const prov = message.provenance || telem?.provenance;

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
            {prov?.routing?.archetype && (
              <Badge variant="accent">{prov.routing.archetype}</Badge>
            )}
            {prov?.symbolic_proof && <Badge variant="success">AST Chính xác 100%</Badge>}
            {actionFeedback && <Badge variant="accent">{actionFeedback}</Badge>}
          </div>

          <div className="flex flex-wrap items-center gap-1">
            {!message.isStreaming && message.answer && (
              <>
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
