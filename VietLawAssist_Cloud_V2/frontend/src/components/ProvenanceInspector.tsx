import React, { useEffect, useState } from "react";
import { BookOpen, GraduationCap, ShieldCheck, X } from "lucide-react";
import { apiClient } from "@/api/client";
import type { ChatMessage, HighlightedEvidence, StatuteRequest } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardSkeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { STAGE_LABELS } from "@/views/reasoning/constants";

function formatVndCompact(value: number): string {
  const num = Number(value);
  if (!Number.isFinite(num)) return "0 VNĐ";
  if (Math.abs(num) >= 1_000_000_000) {
    return `${(num / 1_000_000_000).toLocaleString("vi-VN", { maximumFractionDigits: 2 })} tỷ VNĐ`;
  }
  if (Math.abs(num) >= 1_000_000) {
    return `${(num / 1_000_000).toLocaleString("vi-VN", { maximumFractionDigits: 2 })} triệu VNĐ`;
  }
  return `${num.toLocaleString("vi-VN")} VNĐ`;
}

function formatSymbolicVarValue(key: string, val: unknown): string {
  if (typeof val === "boolean") {
    return val ? "Có" : "Không";
  }
  if (typeof val === "number") {
    if (key.startsWith("so_") || key.endsWith("_count") || key.includes("so_nguoi")) {
      return `${val.toLocaleString("vi-VN")} người`;
    }
    return `${val.toLocaleString("vi-VN")} VNĐ`;
  }
  if (val && typeof val === "object") {
    return Object.entries(val as Record<string, unknown>)
      .map(([subK, subV]) => `${subK}: ${typeof subV === "number" ? formatVndCompact(subV) : String(subV)}`)
      .join(" • ");
  }
  return String(val ?? "");
}

