import React from "react";
import { AlertCircle, BookOpen, CheckCircle2, GraduationCap, ShieldAlert } from "lucide-react";
import type { ChatMessage, HighlightedEvidence, StatuteRequest } from "@/api/types";
import { Badge } from "@/components/ui/badge";

const FALLBACK_REASON_LABELS: Record<string, string> = {
  guardrail_auto_corrected: "Hậu kiểm tự động chuẩn hóa trích dẫn",
  tier4_non_destructive_patch: "Bổ sung đối soát Tầng 4 không phá hủy",
  short_response_statutory_override: "Bù nguyên văn pháp điển cho phản hồi ngắn",
  server_offline: "Chế độ tất định khi Cloud LLM ngoại tuyến",
  empty_response: "Khôi phục lời giải từ RAG V2 & Bộ giải tất định",
  partial_subquestion_fallback: "Bù một phần ý phụ từ bộ giải tất định",
  tier2_missing_required_inputs: "Yêu cầu bổ sung dữ kiện đầu vào còn thiếu",
};

export interface CitationPanelProps {
  message: ChatMessage;
  isInspected: boolean;
  highlightedEvidence: HighlightedEvidence | null;
  isDiffOpen: boolean;
  onToggleDiff: () => void;
  onClearHighlight: () => void;
  onSelectEvidence: (ev: HighlightedEvidence, req: StatuteRequest) => void;
  onOpenStatute: (req: StatuteRequest) => void;
}

