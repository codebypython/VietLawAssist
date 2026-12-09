import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  LayoutGrid,
  Search,
  Sparkles,
  Table2,
} from "lucide-react";
import { apiClient } from "@/api/client";
import type { StatuteRequest } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardSkeleton } from "@/components/ui/skeleton";
import { StatePanel } from "@/components/ui/state-panel";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export interface CorpusExplorerProps {
  onOpenStatute: (req: StatuteRequest) => void;
  onSendToWorkspace: (prompt: string) => void;
}

const SAMPLE_RAG_QUERIES = [
  "đâm vào đầu làm nạn nhân tử vong",
  "đập vỡ kính xe ô tô của hàng xóm",
  "người nghiện ma túy mất năng lực hành vi dân sự",
  "tuổi chịu trách nhiệm hình sự tội cướp giật tài sản",
];

function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(100, Math.round(value)));
}

export default function CorpusExplorer({
  onOpenStatute,
  onSendToWorkspace,
}: CorpusExplorerProps) {
  const PAGE_SIZE = 40;
  const [mode, setMode] = useState<"hybrid" | "browse">("hybrid");
  const [codesData, setCodesData] = useState<{
    total_codes: number;
    total_articles: number;
    codes: any[];
  }>({ total_codes: 0, total_articles: 0, codes: [] });
  const [selectedCode, setSelectedCode] = useState("");
  const [browseKeyword, setBrowseKeyword] = useState("");
  const [debouncedKeyword, setDebouncedKeyword] = useState("");
  const [browseOffset, setBrowseOffset] = useState(0);
  const [browseViewMode, setBrowseViewMode] = useState<"grid" | "table">("grid");
  const [browseResult, setBrowseResult] = useState<{ total: number; items: any[] }>({
    total: 0,
    items: [],
  });
  const [loadingBrowse, setLoadingBrowse] = useState(false);
  const [browseError, setBrowseError] = useState<string | null>(null);

  const [ragQuery, setRagQuery] = useState(
    "Người thừa kế không phụ thuộc vào nội dung của di chúc Điều 644"
  );
  const [topK, setTopK] = useState(6);
  const [denseMode, setDenseMode] = useState("auto");
  const [ragResponse, setRagResponse] = useState<any>(null);
  const [loadingRag, setLoadingRag] = useState(false);
  const [ragError, setRagError] = useState<string | null>(null);

  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [scrollProgress, setScrollProgress] = useState(0);
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const copyTimerRef = useRef<number | null>(null);

  const handleMainScroll = (e: React.UIEvent<HTMLElement>) => {
    const el = e.currentTarget;
    const max = el.scrollHeight - el.clientHeight;
    setScrollProgress(max > 0 ? Math.min(1, Math.max(0, el.scrollTop / max)) : 0);
  };

  const toggleExpanded = (articleId: string) => {
    setExpandedIds((prev) => ({ ...prev, [articleId]: !prev[articleId] }));
  };

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleCopyCitation = async (key: string, value: string) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
      }
      setCopiedId(key);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => {
        setCopiedId(null);
      }, 1800);
    } catch (_e) {
      // ignore clipboard errors
    }
  };

  useEffect(() => {
    apiClient
      .getCorpusCodes()
      .then((res) => setCodesData(res))
      .catch(() => {});
  }, []);

  // 220ms debounce so typing does not flash loading skeletons on every keystroke
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedKeyword(browseKeyword);
      setBrowseOffset(0);
    }, 220);
    return () => window.clearTimeout(timer);
  }, [browseKeyword]);

  const loadArticles = useCallback(async () => {
    setLoadingBrowse(true);
    setBrowseError(null);
    try {
      const res = await apiClient.getCorpusArticles({
        lawCode: selectedCode,
        q: debouncedKeyword,
        limit: PAGE_SIZE,
        offset: browseOffset,
      });
      setBrowseResult(res);
    } catch (err: any) {
      setBrowseError(err?.message || "Không thể tải danh sách điều luật từ CSDL.");
      setBrowseResult({ total: 0, items: [] });
    } finally {
      setLoadingBrowse(false);
    }
  }, [selectedCode, debouncedKeyword, browseOffset]);

  // Lazy-load browse tab only when activated
  useEffect(() => {
    if (mode === "browse") {
      loadArticles();
    }
  }, [mode, loadArticles]);

  const runHybridSearch = async (overrideQuery?: string) => {
    const targetQ = (overrideQuery !== undefined ? overrideQuery : ragQuery).trim();
    if (!targetQ || loadingRag) return;
    setLoadingRag(true);
    setRagError(null);
    try {
      const res = await apiClient.searchHybrid({
        query: targetQ,
        topK: Number(topK),
        denseMode,
      });
      setRagResponse(res);
    } catch (err: any) {
      setRagError(err?.message || "Lỗi truy xuất Hybrid RAG.");
    } finally {
      setLoadingRag(false);
    }
  };

  useEffect(() => {
    runHybridSearch();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const ragResults: any[] = ragResponse?.results || [];
  const maxRrfScore = Math.max(0.033, ...ragResults.map((r) => Number(r.rrf_score) || 0));
  const maxBm25Score = Math.max(
    1,
    ...ragResults.map((r) => Math.max(0, Number(r.bm25_score ?? r.fts_score) || 0))
  );

  const currentPage = Math.floor(browseOffset / PAGE_SIZE) + 1;
  const totalPages = Math.max(1, Math.ceil(browseResult.total / PAGE_SIZE));
  const pageStart = browseResult.total === 0 ? 0 : browseOffset + 1;
  const pageEnd = Math.min(browseResult.total, browseOffset + browseResult.items.length);

  const renderPagination = (position: "top" | "bottom") => {
    if (browseResult.total <= PAGE_SIZE) return null;
    return (
      <div
        className={`flex items-center justify-between gap-3 font-mono text-xs ${
          position === "bottom" ? "frost-card px-4 py-3 flex-wrap" : ""
        }`}
      >
        {position === "bottom" && (
          <span className="text-frost-muted tabular-nums">
            Hiển thị {pageStart}–{pageEnd} / {browseResult.total} điều luật
          </span>
        )}
        <div className="flex items-center gap-1.5 ml-auto">
          <Button
            size="icon"
            aria-label={position === "top" ? "Trang trước" : "Trang trước (cuối danh sách)"}
            disabled={browseOffset === 0 || loadingBrowse}
            onClick={() => setBrowseOffset((o) => Math.max(0, o - PAGE_SIZE))}
          >
            <ChevronLeft className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
          </Button>
          <span className="text-frost-muted px-1.5 tabular-nums">
            {currentPage}/{totalPages}
          </span>
          <Button
            size="icon"
            aria-label={position === "top" ? "Trang tiếp theo" : "Trang tiếp theo (cuối danh sách)"}
            disabled={browseOffset + PAGE_SIZE >= browseResult.total || loadingBrowse}
            onClick={() => setBrowseOffset((o) => o + PAGE_SIZE)}
          >
            <ChevronRight className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
          </Button>
        </div>
      </div>
    );
  };

  return (
    <main onScroll={handleMainScroll} className="flex-1 overflow-y-auto bg-frost-canvas">
      <div className="sticky top-0 z-20 pointer-events-none">
        <div
          aria-hidden="true"
          className="fm-scroll-progress w-full"
          style={{ "--scroll-progress": scrollProgress } as React.CSSProperties}
        />
      </div>
      <div className="max-w-5xl mx-auto px-4 sm:px-6 py-6 space-y-6">
        <Tabs value={mode} onValueChange={(v) => setMode(v as "hybrid" | "browse")}>
          {/* Architectural Header (freemodel.in/models craft) */}
          <div className="fm-fx-field relative overflow-hidden rounded-2xl border border-frost-border bg-frost-surface p-5 sm:p-6">
            <div className="fm-arch-grid pointer-events-none absolute inset-0" aria-hidden="true" />
            <div className="fm-fx-spotlight" aria-hidden="true" />
            <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-1 min-w-0">
                <div className="fm-eyebrow text-[11px] font-mono uppercase tracking-wider text-frost-muted">
                  PHÁP ĐIỂN &amp; HYBRID RAG V2
                </div>
                <h2 className="text-lg font-semibold text-frost-primary">
                  Pháp điển &amp; Tìm kiếm Ngữ nghĩa
                </h2>
                <p className="text-xs text-frost-secondary">
                  Kết hợp SQLite FTS5 + BAAI/bge-m3 + bge-reranker-v2-m3 (RRF k=60) trên{" "}
                  {codesData.total_articles || 250} điều luật / {codesData.total_codes || 11} đạo luật.
                </p>
              </div>

              <TabsList aria-label="Chế độ tra cứu pháp điển" className="shrink-0">
                <TabsTrigger value="hybrid">Tìm ngữ nghĩa RAG V2</TabsTrigger>
                <TabsTrigger value="browse">
                  Duyệt {codesData.total_articles || 250} điều luật
                </TabsTrigger>
              </TabsList>
            </div>
          </div>

          {/* TAB 1: HYBRID RAG SEARCH */}
          <TabsContent value="hybrid" className="mt-5 space-y-5">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                runHybridSearch();
              }}
              className="rounded-2xl border border-frost-border bg-frost-surface shadow-sm p-4 space-y-3"
            >
              <div className="flex flex-col sm:flex-row gap-2.5">
                <div className="relative flex-1">
                  <Search
                    className="h-4 w-4 stroke-[1.5] text-frost-muted absolute left-3.5 top-1/2 -translate-y-1/2"
                    aria-hidden="true"
                  />
                  <input
                    id="rag-query-input"
                    type="text"
                    aria-label="Câu truy vấn ngữ nghĩa hoặc từ khóa điều luật"
                    value={ragQuery}
                    onChange={(e) => setRagQuery(e.target.value)}
                    placeholder="Ví dụ: đâm vỡ kính ô tô, người nghiện chất kích thích mất năng lực hành vi..."
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-sm text-frost-primary"
                  />
                </div>
                <Button type="submit" variant="primary" size="lg" disabled={loadingRag}>
                  <Search className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
                  <span>{loadingRag ? "Đang tìm..." : "Truy xuất"}</span>
                </Button>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  {SAMPLE_RAG_QUERIES.map((sample) => (
                    <button
                      key={sample}
                      type="button"
                      onClick={() => {
                        setRagQuery(sample);
                        runHybridSearch(sample);
                      }}
                      className="rounded-full px-3 py-1 text-[11px] border border-frost-border bg-frost-rail text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-colors cursor-pointer"
                    >
                      {sample}
                    </button>
                  ))}
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <select
                    aria-label="Chế độ vector dense"
                    value={denseMode}
                    onChange={(e) => setDenseMode(e.target.value)}
                    className="rounded-lg px-2.5 py-1 bg-frost-rail border border-frost-border text-xs text-frost-secondary focus:outline-none"
                  >
                    <option value="auto">BAAI/bge-m3 + Reranker V2</option>
                    <option value="feature_hashing">FTS5 Fast Fallback</option>
                  </select>
                  <select
                    aria-label="Số lượng kết quả Top-K"
                    value={topK}
                    onChange={(e) => setTopK(Number(e.target.value))}
                    className="rounded-lg px-2.5 py-1 bg-frost-rail border border-frost-border text-xs font-mono text-frost-secondary focus:outline-none"
                  >
                    {[3, 5, 6, 10, 15].map((n) => (
                      <option key={n} value={n}>
                        Top {n}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </form>

            {loadingRag && (
              <div className="space-y-3">
                <CardSkeleton lines={3} />
                <CardSkeleton lines={3} />
              </div>
            )}

            {!loadingRag && ragError && (
              <StatePanel
                variant="error"
                title="Truy xuất Hybrid RAG thất bại"
                description={ragError}
                actionLabel="Thử truy xuất lại"
                onAction={() => runHybridSearch()}
              />
            )}

            {!loadingRag && !ragError && ragResponse && ragResults.length === 0 && (
              <StatePanel
                variant="empty"
                title="Không tìm thấy kết quả phù hợp"
                description="Không có điều luật hoặc giáo trình nào khớp với truy vấn hiện tại."
                actionLabel="Dùng truy vấn mẫu"
                onAction={() => {
                  const fallbackQ = "Điều 644 BLDS";
                  setRagQuery(fallbackQ);
                  runHybridSearch(fallbackQ);
                }}
              />
            )}

            {!loadingRag && !ragError && ragResponse && ragResults.length > 0 && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-frost-muted px-1">
                  <span>
                    Tìm thấy{" "}
                    <strong className="text-frost-primary">
                      {ragResponse.total_found ?? ragResults.length}
                    </strong>{" "}
                    kết quả ({ragResponse.sparse_engine} + {ragResponse.dense_engine})
                  </span>
                  <span className="font-mono tabular-nums">{ragResponse.latency_ms} ms</span>
                </div>

                <div className="space-y-3">
                  {ragResults.map((item: any) => {
                    const rrfVal = Number(item.rrf_score) || 0;
                    const bm25Val = Math.max(0, Number(item.bm25_score ?? item.fts_score) || 0);
                    const denseVal = Math.max(0, Number(item.dense_score) || 0);
                    const rrfPct = clampPercent((rrfVal / maxRrfScore) * 100);
                    const bm25Pct = clampPercent((bm25Val / maxBm25Score) * 100);
                    const densePct = clampPercent(denseVal * 100);

                    const citationLabel =
                      item.article_number > 0
                        ? `${item.law_code} · Điều ${item.article_number}`
                        : `${item.law_code} · ${item.article_id}`;
                    const copyKey = `rag_${item.article_id}`;
                    const isCopied = copiedId === copyKey;
                    const isExpanded = Boolean(expandedIds[item.article_id]);

                    return (
                      <div
                        key={item.article_id}
                        className="frost-panel fm-glow-card fm-card-lift p-4 sm:p-5 space-y-3 hover:border-frost-accent/50 transition-colors"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="space-y-1.5 min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge variant="accent" className="font-mono">
                                #{item.rank}
                              </Badge>
                              <Badge>{item.law_code}</Badge>
                              {item.article_number > 0 && (
                                <span className="text-xs font-medium text-frost-muted">
                                  Điều {item.article_number}
                                </span>
                              )}
                              <button
                                type="button"
                                onClick={() => handleCopyCitation(copyKey, citationLabel)}
                                aria-label={`Sao chép mã trích dẫn ${citationLabel}`}
                                className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 border border-frost-border bg-frost-rail hover:border-frost-accent/50 text-[11px] font-mono text-frost-secondary hover:text-frost-primary transition-colors cursor-pointer"
                              >
                                {isCopied ? (
                                  <Check className="h-3 w-3 stroke-[1.5] text-frost-success" aria-hidden="true" />
                                ) : (
                                  <Copy className="h-3 w-3 stroke-[1.5] text-frost-muted" aria-hidden="true" />
                                )}
                                <span>{isCopied ? "Đã sao chép" : citationLabel}</span>
                              </button>
                            </div>
                            <h3 className="text-sm font-semibold text-frost-primary break-words">
                              {item.title}
                            </h3>
                          </div>

                          <div className="flex items-center gap-2 shrink-0">
                            <Button
                              size="sm"
                              onClick={() =>
                                onOpenStatute({ articleId: item.article_id, label: item.title })
                              }
                            >
                              <BookOpen className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                              <span>{item.article_number > 0 ? "Xem nội dung điều luật" : "Xem giáo trình"}</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={() =>
                                onSendToWorkspace(
                                  `Phân tích ý nghĩa pháp lý và cho ví dụ tình huống áp dụng ${item.title} (${item.law_code}).`
                                )
                              }
                            >
                              <Sparkles className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                              <span>Hỏi AI</span>
                            </Button>
                          </div>
                        </div>

                        <div className="space-y-1">
                          <p
                            onClick={() => toggleExpanded(item.article_id)}
                            className={`font-serif text-[14.5px] text-frost-secondary leading-relaxed break-words cursor-pointer ${
                              isExpanded ? "" : "line-clamp-3"
                            }`}
                          >
                            {item.content}
                          </p>
                          <button
                            type="button"
                            onClick={() => toggleExpanded(item.article_id)}
                            className="text-[11px] font-medium text-frost-accent hover:underline cursor-pointer"
                          >
                            {isExpanded ? "Thu gọn" : "Mở rộng đoạn trích"}
                          </button>
                        </div>

                        {/* Visual Score Breakdown Bars */}
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2.5 border-t border-frost-border/60 font-mono text-[11px] text-frost-muted tabular-nums">
                          <div className="flex items-center gap-2">
                            <span className="shrink-0">
                              RRF:{" "}
                              <strong className="text-frost-accent">{rrfVal.toFixed(5)}</strong>
                            </span>
                            <div
                              className="flex-1 h-1.5 rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                              aria-hidden="true"
                            >
                              <div
                                className="h-full rounded-full bg-frost-accent transition-all"
                                style={{ width: `${rrfPct}%` }}
                              />
                            </div>
                          </div>

                          <div className="flex items-center gap-2">
                            <span className="shrink-0">
                              FTS/BM25:{" "}
                              <strong className="text-frost-primary">{bm25Val.toFixed(3)}</strong>
                            </span>
                            <div
                              className="flex-1 h-1.5 rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                              aria-hidden="true"
                            >
                              <div
                                className="h-full rounded-full bg-frost-slate transition-all"
                                style={{ width: `${bm25Pct}%` }}
                              />
                            </div>
                          </div>

                          <div className="flex items-center gap-2">
                            <span className="shrink-0">
                              Dense:{" "}
                              <strong className="text-frost-success">{denseVal.toFixed(4)}</strong>
                            </span>
                            <div
                              className="flex-1 h-1.5 rounded-full bg-frost-rail border border-frost-border/60 overflow-hidden"
                              aria-hidden="true"
                            >
                              <div
                                className="h-full rounded-full bg-frost-success transition-all"
                                style={{ width: `${densePct}%` }}
                              />
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </TabsContent>

          {/* TAB 2: BROWSE STATUTES */}
          <TabsContent value="browse" className="mt-5 space-y-4">
            <div className="frost-card p-4 space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative flex-1 min-w-[220px]">
                  <Search
                    className="h-4 w-4 stroke-[1.5] text-frost-muted absolute left-3 top-1/2 -translate-y-1/2"
                    aria-hidden="true"
                  />
                  <input
                    type="text"
                    aria-label="Lọc điều luật theo số điều hoặc từ khóa"
                    value={browseKeyword}
                    onChange={(e) => {
                      setBrowseKeyword(e.target.value);
                    }}
                    placeholder="Lọc nhanh theo số điều (VD: 644, 12) hoặc nội dung..."
                    className="w-full pl-9 pr-3 py-2 rounded-lg bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-xs text-frost-primary"
                  />
                </div>

                <Badge variant="accent">Khớp {browseResult.total} điều</Badge>

                {/* Card Grid vs Dense Hairline Table Toggle */}
                <div
                  role="group"
                  aria-label="Chế độ hiển thị danh sách điều luật"
                  className="inline-flex items-center rounded-lg border border-frost-border bg-frost-rail p-0.5"
                >
                  <button
                    type="button"
                    aria-pressed={browseViewMode === "grid"}
                    onClick={() => setBrowseViewMode("grid")}
                    className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
                      browseViewMode === "grid"
                        ? "bg-frost-surface text-frost-primary shadow-sm"
                        : "text-frost-muted hover:text-frost-primary"
                    }`}
                  >
                    <LayoutGrid className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    <span>Dạng thẻ</span>
                  </button>
                  <button
                    type="button"
                    aria-pressed={browseViewMode === "table"}
                    onClick={() => setBrowseViewMode("table")}
                    className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
                      browseViewMode === "table"
                        ? "bg-frost-surface text-frost-primary shadow-sm"
                        : "text-frost-muted hover:text-frost-primary"
                    }`}
                  >
                    <Table2 className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    <span>Bảng tra cứu</span>
                  </button>
                </div>

                {renderPagination("top")}
              </div>

              {/* Horizontal Scrollable Law Code Pills */}
              <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
                <button
                  type="button"
                  onClick={() => {
                    setSelectedCode("");
                    setBrowseOffset(0);
                  }}
                  className={`shrink-0 rounded-full px-3 py-1 text-xs font-medium border transition-colors cursor-pointer ${
                    selectedCode === ""
                      ? "border-frost-accent bg-frost-accent/15 text-frost-accent"
                      : "border-frost-border bg-frost-rail text-frost-secondary hover:text-frost-primary"
                  }`}
                >
                  Tất cả ({codesData.total_articles})
                </button>
                {codesData.codes.map((c: any) => (
                  <button
                    key={c.law_code}
                    type="button"
                    onClick={() => {
                      setSelectedCode(c.law_code);
                      setBrowseOffset(0);
                    }}
                    className={`shrink-0 rounded-full px-3 py-1 text-xs font-medium border transition-colors cursor-pointer ${
                      selectedCode === c.law_code
                        ? "border-frost-accent bg-frost-accent/15 text-frost-accent"
                        : "border-frost-border bg-frost-rail text-frost-secondary hover:text-frost-primary"
                    }`}
                  >
                    {c.law_code} ({c.article_count})
                  </button>
                ))}
              </div>
            </div>

            {loadingBrowse && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                <CardSkeleton lines={3} />
                <CardSkeleton lines={3} />
              </div>
            )}

            {!loadingBrowse && browseError && (
              <StatePanel
                variant="error"
                title="Không thể tải danh sách điều luật"
                description={browseError}
                actionLabel="Thử tải lại"
                onAction={loadArticles}
              />
            )}

            {!loadingBrowse && !browseError && browseResult.items.length === 0 && (
              <StatePanel
                variant="empty"
                title="Không có điều luật nào khớp bộ lọc"
                description="Không tìm thấy điều khoản nào phù hợp với từ khóa hoặc đạo luật đang chọn."
                actionLabel="Xóa bộ lọc"
                onAction={() => {
                  setSelectedCode("");
                  setBrowseKeyword("");
                  setDebouncedKeyword("");
                  setBrowseOffset(0);
                }}
              />
            )}

            {!loadingBrowse && !browseError && browseResult.items.length > 0 && (
              <div className="space-y-4">
                {browseViewMode === "grid" ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                    {browseResult.items.map((art: any) => {
                      const copyKey = `browse_grid_${art.article_id}`;
                      const isCopied = copiedId === copyKey;
                      return (
                        <div
                          key={art.article_id}
                          className="frost-panel fm-glow-card fm-card-lift p-4 flex flex-col justify-between gap-3 min-w-0"
                        >
                          <div className="space-y-2">
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <Badge variant="accent">{art.law_code}</Badge>
                                <Badge>Điều {art.article_number}</Badge>
                              </div>
                              <button
                                type="button"
                                onClick={() => handleCopyCitation(copyKey, art.article_id)}
                                aria-label={`Sao chép mã điều luật ${art.article_id}`}
                                className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 border border-frost-border bg-frost-rail hover:border-frost-accent/50 font-mono text-[10px] text-frost-muted hover:text-frost-primary transition-colors cursor-pointer shrink-0"
                              >
                                {isCopied ? (
                                  <Check className="h-3 w-3 stroke-[1.5] text-frost-success" aria-hidden="true" />
                                ) : (
                                  <Copy className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                                )}
                                <span>{isCopied ? "Đã chép" : art.article_id}</span>
                              </button>
                            </div>
                            <h3 className="text-sm font-semibold text-frost-primary break-words">
                              {art.title}
                            </h3>
                            <p className="font-serif text-[13.5px] text-frost-secondary line-clamp-3 leading-relaxed break-words">
                              {art.content}
                            </p>
                          </div>

                          <div className="pt-2.5 border-t border-frost-border/60 flex items-center justify-between gap-2">
                            <span className="text-[11px] text-frost-muted truncate">
                              {art.law_name}
                            </span>
                            <div className="flex items-center gap-2 shrink-0">
                              <Button
                                size="sm"
                                onClick={() =>
                                  onOpenStatute({ articleId: art.article_id, label: art.title })
                                }
                              >
                                Đọc toàn văn
                              </Button>
                              <Button
                                size="sm"
                                variant="primary"
                                onClick={() =>
                                  onSendToWorkspace(
                                    `Phân tích ý nghĩa pháp lý và cho ví dụ tình huống áp dụng ${art.title} (${art.law_name}).`
                                  )
                                }
                              >
                                Hỏi AI
                              </Button>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="frost-panel overflow-x-auto">
                    <table className="w-full text-left border-collapse min-w-[680px]">
                      <thead>
                        <tr className="border-b border-frost-border bg-frost-rail text-[11px] font-mono uppercase tracking-wider text-frost-muted">
                          <th className="py-2.5 px-3.5 font-medium">Mã luật</th>
                          <th className="py-2.5 px-3 font-medium">Điều</th>
                          <th className="py-2.5 px-3 font-medium">Tiêu đề &amp; ID</th>
                          <th className="py-2.5 px-3 font-medium">Tóm tắt</th>
                          <th className="py-2.5 px-3.5 text-right font-medium">Thao tác</th>
                        </tr>
                      </thead>
                      <tbody>
                        {browseResult.items.map((art: any) => {
                          const copyKey = `browse_tbl_${art.article_id}`;
                          const isCopied = copiedId === copyKey;
                          return (
                            <tr
                              key={art.article_id}
                              className="fm-hairline-row border-b border-frost-border/60 last:border-b-0 hover:bg-frost-rail/60 transition-colors align-top"
                            >
                              <td className="py-3 px-3.5 whitespace-nowrap">
                                <Badge variant="accent">{art.law_code}</Badge>
                              </td>
                              <td className="py-3 px-3 font-mono text-xs text-frost-primary whitespace-nowrap tabular-nums">
                                Điều {art.article_number}
                              </td>
                              <td className="py-3 px-3 max-w-[230px]">
                                <div className="text-xs font-semibold text-frost-primary break-words">
                                  {art.title}
                                </div>
                                <button
                                  type="button"
                                  onClick={() => handleCopyCitation(copyKey, art.article_id)}
                                  aria-label={`Sao chép mã điều luật ${art.article_id}`}
                                  className="mt-1 inline-flex items-center gap-1 rounded-full px-2 py-0.5 border border-frost-border bg-frost-rail hover:border-frost-accent/50 font-mono text-[10px] text-frost-muted hover:text-frost-primary transition-colors cursor-pointer"
                                >
                                  {isCopied ? (
                                    <Check className="h-3 w-3 stroke-[1.5] text-frost-success" aria-hidden="true" />
                                  ) : (
                                    <Copy className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                                  )}
                                  <span>{isCopied ? "Đã chép" : art.article_id}</span>
                                </button>
                              </td>
                              <td className="py-3 px-3 max-w-[280px]">
                                <p className="font-serif text-xs text-frost-secondary line-clamp-2 leading-relaxed break-words">
                                  {art.content}
                                </p>
                              </td>
                              <td className="py-3 px-3.5 whitespace-nowrap text-right">
                                <div className="inline-flex items-center gap-1.5">
                                  <Button
                                    size="sm"
                                    onClick={() =>
                                      onOpenStatute({ articleId: art.article_id, label: art.title })
                                    }
                                  >
                                    Đọc toàn văn
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    onClick={() =>
                                      onSendToWorkspace(
                                        `Phân tích ý nghĩa pháp lý và cho ví dụ tình huống áp dụng ${art.title} (${art.law_name}).`
                                      )
                                    }
                                  >
                                    Hỏi AI
                                  </Button>
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}

                {renderPagination("bottom")}
              </div>
            )}
          </TabsContent>
        </Tabs>
      </div>
    </main>
  );
}