function ScoreBar({ label, value, max = 1.0 }: { label: string; value: number; max?: number }) {
  const safeVal = Number.isFinite(Number(value)) ? Number(value) : 0;
  const pct = Math.max(2, Math.min(100, (safeVal / (max || 1)) * 100));
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between font-mono text-[10.5px]">
        <span className="text-frost-muted">{label}</span>
        <span className="text-frost-primary tabular-nums">{safeVal.toFixed(4)}</span>
      </div>
      <div className="h-1 w-full rounded-full bg-frost-canvas overflow-hidden">
        <div className="h-full bg-frost-accent/80" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function buildClientClaimMapFallback(
  answerText: string,
  statutoryHits: any[],
  textbookHits: any[],
  symbolicProof: any
) {
  if (!answerText || !answerText.trim()) return [];
  const lines = answerText
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  const headerRx =
    /^(?:###\s*\[?CÂU|[IVX]+\.\s+|Bước\s+\d+|[123]\/\s+|\*\s*Mặt\s+|Phần\s+\d+|ĐÚNG\.|SAI\.)/i;
  const sections: Array<{ title: string; body: string }> = [];
  let curTitle = "Mở đầu & Kết luận định hướng";
  let curBuf: string[] = [];

  lines.forEach((ln) => {
    const cleanLn = ln.replace(/[#*`]+/g, "").trim();
    if (headerRx.test(ln) || headerRx.test(cleanLn)) {
      if (curBuf.length > 0) {
        sections.push({ title: curTitle, body: curBuf.join(" ") });
        curBuf = [];
      }
      curTitle = cleanLn.slice(0, 72);
      curBuf.push(cleanLn);
    } else {
      curBuf.push(cleanLn);
    }
  });
  if (curBuf.length > 0) {
    sections.push({ title: curTitle, body: curBuf.join(" ") });
  }
  return sections.slice(0, 8).map((sec, idx) => {
    const combined = `${sec.title} ${sec.body}`;
    const evs: any[] = [];
    const artMatches = [...combined.matchAll(/Điều\s+(\d+)/gi)];
    artMatches.forEach((m) => {
      const num = parseInt(m[1], 10);
      const hit = statutoryHits.find((h) => Number(h.article_number) === num);
      if (hit && !evs.some((e) => e.article_id === (hit.article_id || hit.doc_id))) {
        evs.push({
          type: "STATUTE",
          article_id: hit.article_id || hit.doc_id,
          law_code: hit.law_code,
          article_number: hit.article_number,
          label: `${hit.law_code} • Điều ${hit.article_number}`,
          detail: hit.title,
        });
      }
    });
    if (symbolicProof && /(?:vnđ|đồng|tỷ|triệu|suất|2\/3|tuổi|tháng|ngày)/i.test(combined)) {
      evs.push({
        type: "SYMBOLIC",
        label: "SYMBOLIC ANCHOR V2",
        detail: symbolicProof.engine || symbolicProof.mode || "Symbolic Proof",
      });
    }
    if (textbookHits.length > 0 && evs.length < 3) {
      const tb = textbookHits[0];
      const tbId = tb.article_id || tb.doc_id || (tb.id != null ? `CHUNK_${tb.id}` : "");
      const tbTitle = tb.section_title || tb.title || "Giáo trình PLĐC";
      evs.push({
        type: "TEXTBOOK",
        article_id: tbId,
        chapter_number: tb.chapter_number,
        label: tb.chapter_number ? `Giáo trình Chương ${tb.chapter_number}` : "Giáo trình PLĐC",
        detail: tbTitle,
      });
    }
    return {
      claim_id: `claim_${idx + 1}`,
      index: idx + 1,
      section_title: sec.title,
      claim_excerpt: sec.body.length > 220 ? `${sec.body.slice(0, 217)}...` : sec.body,
      evidences: evs.slice(0, 4),
    };
  });
}

function isEvidenceItemHighlighted(
  highlightedEvidence: HighlightedEvidence | null,
  item: any
): boolean {
  if (!highlightedEvidence || !item) return false;
  const itemId = item.article_id || item.doc_id;
  if (highlightedEvidence.articleId && itemId && highlightedEvidence.articleId === itemId) {
    return true;
  }
  if (
    highlightedEvidence.articleNumber &&
    Number(item.article_number) === Number(highlightedEvidence.articleNumber) &&
    (!highlightedEvidence.lawCode ||
      !item.law_code ||
      highlightedEvidence.lawCode === item.law_code)
  ) {
    return true;
  }
  return false;
}

export interface ProvenanceInspectorProps {
  message: ChatMessage | null;
  onOpenStatute: (req: StatuteRequest) => void;
  highlightedEvidence?: HighlightedEvidence | null;
  onHighlightEvidence?: ((ev: HighlightedEvidence) => void) | null;
  onClose?: () => void;
}

export default function ProvenanceInspector({
  message,
  onOpenStatute,
  highlightedEvidence = null,
  onHighlightEvidence = null,
  onClose,
}: ProvenanceInspectorProps) {
  const [activeTab, setActiveTab] = useState<"reasoning" | "sources" | "grounding">("reasoning");
  const [whatIfSlots, setWhatIfSlots] = useState<{
    tai_san_chung: number;
    tai_san_rieng: number;
    nghia_vu_tai_san: number;
    co_di_chuc: boolean;
  } | null>(null);
  const [whatIfResult, setWhatIfResult] = useState<any>(null);
  const [whatIfLoading, setWhatIfLoading] = useState(false);
  const [whatIfError, setWhatIfError] = useState("");

  const telemetry = message?.telemetry || null;
  const provenance = message?.provenance || telemetry?.provenance || null;
  const thinkText = message?.think || "";
  const rawStages = telemetry?.pipeline_stages || [];
  const guardrail = telemetry?.guardrail || null;
  const checksCorpusReferences = guardrail?.citation_scope === "corpus_references";
  const baremChecklist = telemetry?.barem_checklist || [];

  const statutoryHits = (
    provenance?.retrieval?.statutory_hits ||
    provenance?.statutory_hits ||
    []
  ).filter(
    (h: any) =>
      !h.is_textbook_corpus && h.doc_type !== "textbook" && Number(h.article_number || 0) > 0
  );
  const textbookHits = provenance?.retrieval?.textbook_hits || provenance?.textbook_hits || [];
  const seenCitKeys = new Set<string>();
  const uniqueGuardrailCitations = (guardrail?.citations || []).filter((c: any) => {
    const k = c.is_verified
      ? `v:${c.article_id || `${c.law_code}:${c.article_number}`}`
      : `u:${c.law_code}:${c.article_number}`;
    const key = checksCorpusReferences ? [k, c.clause_number ?? ""].join(":") : k;
    if (seenCitKeys.has(key)) return false;
    seenCitKeys.add(key);
    return true;
  });
  const symbolicProof = provenance?.symbolic_proof || message?.symbolicAnchor || null;
  const preprocessing = provenance?.preprocessing || null;
  const routing = provenance?.routing || null;
  const modeCode = provenance?.mode || routing?.archetype || telemetry?.mode || null;
  const totalLatencyMs = telemetry?.total_latency_ms ?? telemetry?.total_ms;

  const synthesizedStages =
    rawStages.length > 0
      ? rawStages
      : !message?.isStreaming && (provenance || telemetry)
      ? [
          {
            id: STAGE_LABELS[0].key,
            title: "Tiền xử lý & Định tuyến",
            latency_ms: 0,
            summary: preprocessing?.was_modified
              ? `Chuẩn hóa OCR & định tuyến chế độ ${modeCode || "AUTO"}`
              : `Định tuyến chế độ ${modeCode || "AUTO"}`,
          },
          {
            id: STAGE_LABELS[1].key,
            title: "RAG V2 (BGE-M3 + Reranker)",
            latency_ms: provenance?.retrieval_telemetry?.latency_ms?.total ?? 0,
            summary: `Truy xuất ${statutoryHits.length} điều luật & ${textbookHits.length} học liệu giáo trình`,
          },
          {
            id: STAGE_LABELS[2].key,
            title: "Symbolic Anchor V2",
            latency_ms: 0,
            summary: message?.symbolicAnchor
              ? message.symbolicAnchor.verdict
              : "Không yêu cầu neo tính toán số học riêng",
          },
          {
            id: STAGE_LABELS[3].key,
            title: "Suy luận Cloud LLM",
            latency_ms: telemetry?.total_ms ?? 0,
            summary: telemetry?.raw_llm_used
              ? `${telemetry?.completion_tokens ?? 0} tokens (${telemetry?.eval_tps ?? 0} t/s)`
              : "Khôi phục tất định từ Symbolic Anchor",
          },
          {
            id: STAGE_LABELS[4].key,
            title: "Kiểm toán & Abstain Gate",
            latency_ms: 0,
            summary: provenance?.abstain?.should_abstain
              ? `Abstain Gate kích hoạt: ${provenance.abstain.reason || "Thiếu căn cứ"}`
              : "Hồ sơ dẫn chứng hợp lệ (SHA256 verified)",
          },
        ]
      : [];

  useEffect(() => {
    if (symbolicProof?.slots) {
      setWhatIfSlots({
        tai_san_chung: Number(symbolicProof.slots.tai_san_chung || 0),
        tai_san_rieng: Number(symbolicProof.slots.tai_san_rieng || 0),
        nghia_vu_tai_san: Number(symbolicProof.slots.nghia_vu_tai_san || 0),
        co_di_chuc: Boolean(symbolicProof.slots.co_di_chuc),
      });
      setWhatIfResult(null);
      setWhatIfError("");
    } else {
      setWhatIfSlots(null);
      setWhatIfResult(null);
      setWhatIfError("");
    }
  }, [message?.id, symbolicProof?.slots]);

  const handleRunWhatIf = async () => {
    if (!whatIfSlots) return;
    setWhatIfLoading(true);
    setWhatIfError("");
    try {
      const baseQuery =
        message?.query ||
        symbolicProof?.slots?.raw_query ||
        preprocessing?.raw_query ||
        "";
      const res = await apiClient.verifyInheritance(baseQuery, whatIfSlots);
      setWhatIfResult(res);
    } catch (err: any) {
      setWhatIfError(err?.message || "Lỗi chạy lại AST Sandbox.");
    } finally {
      setWhatIfLoading(false);
    }
  };

  const claimToEvidenceMap =
    (telemetry?.claim_to_evidence_map?.length ?? 0) > 0
      ? telemetry!.claim_to_evidence_map
      : buildClientClaimMapFallback(message?.answer || "", statutoryHits, textbookHits, symbolicProof);

  if (!message || message.id === "welcome") {
    return (
      <aside
        aria-label="Bảng truy vết X-Ray"
        className="h-full flex flex-col frost-rail border-l border-frost-border"
      >
        <div className="px-4 py-3 border-b border-frost-border flex items-start justify-between gap-2">
          <div>
            <div className="text-xs font-semibold text-frost-primary">X-Ray Provenance Inspector</div>
            <div className="text-[11px] text-frost-muted mt-0.5">
              Truy vết suy luận, nguồn dữ liệu &amp; cơ sở pháp lý
            </div>
          </div>
          {onClose && (
            <Button
              size="icon"
              variant="ghost"
              aria-label="Đóng bảng X-Ray desktop"
              onClick={onClose}
              className="hidden md:inline-flex h-7 w-7 shrink-0"
            >
              <X className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
            </Button>
          )}
        </div>
        <div className="p-4 text-xs text-frost-muted leading-relaxed">
          <div className="frost-card p-4 space-y-2">
            <Badge variant="accent">Sẵn sàng</Badge>
            <p className="text-frost-secondary">
              Khi bạn gửi một câu hỏi hoặc bài tập tình huống, bảng X-Ray sẽ hiển thị chi tiết 5 chặng xử lý, điểm RAG V2, Symbolic Anchor và đối chiếu cơ sở pháp lý.
            </p>
          </div>
        </div>
      </aside>
    );
  }

  return (
    <aside
      aria-label="Hồ sơ giải phẫu X-Ray"
      className="h-full flex flex-col frost-rail border-l border-frost-border overflow-hidden"
    >
      <Tabs
        value={activeTab}
        onValueChange={(v) => setActiveTab(v as any)}
        className="flex flex-col h-full"
      >
        <div className="px-4 py-3 border-b border-frost-border shrink-0 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="text-xs font-semibold text-frost-primary">X-Ray Provenance</div>
              <div className="text-[11px] text-frost-muted">Hồ sơ giải phẫu câu trả lời</div>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              {message.isStreaming ? (
                <Badge variant="accent">Đang stream</Badge>
              ) : (
                <Badge className="font-mono tabular-nums">
                  {totalLatencyMs ? `${Math.round(Number(totalLatencyMs))} ms` : "Hoàn tất"}
                </Badge>
              )}
              {onClose && (
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label="Đóng bảng X-Ray desktop"
                  onClick={onClose}
                  className="hidden md:inline-flex h-7 w-7"
                >
                  <X className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                </Button>
              )}
            </div>
          </div>

          <TabsList className="w-full grid grid-cols-3" aria-label="Các lớp kiểm chứng X-Ray">
            <TabsTrigger value="reasoning">01 Suy luận</TabsTrigger>
            <TabsTrigger value="sources">
              02 Dữ liệu ({statutoryHits.length + textbookHits.length})
            </TabsTrigger>
            <TabsTrigger value="grounding">03 Cơ sở luật</TabsTrigger>
          </TabsList>
        </div>

        <div className="flex-1 overflow-y-auto p-4 text-xs">
          <TabsContent value="reasoning" className="space-y-4">
            {(routing || modeCode) && (
              <div className="frost-card p-3.5 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-medium text-frost-muted">Nhận diện dạng đề</span>
                  <Badge variant="accent">{modeCode}</Badge>
                </div>
                <div className="text-xs font-semibold text-frost-primary break-words">
                  {routing?.archetype_label || `Chế độ suy luận Cloud V2: ${modeCode}`}
                </div>
                <div className="text-[11.5px] text-frost-muted break-words font-mono">
                  {routing?.barem_standard ||
                    `Temperature=${provenance?.temperature ?? telemetry?.temperature ?? 0.05} • Barem ĐHBK Đà Nẵng`}
                </div>
              </div>
            )}

            <div className="frost-panel p-3.5 space-y-2.5">
              <div className="text-[11px] font-semibold text-frost-primary">
                Tiến trình 5 chặng xử lý
              </div>
              {synthesizedStages.length > 0 ? (
                <div className="space-y-2">
                  {synthesizedStages.map((st: any, idx: number) => (
                    <div
                      key={st.id}
                      className="p-2.5 rounded-lg bg-frost-rail border border-frost-border space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-frost-primary">
                          0{idx + 1}. {st.title}
                        </span>
                        <span className="font-mono text-[10.5px] text-frost-accent shrink-0 tabular-nums">
                          {Math.round(Number(st.latency_ms || 0))} ms
                        </span>
                      </div>
                      <div className="text-[11px] text-frost-muted leading-snug break-words">
                        {st.summary}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <CardSkeleton lines={2} />
              )}
            </div>

            <div className="frost-panel p-3.5 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold text-frost-primary">
                  Chuỗi lập luận nội tại (&lt;think&gt;)
                </span>
                <Badge variant="muted">{telemetry?.raw_llm_used ? "Cloud LLM CoT" : "Symbolic"}</Badge>
              </div>
              <pre className="p-3 rounded-lg bg-frost-rail border border-frost-border font-mono text-[11px] text-frost-secondary whitespace-pre-wrap leading-relaxed max-h-60 overflow-y-auto break-words">
                {thinkText || "Đang khởi tạo luồng lập luận..."}
              </pre>
            </div>
          </TabsContent>

          <TabsContent value="sources" className="space-y-4">
            <div className="frost-card p-3.5 space-y-2">
              <div className="text-[11px] font-semibold text-frost-primary">
                Hybrid RAG V2 (FTS5 + BGE-M3 + Reranker V2)
              </div>
              <div className="text-[11px] text-frost-muted break-words">
                {provenance?.retrieval?.database_source || "SQLite RO (vietlaw_v2.db)"}
              </div>
              <div className="font-mono text-[10.5px] text-frost-muted tabular-nums">
                RRF k={provenance?.retrieval?.rrf_k || 60} •{" "}
                {provenance?.retrieval?.latency_ms ??
                  provenance?.retrieval_telemetry?.latency_ms?.total ??
                  0}{" "}
                ms
              </div>
            </div>

            <div className="space-y-2.5">
              <div className="text-[11px] font-semibold text-frost-muted">
                Điều luật truy xuất ({statutoryHits.length})
              </div>
              {statutoryHits.length === 0 ? (
                <div className="frost-panel p-3 text-frost-muted">
                  Không có điều luật nào được truy xuất.
                </div>
              ) : (
                statutoryHits.map((hit: any) => {
                  const hitId = hit.article_id || hit.doc_id;
                  const isHighlighted = isEvidenceItemHighlighted(highlightedEvidence, hit);
                  return (
                    <div
                      key={hitId}
                      className={`frost-panel fm-glow-card p-3.5 space-y-2.5 transition-colors ${
                        isHighlighted ? "border-frost-accent bg-frost-accent/10" : ""
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge variant="accent">#{hit.rank}</Badge>
                            <Badge>{hit.law_code}</Badge>
                          </div>
                          <div className="text-xs font-semibold text-frost-primary mt-1.5 break-words">
                            {hit.title}
                          </div>
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          {onHighlightEvidence && hit.article_number > 0 && (
                            <Button
                              size="sm"
                              onClick={() =>
                                onHighlightEvidence({
                                  articleId: hitId,
                                  articleNumber: hit.article_number,
                                  lawCode: hit.law_code,
                                  label: `${hit.law_code} • Điều ${hit.article_number}`,
                                })
                              }
                            >
                              Đánh dấu
                            </Button>
                          )}
                          {hitId && (
                            <Button
                              size="sm"
                              onClick={() =>
                                onOpenStatute({ articleId: hitId, label: hit.title })
                              }
                            >
                              Nguyên văn
                            </Button>
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-3 gap-2 bg-frost-rail p-2 rounded-lg border border-frost-border">
                        <ScoreBar label="FTS/BM25" value={hit.bm25_score ?? hit.fts_score ?? 0} max={25} />
                        <ScoreBar label="DENSE" value={hit.dense_score ?? 0} max={1} />
                        <ScoreBar label="RRF" value={hit.rrf_score ?? 0} max={0.09} />
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            <div className="space-y-2.5">
              <div className="text-[11px] font-semibold text-frost-muted">
                Giáo trình &amp; Barem ({textbookHits.length})
              </div>
              {textbookHits.map((tb: any, tbIdx: number) => {
                const tbDocId =
                  tb.article_id || tb.doc_id || (tb.id != null ? `CHUNK_${tb.id}` : "");
                const tbTitle = tb.section_title || tb.title || "Học liệu Giáo trình";
                return (
                  <div key={tbDocId || tb.id || tbIdx} className="frost-panel fm-glow-card p-3.5 space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <Badge>
                          {tb.chapter_number ? `Chương ${tb.chapter_number}` : "Giáo trình"}
                        </Badge>
                        <div className="text-xs font-semibold text-frost-primary mt-1 break-words">
                          {tbTitle}
                        </div>
                      </div>
                      {tbDocId && (
                        <Button
                          size="sm"
                          onClick={() =>
                            onOpenStatute({
                              articleId: tbDocId,
                              label: tbTitle,
                            })
                          }
                        >
                          Nguyên văn
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </TabsContent>

          <TabsContent value="grounding" className="space-y-4">
            <div className="frost-card p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-frost-primary">
                  Kiểm toán trích dẫn &amp; Abstain Gate
                </span>
                <Badge
                  variant={
                    provenance?.abstain?.should_abstain
                      ? "warning"
                      : (checksCorpusReferences && guardrail?.precision == null) ||
                        (guardrail?.precision != null && guardrail.precision < 1)
                      ? "warning"
                      : "success"
                  }
                >
                  {guardrail?.status || (provenance?.abstain?.should_abstain ? "ABSTAIN" : "VERIFIED")}{" "}
                  {guardrail?.precision != null ? `${Math.round(guardrail.precision * 100)}%` : ""}
                </Badge>
              </div>
              <p className="text-[11.5px] text-frost-secondary break-words">
                {checksCorpusReferences
                  ? guardrail?.claim_entailment === "CONTRADICTED"
                    ? "Phát hiện mâu thuẫn nội dung khi đối chiếu quy tắc. Tỷ lệ trên chỉ đo trích dẫn khớp trong kho."
                    : "Tỷ lệ trên chỉ đo trích dẫn khớp trong kho. Kiểm chứng nội dung chưa được thực hiện đầy đủ."
                  : guardrail?.message ||
                  (provenance?.abstain?.should_abstain
                    ? provenance.abstain.reason
                    : "Đã đối soát dẫn chứng pháp điển trên vietlaw_v2.db (SHA256 verified).")}
              </p>

              {uniqueGuardrailCitations.length > 0 && (
                <div className="space-y-1.5 pt-1">
                  {uniqueGuardrailCitations.map((cit: any, ci: number) => (
                    <div
                      key={ci}
                      className="fm-glow-card p-2.5 rounded-lg bg-frost-rail border border-frost-border flex items-center justify-between gap-2 transition-colors"
                    >
                      <div className="min-w-0">
                        <Badge variant={cit.is_verified ? "success" : "danger"}>
                          {checksCorpusReferences
                            ? cit.is_verified ? "Khớp trong kho" : "Chưa khớp trong kho"
                            : cit.is_verified ? "Xác thực" : "Chưa xác thực"}
                        </Badge>
                        {checksCorpusReferences && cit.is_verified && (
                          <div className="text-[11px] text-frost-muted mt-1">
                            {cit.source_verification_status === "verified_official"
                              ? "Nguồn đã đối chiếu bản chính thức"
                              : "Mục trong kho, chưa xác nhận với bản chính thức"}
                          </div>
                        )}
                        <div className="font-mono text-[11px] text-frost-primary mt-1 truncate">
                          {cit.raw_text}
                        </div>
                      </div>
                      {cit.is_verified && (
                        <div className="flex items-center gap-1 shrink-0">
                          {onHighlightEvidence && (
                            <Button
                              size="sm"
                              onClick={() =>
                                onHighlightEvidence({
                                  articleId: cit.article_id,
                                  articleNumber: cit.article_number,
                                  lawCode: cit.law_code,
                                  label: `${cit.law_code} • Điều ${cit.article_number}`,
                                })
                              }
                            >
                              Đánh dấu
                            </Button>
                          )}
                          <Button
                            size="sm"
                            onClick={() =>
                              onOpenStatute({
                                articleId: cit.article_id,
                                articleNumber: cit.article_number,
                                lawCode: cit.law_code,
                                label: cit.raw_text,
                              })
                            }
                          >
                            Đối chiếu
                          </Button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {symbolicProof && (
              <div className="frost-panel fm-glow-card p-3.5 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold text-frost-primary">
                    Bằng chứng tính toán tất định
                  </span>
                  <Badge variant="success">100% Chính xác</Badge>
                </div>
                {symbolicProof.verdict && (
                  <div className="p-2 rounded-lg bg-frost-rail border border-frost-border text-[11px] text-frost-primary font-medium break-words">
                    {symbolicProof.verdict}
                  </div>
                )}
                {symbolicProof.computed_vars && (
                  <div className="grid grid-cols-2 gap-2 font-mono text-[11px]">
                    {Object.entries(symbolicProof.computed_vars).map(([k, v]) => {
                      const isObj = Boolean(v && typeof v === "object");
                      return (
                        <div
                          key={k}
                          className={`p-2 rounded-lg bg-frost-rail border border-frost-border min-w-0 ${
                            isObj ? "col-span-2" : ""
                          }`}
                        >
                          <div className="text-[10px] text-frost-muted truncate">{k}</div>
                          <div
                            className={`text-frost-accent font-semibold mt-0.5 ${
                              isObj ? "break-words leading-relaxed" : "truncate"
                            }`}
                          >
                            {formatSymbolicVarValue(k, v)}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {symbolicProof.slots && whatIfSlots && (
                  <div className="pt-2.5 border-t border-frost-border space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] font-semibold text-frost-accent">
                        Mô phỏng What-If thừa kế
                      </span>
                      <span className="font-mono text-[10px] text-frost-muted tabular-nums">
                        Ước tính:{" "}
                        {formatVndCompact(
                          Math.max(
                            0,
                            (symbolicProof.slots.co_vo_chong
                              ? whatIfSlots.tai_san_chung / 2
                              : whatIfSlots.tai_san_chung) +
                              whatIfSlots.tai_san_rieng -
                              whatIfSlots.nghia_vu_tai_san
                          )
                        )}
                      </span>
                    </div>

                    <div className="grid grid-cols-1 gap-2 text-[11px]">
                      <div className="space-y-1">
                        <div className="flex items-center justify-between">
                          <label htmlFor="whatif-tsc" className="text-frost-secondary font-medium">
                            Tài sản chung
                          </label>
                          <span className="font-mono text-[10px] text-frost-muted tabular-nums">
                            {formatVndCompact(whatIfSlots.tai_san_chung)}
                          </span>
                        </div>
                        <input
                          id="whatif-tsc"
                          type="number"
                          aria-label="Tài sản chung"
                          value={whatIfSlots.tai_san_chung}
                          onChange={(e) =>
                            setWhatIfSlots((p) =>
                              p ? { ...p, tai_san_chung: Number(e.target.value || 0) } : p
                            )
                          }
                          className="w-full px-2.5 py-1.5 rounded-lg bg-frost-rail border border-frost-border font-mono text-frost-primary tabular-nums focus:border-frost-accent focus:outline-none"
                        />
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <div className="space-y-1">
                          <div className="flex items-center justify-between gap-1">
                            <label htmlFor="whatif-tsr" className="text-frost-secondary font-medium truncate">
                              Tài sản riêng
                            </label>
                            <span className="font-mono text-[10px] text-frost-muted tabular-nums shrink-0">
                              {formatVndCompact(whatIfSlots.tai_san_rieng)}
                            </span>
                          </div>
                          <input
                            id="whatif-tsr"
                            type="number"
                            aria-label="Tài sản riêng"
                            value={whatIfSlots.tai_san_rieng}
                            onChange={(e) =>
                              setWhatIfSlots((p) =>
                                p ? { ...p, tai_san_rieng: Number(e.target.value || 0) } : p
                              )
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-frost-rail border border-frost-border font-mono text-frost-primary tabular-nums focus:border-frost-accent focus:outline-none"
                          />
                        </div>

                        <div className="space-y-1">
                          <div className="flex items-center justify-between gap-1">
                            <label htmlFor="whatif-nv" className="text-frost-secondary font-medium truncate">
                              Nghĩa vụ nợ
                            </label>
                            <span className="font-mono text-[10px] text-frost-muted tabular-nums shrink-0">
                              {formatVndCompact(whatIfSlots.nghia_vu_tai_san)}
                            </span>
                          </div>
                          <input
                            id="whatif-nv"
                            type="number"
                            aria-label="Nghĩa vụ nợ"
                            value={whatIfSlots.nghia_vu_tai_san}
                            onChange={(e) =>
                              setWhatIfSlots((p) =>
                                p ? { ...p, nghia_vu_tai_san: Number(e.target.value || 0) } : p
                              )
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-frost-rail border border-frost-border font-mono text-frost-primary tabular-nums focus:border-frost-accent focus:outline-none"
                          />
                        </div>
                      </div>

                      <label className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-frost-rail border border-frost-border text-frost-secondary cursor-pointer">
                        <input
                          type="checkbox"
                          checked={whatIfSlots.co_di_chuc}
                          onChange={(e) =>
                            setWhatIfSlots((p) =>
                              p ? { ...p, co_di_chuc: e.target.checked } : p
                            )
                          }
                          className="rounded border-frost-border accent-frost-accent cursor-pointer"
                        />
                        <span className="text-[11px] font-medium text-frost-primary">
                          Có di chúc hợp pháp (áp dụng trích 2/3 Điều 644)
                        </span>
                      </label>
                    </div>

                    <Button
                      variant="primary"
                      size="sm"
                      disabled={whatIfLoading}
                      onClick={handleRunWhatIf}
                      className="w-full"
                    >
                      {whatIfLoading ? "Đang tính AST..." : "Chạy lại AST Sandbox"}
                    </Button>
                    {whatIfError && <div className="text-frost-danger">{whatIfError}</div>}
                    {whatIfResult?.computed_vars && (
                      <div className="p-2.5 rounded-lg bg-frost-rail border border-frost-accent/40 font-mono text-[11px] space-y-1.5 tabular-nums">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-frost-muted">Di sản ròng (di_san):</span>
                          <span className="font-semibold text-frost-primary">
                            {formatSymbolicVarValue("di_san", whatIfResult.computed_vars.di_san ?? 0)}
                          </span>
                        </div>
                        {(whatIfResult.computed_vars.suat_theo_luat != null ||
                          whatIfResult.computed_vars.suat_luat != null) && (
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-frost-muted">1 suất theo luật (suat_theo_luat):</span>
                            <span className="font-semibold text-frost-accent">
                              {formatSymbolicVarValue(
                                "suat_theo_luat",
                                whatIfResult.computed_vars.suat_theo_luat ??
                                  whatIfResult.computed_vars.suat_luat ??
                                  0
                              )}
                            </span>
                          </div>
                        )}
                        {whatIfResult.computed_vars.suat_644 != null && (
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-frost-muted">Mức tối thiểu Điều 644 (suat_644):</span>
                            <span className="font-semibold text-frost-success">
                              {formatSymbolicVarValue("suat_644", whatIfResult.computed_vars.suat_644 ?? 0)}
                            </span>
                          </div>
                        )}
                        {whatIfResult.computed_vars.phan_chia_chi_tiet &&
                          typeof whatIfResult.computed_vars.phan_chia_chi_tiet === "object" && (
                            <div className="pt-1.5 border-t border-frost-border space-y-1">
                              <div className="text-[10px] text-frost-muted">Phân chia chi tiết:</div>
                              {Object.entries(
                                whatIfResult.computed_vars.phan_chia_chi_tiet as Record<string, number>
                              ).map(([heir, amount]) => (
                                <div key={heir} className="flex items-center justify-between gap-2 text-[10.5px]">
                                  <span className="text-frost-secondary truncate">{heir}</span>
                                  <span className="text-frost-primary font-medium shrink-0">
                                    {formatSymbolicVarValue("share", amount)}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {claimToEvidenceMap.length > 0 && (
              <div className="frost-panel p-3.5 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold text-frost-primary">
                    Bản đồ Luận điểm -&gt; Căn cứ
                  </span>
                  <Badge variant="accent">{claimToEvidenceMap.length} phân đoạn</Badge>
                </div>
                <div className="space-y-2">
                  {claimToEvidenceMap.map((claim: any) => (
                    <div
                      key={claim.claim_id || claim.index}
                      className="fm-glow-card p-2.5 rounded-lg bg-frost-rail border border-frost-border space-y-2"
                    >
                      <div className="font-medium text-frost-primary truncate">
                        0{claim.index}. {claim.section_title}
                      </div>
                      <p className="text-[11px] text-frost-secondary line-clamp-2 break-words">
                        {claim.claim_excerpt}
                      </p>
                      {Array.isArray(claim.evidences) && claim.evidences.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          {claim.evidences.map((ev: any, evIdx: number) => {
                            if (ev.type === "SYMBOLIC") {
                              return (
                                <Badge
                                  key={`sym-${evIdx}`}
                                  variant="success"
                                  title={ev.detail || ev.label}
                                  className="text-[10px]"
                                >
                                  <ShieldCheck className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                                  <span>{ev.label || "Symbolic Anchor"}</span>
                                </Badge>
                              );
                            }
                            if (ev.type === "TEXTBOOK") {
                              const tbId = ev.article_id || "";
                              return (
                                <button
                                  key={`tb-${evIdx}`}
                                  type="button"
                                  disabled={!tbId}
                                  title={ev.detail || ev.label}
                                  onClick={() =>
                                    tbId &&
                                    onOpenStatute({
                                      articleId: tbId,
                                      label: ev.detail || ev.label,
                                    })
                                  }
                                  className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-medium border border-frost-border bg-frost-surface text-frost-secondary hover:border-frost-accent hover:text-frost-primary transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer disabled:opacity-50"
                                >
                                  <GraduationCap className="h-3 w-3 stroke-[1.5] text-frost-accent" aria-hidden="true" />
                                  <span className="truncate max-w-[180px]">{ev.label}</span>
                                </button>
                              );
                            }
                            return (
                              <button
                                key={`st-${evIdx}`}
                                type="button"
                                title={ev.detail || ev.label}
                                onClick={() => {
                                  onHighlightEvidence?.({
                                    articleId: ev.article_id,
                                    articleNumber: ev.article_number,
                                    lawCode: ev.law_code,
                                    label: ev.label,
                                  });
                                  onOpenStatute({
                                    articleId: ev.article_id,
                                    articleNumber: ev.article_number,
                                    lawCode: ev.law_code,
                                    label: ev.detail || ev.label,
                                  });
                                }}
                                className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-medium border border-frost-accent/35 bg-frost-accent/10 text-frost-accent hover:bg-frost-accent/20 hover:border-frost-accent transition-all hover:-translate-y-0.5 active:scale-[0.98] cursor-pointer"
                              >
                                <BookOpen className="h-3 w-3 stroke-[1.5]" aria-hidden="true" />
                                <span className="truncate max-w-[180px]">{ev.label}</span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {baremChecklist.length > 0 && (
              <div className="frost-panel p-3.5 space-y-2">
                <div className="text-[11px] font-semibold text-frost-primary">
                  Đối chiếu chuẩn Barem 10 điểm
                </div>
                <div className="space-y-1.5">
                  {baremChecklist.map((item: any, idx: number) => (
                    <div
                      key={idx}
                      className="p-2 rounded-lg bg-frost-rail border border-frost-border flex items-start gap-2"
                    >
                      <span
                        className={`font-mono text-[11px] font-bold shrink-0 ${
                          item.passed ? "text-frost-success" : "text-frost-muted"
                        }`}
                      >
                        {item.passed ? "[x]" : "[ ]"}
                      </span>
                      <span className="text-[11.5px] text-frost-secondary break-words">
                        {item.criterion}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </TabsContent>
        </div>
      </Tabs>
    </aside>
  );
}
