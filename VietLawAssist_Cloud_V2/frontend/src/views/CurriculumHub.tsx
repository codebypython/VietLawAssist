import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Lightbulb,
  Search,
  Sparkles,
} from "lucide-react";
import { apiClient } from "@/api/client";
import type { StatuteRequest } from "@/api/types";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardSkeleton } from "@/components/ui/skeleton";
import { StatePanel } from "@/components/ui/state-panel";

export interface CurriculumHubProps {
  onOpenStatute: (req: StatuteRequest) => void;
  onSendToWorkspace: (prompt: string) => void;
}

export default function CurriculumHub({
  onOpenStatute,
  onSendToWorkspace,
}: CurriculumHubProps) {
  const [data, setData] = useState<any>(null);
  const [selectedChapter, setSelectedChapter] = useState<number>(1);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [searchResults, setSearchResults] = useState<any[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searching, setSearching] = useState<boolean>(false);
  const [scrollProgress, setScrollProgress] = useState<number>(0);
  const [activeTocId, setActiveTocId] = useState<string>("section-overview");

  const mainRef = useRef<HTMLElement | null>(null);

  const fetchChapters = useCallback(() => {
    setLoading(true);
    setLoadError(null);
    apiClient
      .getCurriculumChapters()
      .then((res) => {
        setData(res);
        if (res.chapters?.length > 0) {
          setSelectedChapter(res.chapters[0].chapter_number);
        }
      })
      .catch((err: any) => {
        setLoadError(err?.message || "Không thể tải danh mục 9 chương giáo trình.");
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    fetchChapters();
  }, [fetchChapters]);

  // Reset main scroll position and scroll-spy whenever chapter or search state changes
  useEffect(() => {
    if (mainRef.current) {
      mainRef.current.scrollTop = 0;
    }
    setScrollProgress(0);
    setActiveTocId("section-overview");
  }, [selectedChapter, searchResults, searchError]);

  const runCurriculumSearch = async (overrideQuery?: string) => {
    const q = (overrideQuery !== undefined ? overrideQuery : searchQuery).trim();
    if (!q || searching) return;
    setSearching(true);
    setSearchError(null);
    try {
      const res = await apiClient.searchCurriculum(q, 6);
      setSearchResults(res.results || []);
    } catch (err: any) {
      setSearchError(err?.message || "Không thể tìm kiếm trong kho giáo trình SQLite FTS5.");
      setSearchResults(null);
    } finally {
      setSearching(false);
    }
  };

  const handleCurriculumSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    await runCurriculumSearch();
  };

  const chapters: any[] = data?.chapters || [];
  const activeChapter =
    chapters.find((c: any) => c.chapter_number === selectedChapter) ||
    chapters[0] ||
    null;

  const activeChapterIdx = activeChapter
    ? chapters.findIndex((c: any) => c.chapter_number === activeChapter.chapter_number)
    : -1;
  const prevChapter = activeChapterIdx > 0 ? chapters[activeChapterIdx - 1] : null;
  const nextChapter =
    activeChapterIdx >= 0 && activeChapterIdx < chapters.length - 1
      ? chapters[activeChapterIdx + 1]
      : null;

  const selectChapterAndClearSearch = useCallback((chapterNumber: number) => {
    setSearchResults(null);
    setSearchError(null);
    setSelectedChapter(chapterNumber);
  }, []);

  const showToc = Boolean(!loading && !loadError && !searchResults && !searchError && activeChapter);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toUpperCase() || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target?.isContentEditable) {
        return;
      }
      if (loading || searchResults || searchError) return;
      if (e.key === "ArrowLeft" && prevChapter) {
        e.preventDefault();
        selectChapterAndClearSearch(prevChapter.chapter_number);
      } else if (e.key === "ArrowRight" && nextChapter) {
        e.preventDefault();
        selectChapterAndClearSearch(nextChapter.chapter_number);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [loading, searchResults, searchError, prevChapter, nextChapter, selectChapterAndClearSearch]);

  const handleMainScroll = (e: React.UIEvent<HTMLElement>) => {
    const container = e.currentTarget;
    const maxScroll = container.scrollHeight - container.clientHeight;
    setScrollProgress(maxScroll > 0 ? Math.min(1, Math.max(0, container.scrollTop / maxScroll)) : 0);

    if (!showToc || !activeChapter) return;
    const containerTop = container.getBoundingClientRect().top;
    const candidateIds: string[] = [
      "section-overview",
      ...(activeChapter.barem_sections || []).map((sec: any, idx: number) => `barem-${sec.id ?? sec.chunk_id ?? idx}`),
      ...(activeChapter.theory_units || []).map((u: any, idx: number) => `theory-${u.id ?? u.chunk_id ?? idx}`),
    ];
    let currentId = candidateIds[0] || "section-overview";
    for (const id of candidateIds) {
      const node = document.getElementById(id);
      if (!node) continue;
      if (node.getBoundingClientRect().top - containerTop <= 120) {
        currentId = id;
      } else {
        break;
      }
    }
    if (maxScroll > 0 && maxScroll - container.scrollTop <= 8 && candidateIds.length > 0) {
      currentId = candidateIds[candidateIds.length - 1];
    }
    setActiveTocId(currentId);
  };

  const scrollToSection = (sectionId: string) => {
    setActiveTocId(sectionId);
    const target = document.getElementById(sectionId);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  return (
    <div className="flex-1 flex overflow-hidden bg-frost-canvas">
      {/* Column 1: Slim Sticky Chapter Outline */}
      <aside
        aria-label="Danh sách 9 chương giáo trình"
        className="w-64 shrink-0 frost-rail border-r border-frost-border flex-col overflow-hidden hidden lg:flex"
      >
        <div className="p-4 border-b border-frost-border">
          <div className="fm-eyebrow text-[10.5px] font-mono uppercase tracking-wider text-frost-muted mb-1">
            MỤC LỤC CHƯƠNG
          </div>
          <div className="text-xs font-semibold text-frost-primary">Giáo trình PLĐC</div>
          <div className="text-[11px] text-frost-muted mt-0.5 tabular-nums">
            {chapters.length || 9} chương • {data?.total_barem_sections || 23} chuyên đề Barem
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-0.5">
          {chapters.map((ch: any) => {
            const active =
              !searchResults && !searchError && ch.chapter_number === activeChapter?.chapter_number;
            const baremCount = ch.barem_sections?.length || 0;
            const theoryCount = ch.theory_units?.length || 0;
            return (
              <button
                key={ch.chapter_number}
                type="button"
                aria-current={active ? "true" : undefined}
                onClick={() => selectChapterAndClearSearch(ch.chapter_number)}
                className={`w-full rounded-lg px-3 py-2 text-left transition-colors cursor-pointer ${
                  active
                    ? "bg-frost-surface text-frost-primary border border-frost-border shadow-sm"
                    : "text-frost-secondary hover:bg-frost-surface/60 border border-transparent"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold text-frost-accent">
                    Chương {ch.chapter_number}
                  </span>
                  <span className="text-[10.5px] text-frost-muted tabular-nums">
                    {baremCount + theoryCount} mục
                  </span>
                </div>
                <div className="text-xs font-medium mt-0.5 leading-snug line-clamp-2 break-words">
                  {ch.chapter_title}
                </div>
              </button>
            );
          })}
        </div>
      </aside>

      {/* Column 2: Editorial Reading Area */}
      <main ref={mainRef} onScroll={handleMainScroll} className="flex-1 overflow-y-auto min-w-0">
        <div className="sticky top-0 z-20 pointer-events-none">
          <div
            aria-hidden="true"
            className="fm-scroll-progress w-full"
            style={{ "--scroll-progress": scrollProgress } as React.CSSProperties}
          />
        </div>
        <div className="max-w-3xl mx-auto px-4 sm:px-6 py-6 space-y-6">
          <div className="space-y-3">
            <div className="fm-eyebrow text-[11px] font-mono uppercase tracking-wider text-frost-muted">
              GIÁO TRÌNH PHÁP LUẬT ĐẠI CƯƠNG &amp; BAREM DUT
            </div>
            <form onSubmit={handleCurriculumSearch} className="flex flex-wrap items-center gap-2">
              <div className="relative flex-1 min-w-[200px]">
                <Search
                  className="h-4 w-4 stroke-[1.5] text-frost-muted absolute left-3 top-1/2 -translate-y-1/2"
                  aria-hidden="true"
                />
                <input
                  id="curriculum-search-input"
                  type="text"
                  aria-label="Tìm kiếm trong 9 chương giáo trình"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Tìm trong 9 chương (VD: phòng vệ chính đáng, tham nhũng)..."
                  className="w-full pl-9 pr-3 py-2 rounded-xl bg-frost-surface border border-frost-border focus:border-frost-accent focus:outline-none text-xs text-frost-primary"
                />
              </div>
              <Button type="submit" variant="primary" disabled={searching}>
                <Search className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                <span>{searching ? "Đang tìm..." : "Tìm FTS5"}</span>
              </Button>
              {(searchResults || searchError) && (
                <Button
                  onClick={() => {
                    setSearchResults(null);
                    setSearchError(null);
                    setSearchQuery("");
                  }}
                >
                  <ArrowLeft className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                  <span>Quay lại</span>
                </Button>
              )}
            </form>
          </div>

          {loading && (
            <div className="space-y-4">
              <CardSkeleton lines={3} />
              <CardSkeleton lines={4} />
            </div>
          )}

          {!loading && loadError && (
            <StatePanel
              variant="error"
              title="Không thể tải giáo trình & Barem"
              description={loadError}
              actionLabel="Thử tải lại"
              onAction={fetchChapters}
            />
          )}

          {!loading && !loadError && searchError && (
            <StatePanel
              variant="error"
              title="Tìm kiếm giáo trình thất bại"
              description={searchError}
              actionLabel="Thử tìm lại"
              onAction={() => runCurriculumSearch()}
            />
          )}

          {!loading && !loadError && !searchError && searchResults && (
            <div className="space-y-4">
              <div className="text-xs font-medium text-frost-muted">
                Kết quả tìm kiếm giáo trình ({searchResults.length} mục khớp)
              </div>
              {searchResults.length === 0 ? (
                <StatePanel
                  variant="empty"
                  title="Không tìm thấy chuyên đề phù hợp"
                  description={`Không tìm thấy chuyên đề giáo trình khớp với từ khóa "${searchQuery}".`}
                  actionLabel="Quay lại danh sách chương"
                  onAction={() => {
                    setSearchResults(null);
                    setSearchError(null);
                    setSearchQuery("");
                  }}
                />
              ) : (
                searchResults.map((m: any, idx: number) => {
                  const docId = m.chunk_id || (m.id != null ? `CHUNK_${m.id}` : "");
                  const scoreVal = m.score ?? m.fts_score ?? 0;
                  const bodyText = m.barem_content || m.content || "";
                  return (
                    <div key={docId || idx} className="frost-card fm-glow-card fm-card-lift p-5 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-frost-border pb-3">
                        <div className="flex flex-wrap items-center gap-2 min-w-0">
                          <Badge variant="accent">
                            Chương {m.chapter_number}
                            {m.page_range ? ` • ${m.page_range}` : ""}
                          </Badge>
                          <span className="font-semibold text-sm text-frost-primary break-words">
                            {m.section_title}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs text-frost-accent tabular-nums">
                            BM25: {scoreVal}
                          </span>
                          {onOpenStatute && m.id != null && (
                            <Button
                              size="sm"
                              onClick={() =>
                                onOpenStatute({
                                  articleId: `CHUNK_${m.id}`,
                                  label: m.section_title,
                                })
                              }
                            >
                              Nguyên văn
                            </Button>
                          )}
                        </div>
                      </div>
                      {m.summary && (
                        <p className="text-xs text-frost-secondary break-words">{m.summary}</p>
                      )}
                      <LegalMarkdownRenderer
                        content={bodyText}
                        onOpenStatute={onOpenStatute}
                      />
                    </div>
                  );
                })
              )}
            </div>
          )}

          {!loading && !loadError && !searchError && !searchResults && activeChapter && (
            <>
              <div className="lg:hidden">
                <select
                  aria-label="Chọn chương giáo trình"
                  value={selectedChapter}
                  onChange={(e) => selectChapterAndClearSearch(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-xl bg-frost-surface border border-frost-border text-xs font-medium text-frost-primary"
                >
                  {chapters.map((ch: any) => (
                    <option key={ch.chapter_number} value={ch.chapter_number}>
                      Chương {ch.chapter_number}: {ch.chapter_title}
                    </option>
                  ))}
                </select>
              </div>

              <section
                id="section-overview"
                className="frost-card fm-glow-card fm-card-lift p-6 space-y-3 scroll-mt-6"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge variant="accent">Chương {activeChapter.chapter_number}</Badge>
                    <span className="font-mono text-[11px] text-frost-muted tabular-nums">
                      {activeChapter.barem_sections?.length || 0} Barem •{" "}
                      {activeChapter.theory_units?.length || 0} lý luận
                    </span>
                  </div>
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() =>
                      onSendToWorkspace(
                        `Tóm tắt trọng tâm lý luận, các bẫy nhận định Đúng/Sai thường gặp và cho câu hỏi ôn tập thuộc ${activeChapter.chapter_title}.`
                      )
                    }
                  >
                    <Sparkles className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                    <span>Luyện đề chương này</span>
                  </Button>
                </div>
                <h2 className="text-xl font-semibold text-frost-primary break-words">
                  {activeChapter.chapter_title}
                </h2>
                {activeChapter.framework_title && (
                  <div className="text-xs font-medium text-frost-accent">
                    Khung trọng tâm: {activeChapter.framework_title}
                  </div>
                )}
                {activeChapter.overview_theory && (
                  <p className="font-serif text-[15px] text-frost-secondary leading-7 whitespace-pre-line break-words">
                    {activeChapter.overview_theory}
                  </p>
                )}
              </section>

              {(activeChapter.barem_sections?.length || 0) > 0 && (
                <section id="section-barem" className="space-y-4 scroll-mt-6">
                  <h3 className="text-sm font-semibold text-frost-primary">
                    Chuyên đề chuẩn Barem 10 điểm ({activeChapter.barem_sections.length})
                  </h3>
                  {activeChapter.barem_sections.map((sec: any, secIdx: number) => {
                    const secId = sec.id ?? sec.chunk_id ?? secIdx;
                    const secCode = sec.section_code || sec.chunk_id || `SEC_${secIdx + 1}`;
                    const secBody = sec.barem_content || sec.content || "";
                    const legalBasis: string[] = Array.isArray(sec.legal_basis)
                      ? sec.legal_basis
                      : [];
                    return (
                      <div
                        key={secId}
                        id={`barem-${secId}`}
                        className="frost-panel fm-glow-card fm-card-lift p-5 space-y-3.5 scroll-mt-6"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-frost-border pb-2.5">
                          <div className="min-w-0">
                            <span className="font-mono text-xs text-frost-accent mr-2">
                              {secCode}
                            </span>
                            <span className="text-sm font-semibold text-frost-primary break-words">
                              {sec.section_title}
                            </span>
                          </div>
                          {sec.page_range && <Badge>{sec.page_range}</Badge>}
                        </div>

                        {sec.summary && (
                          <p className="text-xs text-frost-muted leading-relaxed break-words">
                            {sec.summary}
                          </p>
                        )}

                        <LegalMarkdownRenderer
                          content={secBody}
                          onOpenStatute={onOpenStatute}
                        />

                        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-frost-border/60">
                          <div className="flex flex-wrap gap-1.5">
                            {legalBasis.map((b: string, bi: number) => (
                              <Badge key={bi} variant="muted">
                                {b}
                              </Badge>
                            ))}
                            {legalBasis.length === 0 && sec.keywords && (
                              <Badge variant="muted">{sec.keywords}</Badge>
                            )}
                          </div>
                          <div className="flex items-center gap-2">
                            {onOpenStatute && sec.id != null && (
                              <Button
                                size="sm"
                                onClick={() =>
                                  onOpenStatute({
                                    articleId: `CHUNK_${sec.id}`,
                                    label: sec.section_title,
                                  })
                                }
                              >
                                <BookOpen className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                                <span>Nguyên văn</span>
                              </Button>
                            )}
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={() =>
                                onSendToWorkspace(
                                  `Hãy giải thích chi tiết chuyên đề "${sec.section_title}" và đưa ra 1 câu hỏi nhận định Đúng/Sai kèm phản ví dụ minh họa.`
                                )
                              }
                            >
                              Tạo bài tập
                            </Button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </section>
              )}

              {(activeChapter.theory_units?.length || 0) > 0 && (
                <section id="section-theory" className="space-y-4 scroll-mt-6">
                  <h3 className="text-sm font-semibold text-frost-primary">
                    Lý luận nền tảng &amp; Bẫy nhận định đề thi ({activeChapter.theory_units.length})
                  </h3>
                  <div className="space-y-3.5">
                    {activeChapter.theory_units.map((u: any, uIdx: number) => {
                      const unitId = u.id ?? u.chunk_id ?? uIdx;
                      return (
                        <div
                          key={unitId}
                          id={`theory-${unitId}`}
                          className="frost-panel fm-glow-card fm-card-lift p-5 space-y-3 min-w-0 scroll-mt-6"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <Badge variant="accent">{u.topic_code || u.chunk_id || u.id}</Badge>
                            <div className="flex items-center gap-2">
                              {onOpenStatute && u.id && (
                                <Button
                                  size="sm"
                                  onClick={() =>
                                    onOpenStatute({
                                      articleId: String(u.id),
                                      label: u.section_title,
                                    })
                                  }
                                >
                                  Nguyên văn
                                </Button>
                              )}
                              <Button
                                size="sm"
                                onClick={() =>
                                  onSendToWorkspace(
                                    `Hãy phân tích chuyên đề "${u.section_title}" thuộc ${activeChapter.chapter_title} và cho ví dụ minh họa.`
                                  )
                                }
                              >
                                Hỏi AI
                              </Button>
                            </div>
                          </div>
                          <h4 className="text-sm font-semibold text-frost-primary break-words">
                            {u.section_title}
                          </h4>
                          <p className="font-serif text-[15px] text-frost-secondary leading-7 whitespace-pre-line break-words">
                            {u.content}
                          </p>
                          {u.key_takeaways && (
                            <div className="p-3.5 rounded-xl bg-frost-accent/5 border border-frost-accent/25 space-y-1">
                              <div className="flex items-center gap-1.5 text-xs font-semibold text-frost-accent">
                                <Lightbulb className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                                <span>Trọng tâm cần nhớ</span>
                              </div>
                              <div className="text-xs text-frost-primary leading-relaxed break-words">
                                {u.key_takeaways}
                              </div>
                            </div>
                          )}
                          {u.common_misconceptions && (
                            <div className="p-3.5 rounded-xl bg-frost-warning/10 border border-frost-warning/30 space-y-1">
                              <div className="flex items-center gap-1.5 text-xs font-semibold text-frost-warning">
                                <AlertTriangle
                                  className="h-3.5 w-3.5 stroke-[1.5]"
                                  aria-hidden="true"
                                />
                                <span>Bẫy nhận định thường gặp</span>
                              </div>
                              <div className="text-xs text-frost-primary leading-relaxed break-words">
                                {u.common_misconceptions}
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}

              {/* Previous / Next Chapter Navigation Footer */}
              <nav
                aria-label="Điều hướng chương trước và sau"
                className="pt-5 mt-4 border-t border-frost-border grid grid-cols-1 sm:grid-cols-2 gap-3"
              >
                {prevChapter ? (
                  <button
                    type="button"
                    onClick={() => selectChapterAndClearSearch(prevChapter.chapter_number)}
                    className="frost-panel fm-glow-card fm-card-lift p-3.5 text-left hover:border-frost-accent/60 transition-colors cursor-pointer flex items-center gap-3 min-w-0"
                  >
                    <ArrowLeft className="h-4 w-4 stroke-[1.5] text-frost-muted shrink-0 fm-arrow-nudge" aria-hidden="true" />
                    <div className="min-w-0">
                      <div className="text-[10.5px] font-mono uppercase tracking-wider text-frost-muted">
                        Chương trước
                      </div>
                      <div className="text-xs font-semibold text-frost-primary truncate">
                        Chương {prevChapter.chapter_number}: {prevChapter.chapter_title}
                      </div>
                    </div>
                  </button>
                ) : (
                  <div className="hidden sm:block" />
                )}

                {nextChapter ? (
                  <button
                    type="button"
                    onClick={() => selectChapterAndClearSearch(nextChapter.chapter_number)}
                    className="frost-panel fm-glow-card fm-card-lift p-3.5 text-right hover:border-frost-accent/60 transition-colors cursor-pointer flex items-center justify-end gap-3 min-w-0"
                  >
                    <div className="min-w-0">
                      <div className="text-[10.5px] font-mono uppercase tracking-wider text-frost-muted">
                        Chương tiếp theo
                      </div>
                      <div className="text-xs font-semibold text-frost-primary truncate">
                        Chương {nextChapter.chapter_number}: {nextChapter.chapter_title}
                      </div>
                    </div>
                    <ArrowRight className="h-4 w-4 stroke-[1.5] text-frost-muted shrink-0 fm-arrow-nudge" aria-hidden="true" />
                  </button>
                ) : (
                  <div className="hidden sm:block" />
                )}
              </nav>
            </>
          )}
        </div>
      </main>

      {/* Column 3: Sticky Right "Mục lục trang này" TOC (freemodel.in/docs 3-column layout) */}
      {showToc && activeChapter && (
        <aside
          aria-label="Mục lục trang này"
          className="hidden xl:flex flex-col w-56 shrink-0 border-l border-frost-border frost-rail p-4 overflow-y-auto"
        >
          <div className="sticky top-0 space-y-4">
            <div>
              <div className="fm-eyebrow text-[10.5px] font-mono uppercase tracking-wider text-frost-muted mb-1">
                ĐIỀU HƯỚNG NHANH
              </div>
              <div className="text-xs font-semibold text-frost-primary">Mục lục trang này</div>
            </div>

            <nav aria-label="Liên kết mục lục trong chương" className="space-y-1 text-xs">
              <a
                href="#section-overview"
                onClick={(e) => {
                  e.preventDefault();
                  scrollToSection("section-overview");
                }}
                className={`block rounded-lg px-2.5 py-1.5 transition-colors ${
                  activeTocId === "section-overview"
                    ? "bg-frost-surface shadow-frost-sm text-frost-accent font-medium"
                    : "text-frost-secondary hover:text-frost-primary hover:bg-frost-surface/60"
                }`}
              >
                Tổng quan chương
              </a>

              {(activeChapter.barem_sections?.length || 0) > 0 && (
                <div className="space-y-0.5 pt-1">
                  <a
                    href="#section-barem"
                    onClick={(e) => {
                      e.preventDefault();
                      scrollToSection("section-barem");
                    }}
                    className={`block rounded-lg px-2.5 py-1.5 font-medium transition-colors ${
                      activeTocId === "section-barem" || activeTocId.startsWith("barem-")
                        ? "text-frost-accent"
                        : "text-frost-secondary hover:text-frost-primary hover:bg-frost-surface/60"
                    }`}
                  >
                    Chuyên đề Barem
                  </a>
                  <div className="pl-3 border-l border-frost-border ml-2.5 space-y-0.5">
                    {activeChapter.barem_sections.map((sec: any, secIdx: number) => {
                      const secRawId = sec.id ?? sec.chunk_id ?? secIdx;
                      const secDomId = `barem-${secRawId}`;
                      const isActive = activeTocId === secDomId;
                      return (
                        <a
                          key={secRawId}
                          href={`#${secDomId}`}
                          onClick={(e) => {
                            e.preventDefault();
                            scrollToSection(secDomId);
                          }}
                          className={`block rounded px-2 py-1 text-[11px] truncate transition-colors ${
                            isActive
                              ? "bg-frost-surface shadow-frost-sm text-frost-accent font-medium"
                              : "text-frost-muted hover:text-frost-accent"
                          }`}
                          title={sec.section_title}
                        >
                          {sec.section_code ? `${sec.section_code} ` : ""}
                          {sec.section_title}
                        </a>
                      );
                    })}
                  </div>
                </div>
              )}

              {(activeChapter.theory_units?.length || 0) > 0 && (
                <div className="space-y-0.5 pt-1">
                  <a
                    href="#section-theory"
                    onClick={(e) => {
                      e.preventDefault();
                      scrollToSection("section-theory");
                    }}
                    className={`block rounded-lg px-2.5 py-1.5 font-medium transition-colors ${
                      activeTocId === "section-theory" || activeTocId.startsWith("theory-")
                        ? "text-frost-accent"
                        : "text-frost-secondary hover:text-frost-primary hover:bg-frost-surface/60"
                    }`}
                  >
                    Lý luận &amp; Bẫy nhận định
                  </a>
                  <div className="pl-3 border-l border-frost-border ml-2.5 space-y-0.5">
                    {activeChapter.theory_units.map((u: any, uIdx: number) => {
                      const unitRawId = u.id ?? u.chunk_id ?? uIdx;
                      const unitDomId = `theory-${unitRawId}`;
                      const isActive = activeTocId === unitDomId;
                      return (
                        <a
                          key={unitRawId}
                          href={`#${unitDomId}`}
                          onClick={(e) => {
                            e.preventDefault();
                            scrollToSection(unitDomId);
                          }}
                          className={`block rounded px-2 py-1 text-[11px] truncate transition-colors ${
                            isActive
                              ? "bg-frost-surface shadow-frost-sm text-frost-accent font-medium"
                              : "text-frost-muted hover:text-frost-accent"
                          }`}
                          title={u.section_title}
                        >
                          {u.section_title}
                        </a>
                      );
                    })}
                  </div>
                </div>
              )}
            </nav>
          </div>
        </aside>
      )}
    </div>
  );
}
