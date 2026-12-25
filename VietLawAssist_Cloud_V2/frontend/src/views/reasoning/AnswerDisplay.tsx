import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { ArrowUpRight, BookOpen, Check, Copy, FileText, GitCompareArrows, HelpCircle, LoaderCircle, RefreshCw, Scale, ThumbsDown, ThumbsUp } from "lucide-react";
import LegalMarkdownRenderer, { prepareMarkdown } from "@/components/LegalMarkdownRenderer";
import ProvenanceInspector from "@/components/ProvenanceInspector";
import { Recovery } from "./Recovery";
import { describeError } from "@/api/client";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { useOpsAuth } from "@/context/OpsAuthContext";
import type { Turn } from "@/context/history";
import { PracticeDownload } from "@/components/PracticeDownload";
import { AnswerActions } from "@/components/AnswerActions";
import { answerClipboardHtml, answerPlainText, answerSnapshot } from "@/components/answer-document";
import { answerOrigin, evidenceOnly, sourceMismatch } from "@/context/answer-origin";
import { annotate, assess } from "@/context/evidence";
import { modeLabel, stripInlineMarkdown } from "@/lib/displayLabels";
import { CitationPanel, showCitation, type OpenSource } from "./CitationPanel";
import { friendlySourceLabel, isTextbookSourceId } from "./citation-label";
import { focusEditor } from "./constants";
import { readAhead, locationLabel } from "@/context/article-lookup";
import { AnswerSection, EvidenceSummary, Understanding } from "./AnswerSections";
import { ExamOverview } from "./ExamOverview";
import WhatIfPanel from "./WhatIfPanel";
import CompareDisplay from "./CompareDisplay";
import SolutionReaderModal from "./SolutionReaderModal";

