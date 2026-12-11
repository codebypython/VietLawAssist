import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, ChevronDown, ChevronRight, Sparkles } from "lucide-react";
import type { ChatMessage } from "@/api/types";
import { STAGE_LABELS } from "@/views/reasoning/constants";

export interface PipelineTracePanelProps {
  message: ChatMessage;
  isThinkOpen: boolean;
  onToggleThink: () => void;
}

function formatStageLatency(ms: unknown): string {
  const num = Number(ms);
  if (!Number.isFinite(num) || num < 0) return "0 ms";
  if (num >= 1000) return `${(num / 1000).toFixed(2)}s`;
  if (num >= 10) return `${Math.round(num)} ms`;
  return `${num.toFixed(1)} ms`;
}

export function PipelineTracePanel({
  message,
  isThinkOpen,
  onToggleThink,
}: PipelineTracePanelProps) {
  const telem = message.telemetry;
  const totalMs = telem?.total_latency_ms ?? telem?.total_ms;
  const guardrailPrecision =
    telem?.guardrail?.precision != null
      ? `${Math.round(telem.guardrail.precision * 100)}%`
      : null;

  const guardrailLabel = telem?.guardrail?.citation_scope === "corpus_references"
    ? "Trích dẫn khớp kho"
    : "Xác thực";
  const [elapsedMs, setElapsedMs] = useState(0);
  const startTimeRef = useRef<number | null>(null);

  useEffect(() => {
    if (!message.isStreaming) {
      startTimeRef.current = null;
      return;
    }
    startTimeRef.current = Date.now();
    setElapsedMs(0);
    const timer = setInterval(() => {
      if (startTimeRef.current != null) {
        setElapsedMs(Date.now() - startTimeRef.current);
      }
    }, 100);
    return () => clearInterval(timer);
  }, [message.isStreaming]);

  const isExpanded = isThinkOpen || Boolean(message.isStreaming && !message.answer);
  const pipelineStages: Array<Record<string, any>> = Array.isArray(telem?.pipeline_stages)
    ? telem.pipeline_stages
    : [];

  return (
    <div className="fm-glow-card rounded-xl border border-frost-border bg-frost-rail/70 overflow-hidden">
      <button
        type="button"
        aria-expanded={isExpanded}
        onClick={onToggleThink}
        className="w-full px-3.5 py-2 flex items-center justify-between gap-2 text-left hover:bg-frost-elevated/60 active:scale-[0.995] transition-all cursor-pointer"
      >
        <div className="flex items-center gap-2 min-w-0 text-xs">
          {message.isStreaming ? (
            <Sparkles className="h-3.5 w-3.5 stroke-[1.5] text-frost-accent shrink-0 animate-pulse" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 stroke-[1.5] text-frost-success shrink-0" aria-hidden="true" />
          )}
          <span className="font-medium text-frost-primary truncate">
            {message.isStreaming
              ? `Đang suy luận 5 chặng & đối soát điều luật... ${(elapsedMs / 1000).toFixed(1)}s`
              : `Đã hoàn tất 5 chặng${totalMs ? ` • ${(Number(totalMs) / 1000).toFixed(1)}s` : ""}${
                  guardrailPrecision ? ` • ${guardrailLabel} ${guardrailPrecision}` : ""
                }`}
          </span>
        </div>
        <span className="inline-flex items-center gap-1 text-[11px] text-frost-muted shrink-0">
          <span>{isExpanded ? "Thu gọn" : "Xem suy luận"}</span>
          {isExpanded ? (
            <ChevronDown className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
          )}
        </span>
      </button>

      {isExpanded && (
        <div className="px-3.5 pb-3.5 pt-2 border-t border-frost-border space-y-2.5 bg-frost-surface/60">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-1.5" aria-label="Tiến trình 5 chặng">
            {STAGE_LABELS.map((st, sIdx) => {
              const stageInfo = pipelineStages.find((p) => p.id === st.key);
              const completed = !message.isStreaming || (message.activeStageIndex ?? 0) > sIdx;
              const current = message.isStreaming && (message.activeStageIndex ?? 0) === sIdx;
              const isBypassed = !message.isStreaming && stageInfo?.status === "BYPASSED";

              let metricLabel = "-";
              if (!message.isStreaming && stageInfo) {
                metricLabel = isBypassed ? "Bỏ qua" : formatStageLatency(stageInfo.latency_ms);
              } else if (completed) {
                metricLabel = "OK";
              } else if (current) {
                metricLabel = "...";
              }

              return (
                <div
                  key={st.key}
                  title={stageInfo?.summary || st.short}
                  className={`rounded-lg px-2.5 py-1.5 border font-mono text-[10px] flex items-center justify-between gap-1 ${
                    isBypassed
                      ? "border-frost-border bg-frost-rail text-frost-muted"
                      : completed
                      ? "border-frost-success/30 bg-frost-success/10 text-frost-primary"
                      : current
                      ? "border-frost-accent bg-frost-accent/15 text-frost-accent"
                      : "border-frost-border bg-frost-canvas text-frost-muted"
                  }`}
                >
                  <span className="truncate">{st.short}</span>
                  <span className="shrink-0 tabular-nums">{metricLabel}</span>
                </div>
              );
            })}
          </div>

          {message.think && (
            <pre className="p-3 rounded-lg bg-frost-canvas border border-frost-border font-mono text-xs text-frost-secondary whitespace-pre-wrap leading-relaxed max-h-56 overflow-y-auto break-words">
              {message.think}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
