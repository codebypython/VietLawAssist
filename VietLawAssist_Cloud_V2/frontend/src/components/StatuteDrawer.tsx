import React, { useCallback, useEffect, useMemo, useState } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ArrowRight, BookOpenCheck, Check, Copy, Search, X } from "lucide-react";
import { apiClient } from "@/api/client";
import type { StatuteArticle, StatuteRequest } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardSkeleton } from "@/components/ui/skeleton";
import { StatePanel } from "@/components/ui/state-panel";

export interface StatuteDrawerProps {
  request: StatuteRequest | null;
  onClose: () => void;
  onAskAboutStatute?: (prompt: string) => void;
}

interface ParsedClause {
  kind: "clause" | "point" | "paragraph";
  marker?: string;
  text: string;
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function countKeywordMatches(text: string, keyword: string): number {
  const q = keyword.trim();
  if (!q || !text) return 0;
  const rx = new RegExp(escapeRegExp(q), "gi");
  return (text.match(rx) || []).length;
}

function highlightMatches(text: string, keyword: string, keyPrefix: string): React.ReactNode {
  const q = keyword.trim();
  if (!q || !text) return text;
  const rx = new RegExp(`(${escapeRegExp(q)})`, "gi");
  const parts = text.split(rx);
  if (parts.length <= 1) return text;
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <mark
        key={`${keyPrefix}-m-${idx}`}
        className="bg-frost-accent/20 text-frost-primary rounded px-0.5 font-medium"
      >
        {part}
      </mark>
    ) : (
      <React.Fragment key={`${keyPrefix}-t-${idx}`}>{part}</React.Fragment>
    )
  );
}

function parseStatuteClauses(rawText: string): ParsedClause[] {
  const lines = (rawText || "")
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

  return lines.map((line) => {
    const clauseMatch = line.match(/^((?:Khoản\s+\d+\s*[.:]?|\d+\.))\s+(.+)$/i);
    if (clauseMatch) {
      return {
        kind: "clause",
        marker: clauseMatch[1].replace(/[.:]+$/, ""),
        text: clauseMatch[2],
      };
    }
    const pointMatch = line.match(/^((?:Điểm\s+[a-zđ]\)|[a-zđ]\)))\s+(.+)$/i);
    if (pointMatch) {
      return {
        kind: "point",
        marker: pointMatch[1],
        text: pointMatch[2],
      };
    }
    return {
      kind: "paragraph",
      text: line,
    };
  });
}