const outcomes: Record<string, string> = {
  clarification: "Cần bổ sung dữ kiện",
  error: "Không thể xử lý yêu cầu lúc này",
};
function Actions({ turn: t }: { turn: Turn }) {
  const { rate, features } = useWorkspaceSessions();
  const report = evidenceOnly(t) ? "Báo lỗi phản hồi" : "Báo lỗi lời giải";
  const [notice, set] = useState("");
  const [note, edit] = useState<string | null>(null);
  const [busy, wait] = useState(false);
  const [share, consent] = useState(false);
  async function vote(r: 1 | -1) {
    wait(true);
    try {
      await rate(t, r, note?.trim(), r === -1 && share);
      edit(null);
      set("");
    } catch (e) {
      set(describeError(e));
    } finally {
      wait(false);
    }
  }
  return (
    <div className="actions">
      {t.rating ? (
        <span className="good">
          <Check /> Đã phản hồi
        </span>
      ) : (
        features.feedback === true &&
        t.telemetry?.turn_id != null &&
        t.query && (
          <>
            <button
              disabled={busy}
              className="icon"
              aria-label="Hữu ích"
              title="Hữu ích"
              onClick={() => vote(1)}
            >
              <ThumbsUp />
            </button>
            <button
              disabled={busy}
              className="icon"
              aria-label={report}
              title={report}
              onClick={() => edit("")}
            >
              <ThumbsDown />
            </button>
          </>
        )
      )}
      <span role="status" className="sub">
        {notice}
      </span>
      {note !== null && (
        <form
          className="feedback"
          onSubmit={(e) => {
            e.preventDefault();
            void vote(-1);
          }}
        >
          <textarea
            autoFocus
            maxLength={1500}
            className="field"
            aria-label="Ghi chú phản hồi"
            placeholder="Điểm cần xem lại (không bắt buộc)"
            value={note}
            onChange={(e) => edit(e.target.value)}
          />
          {features.account_history && (
            <label>
              <input type="checkbox" checked={share} onChange={(e) => consent(e.target.checked)} />{" "}
              Chia sẻ riêng câu hỏi và nội dung trả về của lượt này với quản trị viên
            </label>
          )}
          <button className="primary" disabled={busy}>
            Gửi phản hồi
          </button>
          <button
            type="button"
            className="quiet"
            onClick={() => {
              consent(false);
              edit(null);
            }}
          >
            Đóng
          </button>
        </form>
      )}
    </div>
  );
}
function QuestionSources({
  turn,
  open,
  missing,
}: {
  turn: Turn;
  open: OpenSource;
  missing?: ReturnType<typeof readAhead>;
}) {
  const refs = useMemo(() => missing ?? readAhead(turn.query), [turn.query, missing]);
  if (!refs.length || turn.expired) return null;
  return (
    <div className="query-sources" data-no-export>
      <p className="sub">Tra cứu điều luật trong đề</p>
      <div className="actions">
        {refs.map((ref) => {
          const label = locationLabel(ref);
          return (
            <button
              key={label}
              className="soft"
              type="button"
              onClick={() =>
                open({
                  preview: true,
                  articleNumber: ref.articleNumber,
                  lawCode: ref.lawCode,
                  clauses: ref.clause ? [ref.clause] : [],
                  point: ref.point,
                  context: label,
                })
              }
            >
              {label}
            </button>
          );
        })}
      </div>
    </div>
  );
}
function Waiting({ turn, open }: { turn: Turn; open: OpenSource }) {
  const { notice, stage } = turn;
  const { opsState } = useOpsAuth();
  const gpuReady = opsState?.gpu?.state === "ready";
  const [start] = useState(() => turn.startedAt ?? Date.now());
  const [seconds, tick] = useState(() => Math.max(0, Math.floor((Date.now() - start) / 1000)));
  useEffect(() => {
    prepareMarkdown();
    const timer = setInterval(
      () => tick(Math.max(0, Math.floor((Date.now() - start) / 1000))),
      1000,
    );
    return () => clearInterval(timer);
  }, []);
  const steps = [
    { key: "retrieval", label: "1. Truy xuất kho dữ liệu" },
    { key: "analyzing", label: "2. Mô hình phân tích" },
    { key: "answering", label: "3. Xuất lời giải" },
  ];
  const currentIdx =
    stage === "answering" || stage === "verifying" ? 2 : stage === "analyzing" ? 1 : 0;
  return (
    <div className="waiting">
      <LoaderCircle className="animate-spin" />
      <div>
        <span role="status">{notice}{notice && !/[.!?…]$/.test(notice) ? "…" : ""}</span>{" "}
        <span className="sub">{seconds} giây</span>
        <div className="mt-1.5 flex flex-wrap gap-2 text-xs">
          {steps.map((s, idx) => (
            <span
              key={s.key}
              className={idx === currentIdx ? "font-semibold opacity-100" : idx < currentIdx ? "opacity-75" : "opacity-45"}
            >
              {idx < currentIdx ? "✓ " : idx === currentIdx ? "● " : "○ "}
              {s.label}
            </span>
          ))}
        </div>
        {seconds >= 4 && currentIdx < 2 && !notice?.startsWith("Mất kết nối") && (
          <p className="sub mt-1">
            {seconds >= 90
              ? "Đã quá 90 giây. Máy chủ có thể vẫn xử lý, đừng gửi lại cùng đề."
              : seconds >= 30
                ? "Lời giải đang mất hơn 30 giây. Bạn có thể chuyển sang Tra cứu luật trong tab này mà không cần gửi lại."
                : gpuReady
                  ? "Hệ thống AI đã sẵn sàng — đang phân tích và đối chiếu căn cứ (~5–15 giây)..."
                  : "Đang khởi động máy chủ AI từ trạng thái nghỉ (~30–50 giây cho lượt đầu tiên)..."}
          </p>
        )}
        <QuestionSources turn={turn} open={open} />
        {seconds >= 30 && <PracticeDownload />}
      </div>
    </div>
  );
}

