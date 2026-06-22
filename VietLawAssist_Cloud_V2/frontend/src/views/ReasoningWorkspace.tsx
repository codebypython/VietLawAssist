import React, { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowRight, Check, Copy, FileEdit, RotateCcw, Sparkles, X } from "lucide-react";
import { apiClient } from "@/api/client";
import type { ChatMessage, HighlightedEvidence, StatuteRequest } from "@/api/types";
import ProvenanceInspector from "@/components/ProvenanceInspector";
import { Button } from "@/components/ui/button";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { AnswerDisplay } from "@/views/reasoning/AnswerDisplay";
import { buildAuditMarkdownDossier, CANONICAL_TEMPLATES } from "@/views/reasoning/constants";
import { QueryComposer } from "@/views/reasoning/QueryComposer";

const HERO_ROUTER_STAGES = [
  {
    step: "01",
    label: "Tiền xử lý OCR",
    tool: "QueryPreprocessor & LegalAbbr",
    role: "Khử lỗi dính chữ 'đ', bung từ viết tắt & tách đề đa câu",
    metric: "< 1.5 ms • 45+ thuật ngữ",
    actionLabel: "Nạp mẫu OCR",
    actionType: "preload-ocr" as const,
  },
  {
    step: "02",
    label: "RAG V2 BGE-M3",
    tool: "SQLite FTS5 + BAAI/bge-m3 + Reranker V2",
    role: "Kết hợp từ khóa BM25 & ngữ nghĩa đa ngôn ngữ + Reranker V2 qua RRF k=60",
    metric: "Top-K thực định • BGE-M3",
    actionLabel: "Đối chiếu Điều 644",
    actionType: "open-statute" as const,
  },
  {
    step: "03",
    label: "Symbolic Anchor",
    tool: "Two-Pass Slot + Symbolic Anchor V2",
    role: "Giải bài toán chia thừa kế (Fraction + Hamilton) & tuổi TNHS không sai số",
    metric: "100% chính xác số học",
    actionLabel: "Nạp mẫu thừa kế",
    actionType: "preload-inherit" as const,
  },
  {
    step: "04",
    label: "Cloud LLM",
    tool: "Qwen2.5-7B-AWQ vLLM + Chuỗi <think>",
    role: "Tổng hợp lời giải theo Barem 5 bước ĐHBK Đà Nẵng qua SSE V2",
    metric: "Stream SSE • Cloud V2",
    actionLabel: "Mở bảng X-Ray",
    actionType: "open-xray" as const,
  },
  {
    step: "05",
    label: "Abstain Gate",
    tool: "Citation Guardrail & Abstain Gate",
    role: "Đối soát 100% điều luật thực định trên vietlaw_v2.db chống ảo giác",
    metric: "Precision 100% • Abstain Gate",
    actionLabel: "Kiểm chứng trên X-Ray",
    actionType: "open-xray" as const,
  },
];

const XRAY_WIDTH_KEY = "vietlaw_xray_width_v1";
const XRAY_DEFAULT_WIDTH = 412;
const XRAY_MIN_WIDTH = 320;
const XRAY_MAX_WIDTH = 620;

function clampXrayWidth(val: number): number {
  if (!Number.isFinite(val)) return XRAY_DEFAULT_WIDTH;
  return Math.min(XRAY_MAX_WIDTH, Math.max(XRAY_MIN_WIDTH, Math.round(val)));
}

function getInitialXrayWidth(): number {
  try {
    const saved = Number(localStorage.getItem(XRAY_WIDTH_KEY));
    if (Number.isFinite(saved) && saved >= XRAY_MIN_WIDTH) {
      return clampXrayWidth(saved);
    }
  } catch (_e) {
    // ignore storage fallback
  }
  return XRAY_DEFAULT_WIDTH;
}

export interface ReasoningWorkspaceProps {
  activeModel?: string;
  showRightXray: boolean;
  onSetShowRightXray: (open: boolean) => void;
  onOpenStatute: (req: StatuteRequest) => void;
  onTelemetryCompleted?: (telemetry: any) => void;
}