export default function StatuteDrawer({
  request,
  onClose,
  onAskAboutStatute,
}: StatuteDrawerProps) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [article, setArticle] = useState<StatuteArticle | null>(null);
  const [allMatches, setAllMatches] = useState<StatuteArticle[]>([]);
  const [copied, setCopied] = useState(false);
  const [copiedId, setCopiedId] = useState(false);
  const [inDrawerQuery, setInDrawerQuery] = useState("");

  const loadStatute = useCallback(async () => {
    if (!request) return;
    setLoading(true);
    setError(null);
    setAllMatches([]);
    try {
      if (request.articleId) {
        const data = await apiClient.getArticleById(request.articleId);
        setArticle(data);
        setAllMatches([data]);
      } else if (request.articleNumber) {
        const res = await apiClient.lookupStatute({
          articleNumber: request.articleNumber,
          lawCode: request.lawCode || "",
          context: request.context || "",
        });
        const primary = (res.article || (res.article_id ? res : null)) as StatuteArticle | null;
        const alts = (res.alternatives || []) as StatuteArticle[];
        setArticle(primary);
        setAllMatches(primary ? [primary, ...alts] : alts);
      }
    } catch (err: any) {
      setError(err?.message || "Không tìm thấy điều luật trong CSDL SQLite.");
      setArticle(null);
    } finally {
      setLoading(false);
    }
  }, [request]);

  useEffect(() => {
    setCopied(false);
    setCopiedId(false);
    setInDrawerQuery("");
    if (!request) {
      setArticle(null);
      setAllMatches([]);
      setError(null);
      return;
    }
    loadStatute();
  }, [request, loadStatute]);

  const isTextbook =
    Boolean(article?.is_textbook_corpus) ||
    article?.doc_type === "textbook" ||
    Number(article?.article_number || 0) <= 0;
  const alternatives = allMatches.filter(
    (m) => m && article && m.article_id !== article.article_id
  );
  const rawBody = article?.content || article?.full_text || "";

  const parsedClauses = useMemo(() => {
    if (!rawBody || isTextbook) return [];
    return parseStatuteClauses(rawBody);
  }, [rawBody, isTextbook]);

  const matchCount = useMemo(
    () => countKeywordMatches(rawBody, inDrawerQuery),
    [rawBody, inDrawerQuery]
  );

  const handleSelectAlternative = async (altId: string) => {
    setLoading(true);
    setError(null);
    try {
      const fullArt = (await apiClient.getArticleById(altId)) as StatuteArticle;
      setArticle(fullArt);
      setAllMatches((prev) =>
        prev.map((item) => (item.article_id === altId ? fullArt : item))
      );
    } catch (err: any) {
      setError(err?.message || "Không thể nạp điều luật thay thế.");
    } finally {
      setLoading(false);
    }
  };

  const handleCopyFullText = async () => {
    if (!rawBody) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(rawBody);
      }
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (_e) {
      // ignore
    }
  };

  const handleCopyCitationId = async () => {
    if (!article?.article_id) return;
    const label =
      !isTextbook && Number(article.article_number || 0) > 0
        ? `${article.law_code} · Điều ${article.article_number} (${article.article_id})`
        : `${article.law_code || "TEXTBOOK"} · ${article.article_id}`;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(label);
      }
      setCopiedId(true);
      setTimeout(() => setCopiedId(false), 2000);
    } catch (_e) {
      // ignore
    }
  };

  return (
    <DialogPrimitive.Root open={Boolean(request)} onOpenChange={(open) => !open && onClose()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-frost-canvas/80 backdrop-blur-[1px]" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="fm-drawer-right fixed right-0 top-0 z-50 w-full max-w-2xl h-full bg-frost-surface border-l border-frost-border rounded-l-2xl shadow-frost-md flex flex-col focus:outline-none overflow-hidden"
        >
          <div className="px-6 py-4 border-b border-frost-border flex items-center justify-between gap-3 bg-frost-rail">
            <div className="min-w-0">
              <div className="inline-flex items-center gap-2 text-[11px] font-medium text-frost-muted">
                <span className="fm-eyebrow-rule" aria-hidden="true" />
                <span>
                  {isTextbook
                    ? "Đối chiếu học liệu giáo trình"
                    : article?.verification_status === "verified_official"
                    ? "Đối chiếu nguyên văn đã xác minh nguồn ký"
                    : "Đối chiếu văn bản lưu trong kho dữ liệu"}
                </span>
              </div>
              <DialogPrimitive.Title className="text-base font-semibold text-frost-primary mt-1 break-words">
                {article
                  ? `${article.title} — ${article.law_name || article.law_code}`
                  : request?.label ||
                    `Tra cứu ${
                      request?.articleNumber && Number(request.articleNumber) > 0
                        ? `Điều ${request.articleNumber}`
                        : request?.articleId || ""
                    }`}
              </DialogPrimitive.Title>
            </div>
            <DialogPrimitive.Close asChild>
              <Button size="icon" variant="ghost" aria-label="Đóng ngăn đối chiếu điều luật">
                <X className="h-4 w-4 stroke-[1.5]" aria-hidden="true" />
              </Button>
            </DialogPrimitive.Close>
          </div>

          <div className="flex-1 overflow-y-auto p-6 space-y-5">
            {loading && <CardSkeleton lines={5} />}

            {!loading && error && (
              <StatePanel
                variant="error"
                title="Không tìm thấy trong kho pháp điển cục bộ"
                description={`${error} — Bộ kiểm toán Citation Guardrail sẽ gắn cờ để người dùng kiểm chứng độc lập.`}
                actionLabel="Thử tra cứu lại"
                onAction={loadStatute}
              />
            )}

            {!loading && !error && !article && allMatches.length > 1 && (
              <section className="space-y-2" aria-label="Chọn văn bản">
                <p className="text-sm text-frost-secondary">Số điều này có ở nhiều văn bản. Chọn văn bản cần đối chiếu.</p>
                {allMatches.map((match) => (
                  <Button key={match.article_id} variant="subtle" onClick={() => handleSelectAlternative(match.article_id)}>
                    {match.law_name || match.law_code} · {match.title}
                  </Button>
                ))}
              </section>
            )}

            {!loading && article && (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="accent">{article.law_code || "PLDC"}</Badge>
                  {(isTextbook || Number(article.article_number || 0) > 0) && (
                    <Badge>
                      {isTextbook
                        ? article.section || article.section_code || "Giáo trình PLĐC"
                        : `Điều ${article.article_number}`}
                    </Badge>
                  )}
                  {article.article_id && (
                    <button
                      type="button"
                      onClick={handleCopyCitationId}
                      aria-label={`Sao chép mã ${article.article_id}`}
                      title="Bấm để sao chép định danh trích dẫn"
                      className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-mono border border-frost-border bg-frost-elevated text-frost-secondary hover:border-frost-accent/50 hover:text-frost-primary transition-colors cursor-pointer"
                    >
                      {copiedId ? (
                        <Check className="h-3 w-3 stroke-[1.75] text-frost-success" aria-hidden="true" />
                      ) : (
                        <Copy className="h-3 w-3 stroke-[1.5] text-frost-muted" aria-hidden="true" />
                      )}
                      <span>
                        {copiedId
                          ? `Đã chép ${article.article_id}`
                          : `${article.law_code} · ${article.article_id}`}
                      </span>
                    </button>
                  )}
                  <Badge variant="muted">
                    {article.word_count || rawBody.split(/\s+/).filter(Boolean).length} từ
                  </Badge>
                </div>

                {/* In-drawer keyword filter & highlight */}
                <div className="flex items-center gap-2">
                  <div className="relative flex-1">
                    <Search
                      className="h-3.5 w-3.5 stroke-[1.5] text-frost-muted absolute left-3 top-1/2 -translate-y-1/2"
                      aria-hidden="true"
                    />
                    <input
                      type="text"
                      value={inDrawerQuery}
                      onChange={(e) => setInDrawerQuery(e.target.value)}
                      aria-label="Tìm từ khóa trong điều luật"
                      placeholder="Tìm và tô sáng từ khóa trong văn bản này..."
                      className="w-full pl-8 pr-8 py-1.5 rounded-lg bg-frost-canvas border border-frost-border focus:border-frost-accent focus:outline-none text-xs text-frost-primary placeholder:text-frost-muted"
                    />
                    {inDrawerQuery && (
                      <button
                        type="button"
                        onClick={() => setInDrawerQuery("")}
                        aria-label="Xóa từ khóa tìm trong điều luật"
                        className="absolute right-2 top-1/2 -translate-y-1/2 p-0.5 text-frost-muted hover:text-frost-primary cursor-pointer"
                      >
                        <X className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                      </button>
                    )}
                  </div>
                  {inDrawerQuery.trim() && (
                    <Badge variant={matchCount > 0 ? "accent" : "muted"}>
                      {matchCount} kết quả
                    </Badge>
                  )}
                </div>

                <div className="frost-card p-5 space-y-3">
                  <div className="flex items-center justify-between border-b border-frost-border pb-2.5 gap-2">
                    <Badge
                      variant={
                        isTextbook || article.verification_status === "verified_official"
                          ? "success"
                          : "muted"
                      }
                      title={article.verification_source || undefined}
                    >
                      <BookOpenCheck className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                      <span>
                        {isTextbook
                          ? "Học liệu giáo trình PLĐC"
                          : article.verification_status === "verified_official"
                          ? "Nguyên văn (đã đối chiếu nguồn ký)"
                          : "Bản biên tập nội bộ (chưa đối chiếu PDF ký)"}
                      </span>
                    </Badge>
                    <Button size="sm" variant="ghost" onClick={handleCopyFullText}>
                      {copied ? (
                        <Check className="h-3.5 w-3.5 stroke-[1.5] text-frost-success" aria-hidden="true" />
                      ) : (
                        <Copy className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                      )}
                      <span>{copied ? "Đã sao chép" : "Sao chép"}</span>
                    </Button>
                  </div>

                  {!isTextbook && parsedClauses.length > 1 ? (
                    <div className="space-y-2.5 font-serif text-[15px] leading-7 text-frost-primary">
                      {parsedClauses.map((item, idx) => {
                        if (item.kind === "clause") {
                          return (
                            <div
                              key={idx}
                              className="fm-glow-card rounded-lg border border-frost-border/60 bg-frost-rail/50 px-3.5 py-2.5 flex items-start gap-2.5"
                            >
                              <span className="font-mono text-[11px] font-semibold text-frost-accent bg-frost-surface border border-frost-border rounded px-1.5 py-0.5 shrink-0 mt-0.5 tabular-nums">
                                {item.marker}
                              </span>
                              <div className="flex-1 min-w-0 break-words">
                                {highlightMatches(item.text, inDrawerQuery, `cl-${idx}`)}
                              </div>
                            </div>
                          );
                        }
                        if (item.kind === "point") {
                          return (
                            <div
                              key={idx}
                              className="pl-5 flex items-start gap-2 text-frost-primary"
                            >
                              <span className="font-mono text-xs font-medium text-frost-muted shrink-0 mt-0.5">
                                {item.marker}
                              </span>
                              <div className="flex-1 min-w-0 break-words">
                                {highlightMatches(item.text, inDrawerQuery, `pt-${idx}`)}
                              </div>
                            </div>
                          );
                        }
                        return (
                          <p key={idx} className="break-words">
                            {highlightMatches(item.text, inDrawerQuery, `p-${idx}`)}
                          </p>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="font-serif text-[15px] leading-7 text-frost-primary whitespace-pre-wrap break-words">
                      {highlightMatches(rawBody, inDrawerQuery, "raw")}
                    </div>
                  )}
                </div>

                {alternatives.length > 0 && (
                  <div className="frost-panel p-4 space-y-2">
                    <div className="text-xs font-medium text-frost-muted">
                      {Number(article.article_number || 0) > 0
                        ? `Các văn bản khác cũng có Điều ${article.article_number}`
                        : "Các học liệu liên quan khác"}
                    </div>
                    <div className="flex flex-wrap gap-2 pt-1">
                      {alternatives.map((alt) => (
                        <Button
                          key={alt.article_id}
                          size="sm"
                          onClick={() => handleSelectAlternative(alt.article_id)}
                          className="text-left"
                        >
                          [{alt.law_code}] {alt.title}
                        </Button>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="px-6 py-3.5 border-t border-frost-border bg-frost-rail flex flex-wrap items-center justify-between gap-3">
            <span className="font-mono text-[11px] text-frost-muted">vietlaw_v2.db (SQLite RO)</span>
            {article && onAskAboutStatute && (
              <Button
                variant="primary"
                onClick={() => {
                  onAskAboutStatute(
                    isTextbook
                      ? `Phân tích chuyên đề lý luận "${article.title}" (${article.chapter || article.law_name || "Giáo trình PLĐC"}) và cho ví dụ tình huống thực tiễn theo chuẩn Barem ĐHBK Đà Nẵng.`
                      : `Phân tích nội dung pháp lý, cơ cấu quy phạm và cho ví dụ thực tiễn áp dụng ${article.title} (${article.law_name || article.law_code}).`
                  );
                  onClose();
                }}
              >
                <span>{isTextbook ? "Phân tích chuyên đề này" : "Phân tích điều luật này"}</span>
                <ArrowRight className="h-3.5 w-3.5 stroke-[1.5] fm-arrow-nudge" aria-hidden="true" />
              </Button>
            )}
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