const fields: Record<string, string> = {
  heirs: "Người thừa kế",
  age: "Độ tuổi",
  age_years: "Tuổi khi thực hiện hành vi",
  offense: "Tội danh",
  offense_name: "Tội danh",
  offense_article_blhs: "Điều luật về tội danh",
  max_penalty_years: "Mức cao nhất của khung hình phạt",
  severity: "Loại tội phạm",
  date_of_birth: "Ngày sinh",
  offense_date: "Ngày thực hiện hành vi",
  net_estate_vnd: "Giá trị di sản ròng",
  tai_san_chung_vnd: "Tài sản chung",
  tai_san_rieng_vnd: "Tài sản riêng",
  separate_assets_vnd: "Tài sản riêng (đồng)",
  common_assets_vnd: "Tài sản chung (đồng)",
  joint_assets_vnd: "Tài sản chung (đồng)",
  debts_vnd: "Nghĩa vụ tài sản (đồng)",
  debts: "Nghĩa vụ tài sản",
  spouse: "Vợ hoặc chồng",
  children: "Các con",
  parents_alive: "Cha, mẹ còn sống",
  will_status: "Tình trạng di chúc",
  deceased: "Người để lại di sản",
  deceased_name: "Người để lại di sản",
  is_intentional: "Hình thức lỗi",
  has_valid_will: "Tình trạng di chúc",
};
function displayField(value: string) {
  return (
    Object.prototype.hasOwnProperty.call(fields, value) ? fields[value]
      : /^[a-z_0-9.]+$/i.test(value) ? "Cần làm rõ thêm dữ kiện trong đề" : value
  );
}
type AnswerProps = {
  turn: Turn;
  open: OpenSource;
  latest: boolean;
};

function FailedTurn({ turn: t, open, latest }: AnswerProps) {
  const { submit, create, active, features, cannotSend, canReplay, blockTurn, recoverTurn } =
    useWorkspaceSessions();
  return (
    <div className="callout" role="alert">
      <p>{t.notice}</p>
      {latest && <QuestionSources turn={t} open={open} />}
      {latest && !t.expired && <PracticeDownload />}
      {latest && features.session_status === true && active.serverId && (
        <Recovery
          block={(value) => blockTurn(t.id, value)}
          id={active.serverId}
          recover={(turnId) => recoverTurn(t, turnId)}
          known={
            t.telemetry?.turn_id ??
            active.turns
              .slice(0, -1)
              .reverse()
              .find((v) => v.telemetry?.turn_id)?.telemetry?.turn_id
          }
        />
      )}
      {latest && (
        <div className="actions">
          {!t.expired && (
            <button className="soft" disabled={cannotSend && !canReplay(t)} onClick={() => submit(t)}>
              <RefreshCw />
              Thử lại
            </button>
          )}
          <button
            className="quiet"
            onClick={() => {
              create(t.query);
              focusEditor();
            }}
          >
            Mở ở bài mới
          </button>
        </div>
      )}
    </div>
  );
}

function Clarify({ mode }: { mode: string }) {
  const { patch, features } = useWorkspaceSessions();
  return (
    <button
      className="quiet"
      onClick={() => {
        if (mode === "CIVIL_INHERIT" && features.inheritance_follow_up !== false)
          patch({ action: "continue" });
        focusEditor();
      }}
    >
      Bổ sung dữ kiện
    </button>
  );
}