export default function ReasoningWorkspace({
  activeModel = "cloud-v2",
  showRightXray,
  onSetShowRightXray,
  onOpenStatute,
  onTelemetryCompleted,
}: ReasoningWorkspaceProps) {
  const {
    activeSession,
    inputQuery,
    setInputQuery,
    archetypeMode,
    setArchetypeMode,
    isStreaming,
    selectedMessageId,
    setSelectedMessageId,
    submitQuery,
    submitMessageFeedback,
    stopStream,
  } = useWorkspaceSessions();

  const [expandedThinkIds, setExpandedThinkIds] = useState<Record<string, boolean>>({});
  const [rawDiffIds, setRawDiffIds] = useState<Record<string, boolean>>({});
  const [highlightedEvidence, setHighlightedEvidence] = useState<HighlightedEvidence | null>(null);
  const [actionFeedbackMap, setActionFeedbackMap] = useState<Record<string, string>>({});
  const [copiedPromptId, setCopiedPromptId] = useState<string | null>(null);
  const [userScrolledUp, setUserScrolledUp] = useState<boolean>(false);
  const [scrollProgress, setScrollProgress] = useState<number>(0);
  const [selectedRouterStep, setSelectedRouterStep] = useState<string>("01");
  const [xrayWidth, setXrayWidth] = useState<number>(getInitialXrayWidth);
  const [corpusStats, setCorpusStats] = useState<{ articles: number; codes: number }>({
    articles: 250,
    codes: 11,
  });

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const prevSessionIdRef = useRef<string>(activeSession.id);
  const prevMsgCountRef = useRef<number>(0);
  const xrayDragRef = useRef<{ startX: number; startWidth: number } | null>(null);

  const realMessages = activeSession.messages.filter((m) => m.id !== "welcome");
  const isEmptySession = realMessages.length === 0;
  const lastMessage = realMessages[realMessages.length - 1];

  useEffect(() => {
    try {
      localStorage.setItem(XRAY_WIDTH_KEY, String(xrayWidth));
    } catch (_e) {
      // ignore storage errors
    }
  }, [xrayWidth]);

  useEffect(() => {
    let cancelled = false;
    apiClient
      .getCorpusCodes()
      .then((res: any) => {
        if (cancelled) return;
        const totalArticles = Number(res?.total_articles);
        const totalCodes = Number(res?.total_codes);
        if (Number.isFinite(totalArticles) && totalArticles > 0) {
          setCorpusStats({
            articles: totalArticles,
            codes: Number.isFinite(totalCodes) && totalCodes > 0 ? totalCodes : 11,
          });
        }
      })
      .catch(() => {
        // retain fallback counts when offline
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    setHighlightedEvidence(null);
    setUserScrolledUp(false);
    setScrollProgress(0);
    prevSessionIdRef.current = activeSession.id;
    prevMsgCountRef.current = realMessages.length;
    const el = scrollContainerRef.current;
    if (el && realMessages.length > 0) {
      el.scrollTop = el.scrollHeight;
    }
  }, [activeSession.id]);

  const handleScrollContainer = useCallback(() => {
    const el = scrollContainerRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setUserScrolledUp(distanceFromBottom > 80);
    const maxScroll = el.scrollHeight - el.clientHeight;
    const ratio = maxScroll > 0 ? Math.min(1, Math.max(0, el.scrollTop / maxScroll)) : 0;
    setScrollProgress(ratio);
  }, []);

  useEffect(() => {
    if (isEmptySession) return;
    const msgAdded = realMessages.length > prevMsgCountRef.current;
    prevMsgCountRef.current = realMessages.length;

    if (msgAdded && !userScrolledUp) {
      const el = scrollContainerRef.current;
      if (el) {
        el.scrollTop = el.scrollHeight;
      }
    }
  }, [realMessages.length, isEmptySession, userScrolledUp]);

  useEffect(() => {
    if (!isStreaming || isEmptySession || userScrolledUp) return;
    const el = scrollContainerRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [isStreaming, isEmptySession, userScrolledUp, lastMessage?.answer, lastMessage?.think]);

  const scrollToBottom = () => {
    setUserScrolledUp(false);
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  const setTransientFeedback = (msgId: string, text: string) => {
    setActionFeedbackMap((prev) => ({ ...prev, [msgId]: text }));
    setTimeout(() => {
      setActionFeedbackMap((prev) => {
        if (prev[msgId] !== text) return prev;
        const next = { ...prev };
        delete next[msgId];
        return next;
      });
    }, 2800);
  };

  const handleCopyPrompt = async (msg: ChatMessage) => {
    const text = msg.content || "";
    if (!text) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      }
      setCopiedPromptId(msg.id);
      setTimeout(() => {
        setCopiedPromptId((prev) => (prev === msg.id ? null : prev));
      }, 1800);
    } catch (_e) {
      // ignore clipboard errors
    }
  };

  const handleCopyAnswer = async (msg: ChatMessage) => {
    if (!msg?.answer) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(msg.answer);
      }
      setTransientFeedback(msg.id, "Đã sao chép");
    } catch (_e) {
      setTransientFeedback(msg.id, "Sẵn sàng sao chép");
    }
  };

  const handleExportAuditMarkdown = async (msg: ChatMessage, userQuery: string) => {
    const mdContent = buildAuditMarkdownDossier(msg, userQuery, activeModel);
    try {
      const blob = new Blob([mdContent], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `vietlaw_audit_dossier_${msg.id}.md`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (_e) {
      // ignore fallback
    }
    setTransientFeedback(msg.id, "Đã xuất .md");
  };

  const assistantMessages = activeSession.messages.filter(
    (m) => m.role === "assistant" && m.id !== "welcome"
  );
  const inspectedMessage =
    assistantMessages.find((m) => m.id === selectedMessageId) ||
    assistantMessages[assistantMessages.length - 1] ||
    null;

  const activeRouterStage =
    HERO_ROUTER_STAGES.find((st) => st.step === selectedRouterStep) || HERO_ROUTER_STAGES[0];

  const handleRouterStageAction = (actionType: (typeof HERO_ROUTER_STAGES)[number]["actionType"]) => {
    if (actionType === "preload-ocr") {
      const ocrTpl = CANONICAL_TEMPLATES.find((t) => t.code === "MULTI_EXAM") || CANONICAL_TEMPLATES[5];
      if (ocrTpl) setInputQuery(ocrTpl.query);
      return;
    }
    if (actionType === "preload-inherit") {
      const inhTpl = CANONICAL_TEMPLATES.find((t) => t.code === "INHERIT_MATH") || CANONICAL_TEMPLATES[0];
      if (inhTpl) setInputQuery(inhTpl.query);
      return;
    }
    if (actionType === "open-statute") {
      onOpenStatute({
        articleNumber: 644,
        lawCode: "BLDS2015",
        label: "Điều 644 BLDS 2015",
      });
      return;
    }
    onSetShowRightXray(true);
  };

  return (
    <div className="flex-1 flex overflow-hidden bg-frost-canvas relative">
      <main className="flex-1 flex flex-col min-w-0 overflow-hidden relative">
        {!isEmptySession && (
          <div
            aria-hidden="true"
            className="fm-scroll-progress w-full shrink-0"
            style={{ "--scroll-progress": scrollProgress } as React.CSSProperties}
          />
        )}
        {isEmptySession ? (
          /* Editorial Centered Empty State Hero (freemodel.in-inspired) */
          <div className="relative flex-1 overflow-y-auto fm-fx-field px-4 sm:px-6 py-4 sm:py-6 flex flex-col items-center">
            <div
              aria-hidden="true"
              className="fm-arch-grid absolute inset-0"
            />
            <div
              aria-hidden="true"
              className="fm-fx-spotlight"
            />
            <div className="relative z-10 max-w-3xl w-full space-y-4 sm:space-y-5 sm:my-auto">
              <div className="text-center space-y-2">
                <div className="flex items-center justify-center">
                  <span className="fm-eyebrow">
                    CHUẨN BAREM ĐHBK ĐÀ NẴNG • CLOUD V2
                  </span>
                </div>

                <h2 className="text-2xl sm:text-3xl font-semibold tracking-tight text-frost-primary leading-tight">
                  Tra cứu &amp; giải đề pháp luật{" "}
                  <span className="italic font-serif font-normal text-frost-accent">
                    tất định, minh bạch
                  </span>
                </h2>

                <p className="text-sm text-frost-secondary max-w-2xl mx-auto">
                  Đối soát trực tiếp {corpusStats.articles}+ điều luật thực định ({corpusStats.codes} văn bản QPPL), 9 chương giáo trình &amp; Neuro-Symbolic V2.
                </p>
              </div>

              {/* 5-Stage Neuro-Symbolic V2 Live Router Strip */}
              <div
                aria-label="Luồng định tuyến Neuro-Symbolic V2 5 chặng"
                className="relative rounded-xl border border-frost-border bg-frost-surface/90 px-3 py-2 shadow-sm fm-ring-border fm-glow-card"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5 mb-1.5 border-b border-frost-border/60">
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-frost-secondary">
                    <Sparkles className="h-3.5 w-3.5 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                    <span>Neuro-Symbolic V2 Router</span>
                  </span>
                  <span className="font-mono text-[10.5px] text-frost-muted">
                    MODEL: {(activeModel || "CLOUD V2").toUpperCase()} • ANCHOR + ABSTAIN GATE
                  </span>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-1.5">
                  {HERO_ROUTER_STAGES.map((stage, idx) => {
                    const isSelected = activeRouterStage.step === stage.step;
                    return (
                      <div
                        key={stage.step}
                        role="button"
                        tabIndex={0}
                        aria-pressed={isSelected}
                        onMouseEnter={() => setSelectedRouterStep(stage.step)}
                        onFocus={() => setSelectedRouterStep(stage.step)}
                        onClick={() => setSelectedRouterStep(stage.step)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            setSelectedRouterStep(stage.step);
                          }
                        }}
                        className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 min-w-0 transition-colors cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-frost-accent ${
                          isSelected
                            ? "border-frost-accent bg-frost-accent/10 text-frost-primary"
                            : "border-frost-border/80 bg-frost-rail/70 text-frost-secondary hover:border-frost-accent/50"
                        }`}
                      >
                        <span className="font-mono text-[10px] font-semibold text-frost-accent shrink-0">
                          {stage.step}
                        </span>
                        <span className="text-[11px] font-medium text-frost-primary truncate">
                          {stage.label}
                        </span>
                        {idx < HERO_ROUTER_STAGES.length - 1 && (
                          <ArrowRight className="hidden lg:block h-3 w-3 stroke-[1.5] text-frost-muted ml-auto shrink-0" aria-hidden="true" />
                        )}
                      </div>
                    );
                  })}
                </div>
                <div className="mt-1.5 pt-1.5 border-t border-frost-border/60 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="flex flex-wrap items-center gap-1.5 min-w-0 text-frost-secondary">
                    <span className="font-mono text-[10.5px] font-semibold text-frost-accent">
                      {activeRouterStage.tool}
                    </span>
                    <span aria-hidden="true" className="text-frost-muted">•</span>
                    <span className="truncate">{activeRouterStage.role}</span>
                    <span aria-hidden="true" className="hidden sm:inline text-frost-muted">•</span>
                    <span className="hidden sm:inline font-mono text-[10px] text-frost-muted">
                      {activeRouterStage.metric}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleRouterStageAction(activeRouterStage.actionType)}
                    className="group inline-flex items-center gap-1 text-[10.5px] font-medium text-frost-accent hover:underline shrink-0 cursor-pointer"
                  >
                    <span>{activeRouterStage.actionLabel}</span>
                    <ArrowRight className="h-3 w-3 stroke-[1.5] fm-arrow-nudge" aria-hidden="true" />
                  </button>
                </div>
              </div>

              <QueryComposer
                centered
                inputQuery={inputQuery}
                onChangeQuery={setInputQuery}
                archetypeMode={archetypeMode}
                onChangeArchetype={setArchetypeMode}
                isStreaming={isStreaming}
                activeModel={activeModel}
                onSubmit={() => submitQuery(undefined, activeModel, onTelemetryCompleted)}
                onStopStream={stopStream}
              />

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-frost-muted">
                    Đề mẫu chuẩn Barem ĐHBK Đà Nẵng
                  </span>
                  <span className="font-mono text-[10.5px] text-frost-muted">
                    {CANONICAL_TEMPLATES.length} bộ đề chuẩn hóa
                  </span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                  {CANONICAL_TEMPLATES.map((tpl) => (
                    <div
                      key={tpl.code}
                      className="group fm-glow-card fm-card-lift flex flex-col justify-between rounded-xl border border-frost-border bg-frost-surface hover:border-frost-accent/60 transition-colors overflow-hidden"
                    >
                      <button
                        type="button"
                        disabled={isStreaming}
                        onClick={() => submitQuery(tpl.query, activeModel, onTelemetryCompleted)}
                        className="flex-1 text-left p-3 pb-2 hover:bg-frost-elevated/40 transition-colors space-y-1 cursor-pointer disabled:opacity-50"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-[10px] font-medium text-frost-accent">
                            {tpl.modeBadge}
                          </span>
                          <span className="font-mono text-[10px] text-frost-muted">
                            {tpl.code}
                          </span>
                        </div>
                        <div className="text-xs font-semibold text-frost-primary leading-snug break-words">
                          {tpl.title}
                        </div>
                        <div className="text-[11.5px] text-frost-muted line-clamp-2 break-words">
                          {tpl.query}
                        </div>
                        <div className="text-[10.5px] text-frost-secondary pt-0.5 line-clamp-1">
                          {tpl.baremSteps}
                        </div>
                      </button>
                      <div className="px-3 py-1.5 border-t border-frost-border/60 bg-frost-rail/50 flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => setInputQuery(tpl.query)}
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-frost-secondary hover:text-frost-accent transition-colors cursor-pointer"
                        >
                          <FileEdit className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                          <span>Nạp vào ô nhập</span>
                        </button>
                        <span className="inline-flex items-center gap-1 font-mono text-[10px] text-frost-muted">
                          <span>Giải ngay</span>
                          <ArrowRight className="h-3 w-3 stroke-[1.5] fm-arrow-nudge" aria-hidden="true" />
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        ) : (
          /* Active Conversation Stream */
          <>
            <div
              ref={scrollContainerRef}
              onScroll={handleScrollContainer}
              className="flex-1 overflow-y-auto px-4 sm:px-6 py-6"
            >
              <div className="max-w-3xl mx-auto space-y-8">
                {realMessages.map((msg, msgIdx) => {
                  if (msg.role === "user") {
                    const isCopied = copiedPromptId === msg.id;
                    return (
                      <div key={msg.id} className="flex flex-col items-end gap-1.5">
                        <div className="max-w-xl rounded-2xl bg-frost-elevated border border-frost-border px-4 py-3 text-sm text-frost-primary whitespace-pre-wrap leading-relaxed break-words">
                          {msg.content}
                        </div>
                        <div className="flex flex-wrap items-center justify-end gap-2 text-[11px] text-frost-muted px-1">
                          {msg.timestamp && (
                            <span className="font-mono text-[10.5px] tabular-nums">
                              {msg.timestamp}
                            </span>
                          )}
                          <button
                            type="button"
                            onClick={() => handleCopyPrompt(msg)}
                            className="inline-flex items-center gap-1 hover:text-frost-primary transition-colors cursor-pointer"
                          >
                            {isCopied ? (
                              <Check className="h-3 w-3 stroke-[1.75] text-frost-success" aria-hidden="true" />
                            ) : (
                              <Copy className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                            )}
                            <span>{isCopied ? "Đã chép đề" : "Sao chép đề"}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => setInputQuery(msg.content || "")}
                            className="inline-flex items-center gap-1 hover:text-frost-accent transition-colors cursor-pointer"
                          >
                            <RotateCcw className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                            <span>Sửa &amp; nạp lại</span>
                          </button>
                        </div>
                      </div>
                    );
                  }

                  const pairedUserQuery =
                    realMessages
                      .slice(0, msgIdx)
                      .reverse()
                      .find((m) => m.role === "user")?.content ||
                    msg.provenance?.preprocessing?.raw_query ||
                    "";

                  return (
                    <AnswerDisplay
                      key={msg.id}
                      message={msg}
                      pairedUserQuery={pairedUserQuery}
                      isInspected={inspectedMessage?.id === msg.id}
                      isThinkOpen={Boolean(expandedThinkIds[msg.id])}
                      isDiffOpen={Boolean(rawDiffIds[msg.id])}
                      isStreamingGlobal={isStreaming}
                      actionFeedback={actionFeedbackMap[msg.id]}
                      highlightedEvidence={highlightedEvidence}
                      onToggleThink={() =>
                        setExpandedThinkIds((prev) => ({ ...prev, [msg.id]: !prev[msg.id] }))
                      }
                      onToggleDiff={() =>
                        setRawDiffIds((prev) => ({ ...prev, [msg.id]: !prev[msg.id] }))
                      }
                      onCopyAnswer={() => handleCopyAnswer(msg)}
                      onExportAuditMarkdown={() => handleExportAuditMarkdown(msg, pairedUserQuery)}
                      onRerunQuery={() =>
                        submitQuery(pairedUserQuery, activeModel, onTelemetryCompleted)
                      }
                      onInspectXray={() => {
                        setSelectedMessageId(msg.id);
                        onSetShowRightXray(true);
                      }}
                      onSubmitFeedback={async (rating) => {
                        try {
                          await submitMessageFeedback(
                            msg.id,
                            pairedUserQuery,
                            msg.provenance?.mode || archetypeMode || "AUTO",
                            rating
                          );
                          setTransientFeedback(
                            msg.id,
                            rating === 1 ? "Đã ghi nhận hữu ích" : "Đã gửi báo lỗi"
                          );
                        } catch (_e) {
                          setTransientFeedback(msg.id, "Lỗi gửi phản hồi");
                        }
                      }}
                      onOpenStatute={onOpenStatute}
                      onHighlightEvidence={(ev) => {
                        setSelectedMessageId(msg.id);
                        onSetShowRightXray(true);
                        setHighlightedEvidence(ev);
                      }}
                      onClearHighlight={() => setHighlightedEvidence(null)}
                      onSelectEvidence={(ev, req) => {
                        setSelectedMessageId(msg.id);
                        onSetShowRightXray(true);
                        setHighlightedEvidence(ev);
                        onOpenStatute(req);
                      }}
                    />
                  );
                })}
                <div ref={endRef} />
              </div>
            </div>

            {userScrolledUp && (
              <div className="pointer-events-none absolute bottom-36 inset-x-0 flex justify-center z-20 px-4">
                <button
                  type="button"
                  onClick={scrollToBottom}
                  className="pointer-events-auto inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-medium border border-frost-border bg-frost-surface shadow-md text-frost-primary hover:border-frost-accent cursor-pointer transition-colors"
                >
                  <ArrowDown className="h-3.5 w-3.5 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                  <span>Cuộn xuống cuối</span>
                </button>
              </div>
            )}

            <div className="px-4 sm:px-6 pb-4 pt-2 bg-gradient-to-t from-frost-canvas via-frost-canvas to-transparent shrink-0">
              <QueryComposer
                inputQuery={inputQuery}
                onChangeQuery={setInputQuery}
                archetypeMode={archetypeMode}
                onChangeArchetype={setArchetypeMode}
                isStreaming={isStreaming}
                activeModel={activeModel}
                onSubmit={() => submitQuery(undefined, activeModel, onTelemetryCompleted)}
                onStopStream={stopStream}
              />
            </div>
          </>
        )}
      </main>

      {/* Collapsible Right X-Ray Drawer (Default Closed) */}
      {showRightXray && (
        <>
          <div
            className="fixed inset-0 z-30 bg-frost-canvas/75 md:hidden"
            onClick={() => onSetShowRightXray(false)}
          />
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="Kéo để thay đổi độ rộng bảng X-Ray"
            aria-valuenow={xrayWidth}
            aria-valuemin={XRAY_MIN_WIDTH}
            aria-valuemax={XRAY_MAX_WIDTH}
            tabIndex={0}
            data-cursor="col-resize"
            title="Kéo để thay đổi độ rộng (nháy đúp để đặt lại 412px)"
            onPointerDown={(e) => {
              e.preventDefault();
              e.currentTarget.setPointerCapture(e.pointerId);
              xrayDragRef.current = { startX: e.clientX, startWidth: xrayWidth };
            }}
            onPointerMove={(e) => {
              if (!xrayDragRef.current) return;
              const delta = xrayDragRef.current.startX - e.clientX;
              setXrayWidth(clampXrayWidth(xrayDragRef.current.startWidth + delta));
            }}
            onPointerUp={(e) => {
              if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                e.currentTarget.releasePointerCapture(e.pointerId);
              }
              xrayDragRef.current = null;
            }}
            onPointerCancel={() => {
              xrayDragRef.current = null;
            }}
            onDoubleClick={() => setXrayWidth(XRAY_DEFAULT_WIDTH)}
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft") {
                e.preventDefault();
                setXrayWidth((w) => clampXrayWidth(w + 16));
              } else if (e.key === "ArrowRight") {
                e.preventDefault();
                setXrayWidth((w) => clampXrayWidth(w - 16));
              } else if (e.key === "Home") {
                e.preventDefault();
                setXrayWidth(XRAY_MIN_WIDTH);
              } else if (e.key === "End") {
                e.preventDefault();
                setXrayWidth(XRAY_MAX_WIDTH);
              }
            }}
            className="hidden md:flex w-1.5 cursor-col-resize items-center justify-center bg-frost-border/40 hover:bg-frost-accent/50 active:bg-frost-accent transition-colors select-none shrink-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-frost-accent"
          >
            <span aria-hidden="true" className="h-8 w-0.5 rounded-full bg-frost-muted/50" />
          </div>
          <div
            style={{ "--xray-w": `${xrayWidth}px` } as React.CSSProperties}
            className="fixed inset-y-0 right-0 z-40 w-full max-w-md md:static md:max-w-none md:w-[var(--xray-w)] shrink-0 h-full flex flex-col bg-frost-rail"
          >
            <div className="px-4 py-2 border-b border-frost-border bg-frost-surface flex items-center justify-between md:hidden shrink-0">
              <span className="text-xs font-semibold text-frost-primary">Bảng X-Ray suy luận</span>
              <Button
                size="icon"
                variant="ghost"
                aria-label="Đóng bảng X-Ray"
                onClick={() => onSetShowRightXray(false)}
              >
                <X className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
              </Button>
            </div>
            <div className="flex-1 min-h-0">
              <ProvenanceInspector
                message={inspectedMessage}
                onOpenStatute={onOpenStatute}
                highlightedEvidence={highlightedEvidence}
                onHighlightEvidence={setHighlightedEvidence}
                onClose={() => onSetShowRightXray(false)}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