export function CitationPanel({
  message,
  isInspected,
  highlightedEvidence,
  isDiffOpen,
  onToggleDiff,
  onClearHighlight,
  onSelectEvidence,
  onOpenStatute,
}: CitationPanelProps) {
  const telem = message.telemetry;
  const prov = message.provenance || telem?.provenance;

  const statHits = (prov?.retrieval?.statutory_hits || prov?.statutory_hits || []).filter(
    (h: any) =>
      !h.is_textbook_corpus && h.doc_type !== "textbook" && Number(h.article_number || 0) > 0
  );
  const tbHits = prov?.retrieval?.textbook_hits || prov?.textbook_hits || [];

  const seenVerifiedKeys = new Set<string>();
  const verifiedCitations = (telem?.guardrail?.citations || []).filter((c: any) => {
    if (!c.is_verified) return false;
    const k = c.article_id || `${c.law_code}:${c.article_number}`;
    if (seenVerifiedKeys.has(k)) return false;
    seenVerifiedKeys.add(k);
    return true;
  });

  const seenUnverifiedKeys = new Set<string>();
  const unverifiedCitations = (telem?.guardrail?.citations || []).filter((c: any) => {
    if (c.is_verified) return false;
    const k = `${c.law_code}:${c.article_number}`;
    if (seenUnverifiedKeys.has(k)) return false;
    seenUnverifiedKeys.add(k);
    return true;
  });

  const hasContent =
    verifiedCitations.length > 0 ||
    unverifiedCitations.length > 0 ||
    statHits.length > 0 ||
    tbHits.length > 0 ||
    Boolean(telem?.guardrail_overwritten && telem?.raw_answer);

  if (!hasContent) return null;

  const precisionPct =
    telem?.guardrail?.precision != null
      ? Math.round(Number(telem.guardrail.precision) * 100)
      : 100;
  const fallbackReasonCode = telem?.fallback_reason || "guardrail_auto_corrected";
  const fallbackReasonLabel =
    FALLBACK_REASON_LABELS[fallbackReasonCode] || String(fallbackReasonCode);

  return (
    <div className="space-y-2.5">
      {/* Horizontal Sources Strip (Perplexity style) */}
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-frost-muted">
          Nguồn đối chiếu ({verifiedCitations.length || statHits.length} điều luật
          {tbHits.length > 0 ? ` • ${tbHits.length} giáo trình` : ""})
        </span>
        {isInspected && highlightedEvidence && (
          <button
            type="button"
            onClick={onClearHighlight}
            className="rounded-full px-2.5 py-0.5 text-[11px] font-medium border border-frost-accent/40 bg-frost-accent/10 text-frost-accent cursor-pointer"
          >
            Đang đánh dấu: {highlightedEvidence.label || `Điều ${highlightedEvidence.articleNumber}`} ×
          </button>
        )}
      </div>

      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {verifiedCitations.map((cit: any, idx: number) => {
          const isCitHighlighted =
            isInspected &&
            highlightedEvidence &&
            Number(highlightedEvidence.articleNumber) === Number(cit.article_number) &&
            (!highlightedEvidence.lawCode ||
              !cit.law_code ||
              highlightedEvidence.lawCode === cit.law_code);
          return (
            <button
              key={`vc-${idx}`}
              type="button"
              onClick={() =>
                onSelectEvidence(
                  {
                    articleId: cit.article_id,
                    articleNumber: cit.article_number,
                    lawCode: cit.law_code,
                    label: `${cit.law_code} • Điều ${cit.article_number}`,
                  },
                  {
                    articleId: cit.article_id,
                    articleNumber: cit.article_number,
                    lawCode: cit.law_code,
                    label: cit.raw_text,
                  }
                )
              }
              className={`shrink-0 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium border transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer ${
                isCitHighlighted
                  ? "border-frost-accent bg-frost-accent/15 text-frost-primary"
                  : "border-frost-success/35 bg-frost-success/10 text-frost-success hover:border-frost-success"
              }`}
            >
              <CheckCircle2 className="h-3 w-3 stroke-[1.75]" aria-hidden="true" />
              <span>
                {cit.law_code} • Điều {cit.article_number}
              </span>
            </button>
          );
        })}

        {unverifiedCitations.map((cit: any, idx: number) => (
          <span
            key={`uvc-${idx}`}
            title={cit.details || "Trích dẫn không có trong CSDL thực định cục bộ"}
            className="shrink-0 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium border border-frost-danger/35 bg-frost-danger/10 text-frost-danger"
          >
            <AlertCircle className="h-3 w-3 stroke-[1.75]" aria-hidden="true" />
            <span>Chưa xác thực: {cit.raw_text}</span>
          </span>
        ))}

        {verifiedCitations.length === 0 &&
          statHits.map((h: any) => {
            const artId = h.article_id || h.doc_id;
            return (
              <button
                key={artId}
                type="button"
                onClick={() => onOpenStatute({ articleId: artId, label: h.title })}
                className="shrink-0 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium border border-frost-border bg-frost-surface text-frost-secondary hover:border-frost-accent transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer"
              >
                <BookOpen className="h-3 w-3 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                <span>
                  {h.law_code} • Điều {h.article_number}
                </span>
              </button>
            );
          })}

        {tbHits.map((tb: any, idx: number) => {
          const tbDocId = tb.article_id || tb.doc_id || (tb.id != null ? `CHUNK_${tb.id}` : "");
          const tbTitle = tb.section_title || tb.title || "Học liệu Giáo trình";
          return (
            <button
              key={tbDocId || `tb-${idx}`}
              type="button"
              disabled={!tbDocId}
              onClick={() =>
                tbDocId &&
                onOpenStatute({
                  articleId: tbDocId,
                  label: tbTitle,
                })
              }
              title={tbTitle}
              className="shrink-0 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium border border-frost-border bg-frost-rail text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer disabled:opacity-50"
            >
              <GraduationCap className="h-3 w-3 stroke-[1.5] text-frost-accent shrink-0" aria-hidden="true" />
              <span className="max-w-[200px] truncate">
                {tb.chapter_number ? `Ch.${tb.chapter_number}: ` : "Giáo trình: "}
                {tbTitle}
              </span>
            </button>
          );
        })}

        {telem?.guardrail_overwritten && telem?.raw_answer && (
          <button
            type="button"
            onClick={onToggleDiff}
            className="shrink-0 rounded-full px-3 py-1 text-xs font-medium border border-frost-border bg-frost-elevated text-frost-secondary hover:text-frost-primary transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer"
          >
            {isDiffOpen ? "Ẩn bản thô" : "So sánh trước/sau hậu kiểm"}
          </button>
        )}
      </div>

      {isDiffOpen && telem?.raw_answer && (
        <div className="fm-glow-card p-3.5 rounded-xl bg-frost-rail border border-frost-border space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-frost-border">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-frost-primary">
              <ShieldAlert className="h-3.5 w-3.5 stroke-[1.5] text-frost-warning shrink-0" aria-hidden="true" />
              <span>Phản hồi nguyên bản trước hậu kiểm</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="warning" className="font-mono">
                {fallbackReasonCode}
              </Badge>
              <Badge variant={precisionPct >= 100 ? "success" : "warning"} className="font-mono tabular-nums">
                PRECISION {precisionPct}%
              </Badge>
            </div>
          </div>
          <div className="text-[11px] text-frost-secondary leading-relaxed">
            Can thiệp: <strong className="font-medium text-frost-primary">{fallbackReasonLabel}</strong>
            {telem?.guardrail?.message ? ` — ${telem.guardrail.message}` : ""}
          </div>
          <pre className="p-3 rounded-lg bg-frost-canvas border border-frost-border font-mono text-[11.5px] text-frost-secondary whitespace-pre-wrap break-words max-h-60 overflow-y-auto">
            {telem.raw_answer}
          </pre>
        </div>
      )}
    </div>
  );
}