// Draft changes update the workspace context. Keep that subscription in the
// controls that need it, so a keystroke doesn't rebuild each table and source.
export const AnswerDisplay = memo(function AnswerDisplay({ turn: t, open, latest }: AnswerProps) {
  const { active, submitFollowUp, cannotSend } = useWorkspaceSessions();
  const [readerOpen, setReaderOpen] = useState(false);
  const [whatIfOpen, setWhatIfOpen] = useState(false);
  const [copiedCard, setCopiedCard] = useState(false);
  const evidence = useMemo(() => annotate(t), [t]);
  const { math, statement, law } = useMemo(
    () => assess(t, evidence),
    [t, evidence],
  );
  const allHits = useMemo(
    () => [
      ...(t.provenance?.statutory_hits ?? []),
      ...(t.provenance?.expanded_evidence ?? []),
      ...(t.provenance?.textbook_hits ?? []),
      ...evidence.sources,
    ],
    [t.provenance, evidence.sources],
  );
  const asOf = t.provenance?.as_of ?? t.telemetry?.as_of;
  const interpretation = t.provenance?.interpretation ?? t.telemetry?.interpretation;
  const coverage = t.provenance?.evidence_coverage ?? t.telemetry?.evidence_coverage;
  const showReference = useCallback((href: string) => {
    const link = evidence.links.find((l) => l.href === href);
    if (!link) return false;
    showCitation(evidence, link, open, asOf);
    return true;
  }, [evidence, open, asOf]);
  const rootId = "answer-" + t.id;
  const copyRootId = "answer-body-" + t.id;
  const copyOnlySolution = useCallback(async () => {
    try {
      const snapshot = answerSnapshot(copyRootId);
      const plain = answerPlainText(snapshot);
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/plain": new Blob([plain], { type: "text/plain" }),
            "text/html": new Blob([answerClipboardHtml(snapshot)], { type: "text/html" }),
          }),
        ]);
      } else {
        await navigator.clipboard.writeText(plain);
      }
      setCopiedCard(true);
      window.setTimeout(() => setCopiedCard(false), 2000);
    } catch {
      /* Clipboard permission denied; user can use Ctrl+C. */
    }
  }, [copyRootId]);
  const outcome = t.telemetry?.outcome ?? "";
  const exam = t.provenance?.exam;
  const origin = answerOrigin(t);
  const references = evidenceOnly(t);
  const missing = [
    ...new Set([
      ...(t.telemetry?.extraction_missing_fields ?? []),
      ...(t.provenance?.extraction_missing_fields ?? []),
    ]),
  ];
  const scopeOnly =
    !sourceMismatch(t) &&
    ["scope_abstain", "model_identity", "scope_greeting"].includes(
      t.telemetry?.answer_source || t.provenance?.answer_source || "",
    );
  const caution = scopeOnly || references
    ? null
    : outcomes[outcome] || null;
  const isCompareTurn = Boolean(t.compareProgress || t.compareResult);
  const mode = t.telemetry?.mode || t.provenance?.mode || t.mode;
  const structured = Boolean(interpretation || coverage);
  const showDetails = t.state !== "waiting" && Boolean(t.answer) && !scopeOnly && !isCompareTurn;
  const legalUpdateNotice = t.state === "done" ? t.provenance?.legal_update_notice : undefined;
  const hasSources =
    evidence.sources.length > 0 || (t.provenance?.verified_parts?.source_ids?.length ?? 0) > 0;
  const plainSummaryExcerpt = useMemo(() => {
    if (!t.answer) return "";
    const clean = stripInlineMarkdown(t.answer);
    if (clean.length <= 240) return clean;
    const cut = clean.slice(0, 236).replace(/\s+\S*$/, "").trimEnd();
    return (cut || clean.slice(0, 236)) + "…";
  }, [t.answer]);
  const wordCount = useMemo(() => {
    if (!t.answer) return 0;
    return t.answer.trim().split(/\s+/).filter(Boolean).length;
  }, [t.answer]);
  const verifiedBadge =
    !references && (math || law || statement)
      ? math
        ? mode === "CRIMINAL_AGE"
          ? "Đã kiểm tra tuổi"
          : "Phép tính đã kiểm chứng"
        : statement
          ? "Đã kiểm tra nhận định"
          : "Đã đối chiếu nguồn"
      : undefined;
  const answerBody = t.answer ? (
    <div id={copyRootId} className="answer-body">
      <LegalMarkdownRenderer
        content={evidence.markdown}
        preview={evidence.preview}
        onCitationClick={showReference}
      />
    </div>
  ) : null;
  const citations = (
    <CitationPanel
      hideHeading
      evidence={evidence}
      clauses={t.telemetry?.guardrail?.citations}
      p={t.provenance}
      open={open}
    />
  );
  return (
    <article className="turn">
      {t.query && <div className="question">{t.query}</div>}
      <div className="reply-head">
        <span className="mini-logo">V</span> VietLaw{" "}
        <span className="sub">{exam ? "Đề nhiều câu, ý" : modeLabel(mode)}</span>
      </div>
      {t.state === "waiting" && !isCompareTurn && <Waiting turn={t} open={open} />}
      {t.state === "failed" && (
        <FailedTurn turn={t} open={open} latest={latest} />
      )}
      <div id={rootId} className="document-body">
        {isCompareTurn ? (
          <CompareDisplay
            compare={t.compareResult}
            progress={t.compareProgress}
            autoOpen={latest && t.state === "waiting"}
            openSource={open}
            originalQuestion={t.query}
          />
        ) : !references && origin ? (
          <p className="answer-origin sub" data-no-export>{origin}</p>
        ) : null}
        {showDetails && legalUpdateNotice && (
          <p className="sub" data-no-export>
            {legalUpdateNotice}
            {!exam && asOf && (
              <> Ngày áp dụng căn cứ <time dateTime={asOf}>{asOf.split("-").reverse().join("/")}</time>.</>
            )}
          </p>
        )}
        {t.answer && t.state === "failed" && <p className="caution">{t.notice}</p>}
        {caution && (
          <div className="callout" role="status">
            <strong>{caution}</strong>
            {!!missing.length && <p>{[...new Set(missing.map(displayField))].join(" · ")}</p>}
            {outcome === "clarification" && latest && (
              <Clarify mode={mode} />
            )}
          </div>
        )}
        {t.state === "done" && !references && (
          <span role="status" className="sr-only">
            Đã nhận phản hồi.
          </span>
        )}
        {!isCompareTurn && t.state === "done" && t.answer && exam && (
          <ExamOverview
            exam={exam}
            query={t.query}
            rootId={rootId}
            hits={allHits}
            open={open}
          />
        )}
        {!isCompareTurn && t.state === "waiting" && answerBody && (
          <section className="solution-card" aria-label="Đang soạn lời giải">
            <header className="solution-card-head" data-no-export>
              <div className="solution-card-heading">
                <span className="solution-card-title">
                  {t.stage === "verifying" ? "Đang kiểm chứng điều luật..." : "Đang soạn lời giải trực tiếp..."}
                </span>
              </div>
              <button
                type="button"
                className="solution-copy-btn"
                onClick={() => setReaderOpen(true)}
              >
                <BookOpen size={14} /> Mở xem trực tiếp
              </button>
            </header>
            <div className="solution-card-body max-h-44 overflow-hidden">{answerBody}</div>
          </section>
        )}
        {!isCompareTurn && t.state === "done" && t.answer && scopeOnly && answerBody}
        {!isCompareTurn && t.state === "done" && t.answer && !scopeOnly && (
          <>
            {/* Hidden exportable body so Copy / Word / PDF work seamlessly before opening the modal */}
            <div className="sr-only" aria-hidden="true">
              {answerBody}
            </div>

            {/* Inline Analysis & Citations */}
            <section className="solution-card quick-summary-card focused" aria-label="Phân tích và dẫn chứng" data-no-export>
              <div className="quick-summary-head">
                <strong>Phân tích &amp; Tóm tắt trọng tâm</strong>
                <span className="solution-mode-pill">{exam ? "Đề nhiều câu" : modeLabel(mode)}</span>
              </div>
              {t.provenance?.quick_summary?.verdict ? (
                <p className="quick-summary-verdict">
                  {t.provenance.quick_summary.verdict.includes("TỪ CHỐI TRẢ LỜI")
                    ? "Chưa đủ căn cứ pháp lý hoặc nằm ngoài phạm vi môn Pháp luật Đại cương."
                    : t.provenance.quick_summary.verdict}
                </p>
              ) : (
                plainSummaryExcerpt && <p className="quick-summary-verdict">{plainSummaryExcerpt}</p>
              )}
              {(t.provenance?.quick_summary?.key_points?.length ?? 0) > 0 && (
                <ul className="quick-summary-points">
                  {t.provenance!.quick_summary!.key_points.map((pt, idx) => (
                    <li key={idx}>{pt}</li>
                  ))}
                </ul>
              )}
              {(t.provenance?.quick_summary?.legal_basis?.length ?? 0) > 0 && (
                <div className="quick-summary-basis">
                  <span>Dẫn chứng:</span>
                  {t.provenance!.quick_summary!.legal_basis.map((cid) => {
                    const tbHit = allHits.find((h) => (h.doc_id === cid || h.article_id === cid) && h.doc_type !== "article" && h.article_number == null);
                    const isTb = isTextbookSourceId(cid, allHits);
                    return (
                      <button
                        key={cid}
                        type="button"
                        className="citation-chip"
                        onClick={() =>
                          open(
                            tbHit
                              ? { studyNote: tbHit, asOf }
                              : isTb
                                ? { studyNote: { doc_id: cid, doc_type: "textbook", title: friendlySourceLabel(cid, allHits), content: "Tài liệu giáo trình được dùng để đối chiếu luận điểm." }, asOf }
                                : { articleId: cid, asOf },
                          )
                        }
                      >
                        {friendlySourceLabel(cid, allHits)}
                      </button>
                    );
                  })}
                </div>
              )}
            </section>

            {/* 1-row clickable Solution Trigger Bar */}
            <div className="solution-trigger-card" data-no-export>
              <button
                type="button"
                className="solution-trigger-main"
                onClick={() => setReaderOpen(true)}
              >
                <span className="solution-trigger-icon">
                  <FileText size={18} />
                </span>
                <span className="solution-trigger-text">
                  <strong>{references ? "Tài liệu đối chiếu" : "Lời giải hoàn chỉnh"}</strong>
                  <span className="sub">
                    Bấm để mở trang đọc đầy đủ{wordCount > 0 ? ` (~${wordCount} từ)` : ""}, dễ đọc &amp; chép tay ra giấy
                  </span>
                </span>
                {verifiedBadge && <span className="solution-verified-pill">{verifiedBadge}</span>}
                <span className="solution-trigger-cta">
                  Mở toàn trang <ArrowUpRight size={15} />
                </span>
              </button>
              <button
                type="button"
                className="solution-copy-btn shrink-0"
                onClick={() => void copyOnlySolution()}
              >
                {copiedCard ? <><Check size={14} /> Đã sao chép</> : <><Copy size={14} /> Sao chép</>}
              </button>
            </div>
          </>
        )}
        <SolutionReaderModal
          open={readerOpen}
          onClose={() => setReaderOpen(false)}
          title={references ? "Tài liệu đối chiếu" : "Lời giải hoàn chỉnh"}
          mode={mode}
          badge={verifiedBadge}
          markdown={evidence.markdown}
          preview={evidence.preview}
          originalQuestion={t.query}
          exportTitle={
            references
              ? [origin, t.query.slice(0, 100)].filter(Boolean).join(" · ")
              : t.query.slice(0, 100) || "Lời giải VietLaw"
          }
          citationsNode={hasSources ? citations : undefined}
          onCitationClick={showReference}
        />
        {showDetails && (
          <div className="answer-support-group">
            {hasSources && (
              <AnswerSection title="Nguồn và căn cứ" badge={evidence.sources.length || undefined}>
                {structured && coverage && (
                  <div data-no-export>
                    <EvidenceSummary coverage={coverage} asOf={legalUpdateNotice ? undefined : asOf} />
                  </div>
                )}
                {citations}
              </AnswerSection>
            )}
            {t.provenance?.claim_links && t.provenance.claim_links.length > 0 && (
              <AnswerSection title="Luận điểm & Căn cứ (bấm để xem điều luật/giáo trình)" badge={t.provenance.claim_links.length} noExport>
                <ul className="claim-links-list">
                  {t.provenance.claim_links.slice(0, 12).map((cl, idx) => {
                    const tbHit = allHits.find(
                      (h) => (h.doc_id === cl.source_id || h.article_id === cl.source_id) && h.doc_type !== "article" && h.article_number == null,
                    );
                    const isTb = cl.source_type === "textbook" || isTextbookSourceId(cl.source_id, allHits);
                    return (
                      <li key={idx}>
                        <button
                          type="button"
                          className="claim-link-btn"
                          onClick={() =>
                            open(
                              tbHit
                                ? { studyNote: tbHit, quote: cl.quote, asOf }
                                : isTb
                                  ? {
                                      studyNote: {
                                        doc_id: cl.source_id,
                                        doc_type: "textbook",
                                        title: friendlySourceLabel(cl.source_id, allHits),
                                        content: cl.quote || cl.claim,
                                      },
                                      quote: cl.quote,
                                      asOf,
                                    }
                                  : {
                                      articleId: cl.source_id,
                                      clauses: cl.clause_number != null ? [cl.clause_number] : undefined,
                                      point: cl.point,
                                      quote: cl.quote,
                                      asOf,
                                    },
                            )
                          }
                        >
                          <span className={"claim-badge " + (isTb ? "tb" : "law")}>
                            <Scale size={12} />
                            {isTb ? "Giáo trình" : "Điều luật"} · {friendlySourceLabel(cl.source_id, allHits)}
                          </span>
                          <span className="claim-text">{stripInlineMarkdown(cl.claim)}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </AnswerSection>
            )}
            <ProvenanceInspector turn={t} />
            {structured && interpretation && (
              <AnswerSection title="Chương trình hiểu đề" noExport>
                <Understanding data={interpretation} mode={mode} displayField={displayField} />
              </AnswerSection>
            )}
          </div>
        )}
      </div>
      {t.state !== "waiting" && t.answer && !isCompareTurn && (
        <>
          {outcome !== "abstain" && outcome !== "error" && (
            <>
              <div className="turn-interactive-bar" data-no-export>
                <button
                  type="button"
                  className="soft small"
                  disabled={cannotSend}
                  onClick={() =>
                    void submitFollowUp(
                      `Tại sao kết luận của bài "${t.query.slice(0, 120)}" lại đúng hoặc sai?`,
                      mode || "AUTO",
                      "why_true_false",
                    )
                  }
                >
                  <HelpCircle size={14} /> Tại sao kết luận này đúng/sai?
                </button>
                <button
                  type="button"
                  className={"soft small " + (whatIfOpen ? "active" : "")}
                  onClick={() => setWhatIfOpen((v) => !v)}
                >
                  <GitCompareArrows size={14} /> Thử thay đổi dữ kiện
                </button>
              </div>
              {whatIfOpen && (
                <WhatIfPanel
                  sessionId={active.serverId}
                  baseQuery={t.query}
                  mode={mode}
                  asOf={asOf}
                  baseSummary={t.provenance?.quick_summary}
                  facts={interpretation?.facts}
                  open={open}
                  onClose={() => setWhatIfOpen(false)}
                />
              )}
            </>
          )}
          <AnswerActions
            originalQuestion={exam || t.query.length > 100 || /[\r\n]/.test(t.query) ? t.query : undefined}
            rootId={rootId}
            copyRootId={copyRootId}
            title={
              references
                ? [origin, t.query.slice(0, 100)].filter(Boolean).join(" · ")
                : t.query.slice(0, 100) || "Lời giải VietLaw"
            }
          />
          <Actions turn={t} />
        </>
      )}
    </article>
  );
});
