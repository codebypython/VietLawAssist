import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { BookOpen, Check, GitCompareArrows, HelpCircle, LoaderCircle, RefreshCw, Scale, ThumbsDown, ThumbsUp, Zap } from "lucide-react";
import LegalMarkdownRenderer, { prepareMarkdown } from "@/components/LegalMarkdownRenderer";
import ProvenanceInspector from "@/components/ProvenanceInspector";
import { Recovery } from "./Recovery";
import { describeError } from "@/api/client";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import type { Turn } from "@/context/history";
import { PracticeDownload } from "@/components/PracticeDownload";
import { AnswerActions } from "@/components/AnswerActions";
import { answerOrigin, evidenceOnly, sourceMismatch } from "@/context/answer-origin";
import { annotate, assess } from "@/context/evidence";
import { CitationPanel, showCitation, type OpenSource } from "./CitationPanel";
import { focusEditor, modes } from "./constants";
import { readAhead, locationLabel } from "@/context/article-lookup";
import { AnswerSection, EvidenceSummary, Understanding } from "./AnswerSections";
import { ExamOverview } from "./ExamOverview";
import WhatIfPanel from "./WhatIfPanel";

const outcomes: Record<string, string> = {
  clarification: "Cần bổ sung dữ kiện",
  abstain: "Chưa đủ căn cứ hoặc ngoài phạm vi",
  fallback: "Nội dung dự phòng, cần kiểm tra lại",
  error: "Lỗi xử lý",
  truncated: "Lời đáp chưa đầy đủ",
  empty: "Chưa có lời đáp",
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
                : "Đang khởi động GPU AI lần đầu (~15–25 giây)..."}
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

function EditQuestion({ query }: { query: string }) {
  const { active, patch } = useWorkspaceSessions();
  return (
    <button
      type="button"
      className="soft"
      data-no-export
      onClick={() => {
        if (!active.draft) patch({ draft: query });
        focusEditor();
      }}
    >
      {active.draft ? "Tiếp tục soạn" : "Chỉnh lại câu hỏi"}
    </button>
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
  const [viewMode, setViewMode] = useState<"full" | "quick">("full");
  const [whatIfOpen, setWhatIfOpen] = useState(false);
  const evidence = useMemo(() => annotate(t), [t]);
  const { math, statement, law, articleOnly, reasons, gaps } = useMemo(
    () => assess(t, evidence),
    [t, evidence],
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
    : outcomes[outcome] ||
      (t.provenance?.abstain?.should_abstain
        ? "Chưa đủ căn cứ"
        : missing.length
          ? "Cần kiểm tra dữ kiện"
          : null);
  const mode = t.telemetry?.mode || t.provenance?.mode || t.mode;
  const structured = Boolean(interpretation || coverage);
  const showDetails = t.state !== "waiting" && Boolean(t.answer) && !scopeOnly;
  const legalUpdateNotice = t.state === "done" ? t.provenance?.legal_update_notice : undefined;
  const answerBody = t.answer ? (
    <div className="answer-body">
      <LegalMarkdownRenderer
        content={evidence.markdown}
        preview={evidence.preview}
        onCitationClick={showReference}
      />
    </div>
  ) : null;
  const citations = (
    <CitationPanel evidence={evidence} clauses={t.telemetry?.guardrail?.citations} p={t.provenance} open={open} />
  );
  return (
    <article className="turn">
      {t.query && <div className="question">{t.query}</div>}
      <div className="reply-head">
        <span className="mini-logo">V</span> VietLaw{" "}
        <span className="sub">{exam ? "Đề nhiều câu, ý" : modes[mode] || "Pháp luật đại cương"}</span>
      </div>
      {t.state === "waiting" && <Waiting turn={t} open={open} />}
      {t.state === "failed" && (
        <FailedTurn turn={t} open={open} latest={latest} />
      )}
      <div id={rootId} className="document-body">
        {!references && origin && <p className="answer-origin sub">{origin}</p>}
        {showDetails && legalUpdateNotice && (
          <p className="sub">
            {legalUpdateNotice}
            {!exam && asOf && (
              <> Ngày áp dụng căn cứ <time dateTime={asOf}>{asOf.split("-").reverse().join("/")}</time>.</>
            )}
          </p>
        )}
        {t.answer && t.state === "failed" && <p className="caution">{t.notice}</p>}
        {t.answer && (references || reasons.length > 0) && (
          <aside className="callout review-note" role="status">
            {references && (
              <p>
                <strong className="answer-origin">{origin}</strong> · Chưa có kết luận
              </p>
            )}
            {!!reasons.length && <p><strong>Câu trả lời có thể chưa chính xác</strong></p>}
            {[...new Set(reasons)].map((reason) => (
              <p key={reason}>{reason}</p>
            ))}
            {references ? (
              <>
                {!!missing.length && <p>{[...new Set(missing.map(displayField))].join(" · ")}</p>}
                <div className="actions flex-wrap mt-2" data-no-export>
                  {!!evidence.sources.length && (
                    <button
                      type="button"
                      className="soft"
                      onClick={() => {
                        const heading = document
                          .getElementById(rootId)
                          ?.querySelector<HTMLElement>(".sources h3");
                        const section = heading?.closest("details");
                        if (section) section.open = true;
                        heading?.focus({ preventScroll: true });
                        heading?.scrollIntoView({ block: "start" });
                      }}
                    >
                      Xem căn cứ ({evidence.sources.length})
                    </button>
                  )}
                  {latest && t.query && !t.expired && <EditQuestion query={t.query} />}
                </div>
              </>
            ) : gaps.length ? (
              <QuestionSources turn={t} open={open} missing={gaps} />
            ) : evidence.sources.length ? (
              <p>Đối chiếu lại dữ kiện và mở căn cứ cuối bài trước khi sử dụng.</p>
            ) : (
              <p>Kiểm tra lại dữ kiện và đối chiếu với văn bản chính thức trước khi sử dụng.</p>
            )}
          </aside>
        )}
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
        {t.state === "done" && t.answer && exam && (
          <ExamOverview
            exam={exam}
            query={t.query}
            rootId={rootId}
            hits={[...(t.provenance?.statutory_hits ?? []), ...(t.provenance?.expanded_evidence ?? []),
              ...(t.provenance?.textbook_hits ?? []), ...evidence.sources]}
            open={open}
          />
        )}
        {t.state === "done" && t.answer && !scopeOnly && (
          <div className="view-mode-bar" role="group" aria-label="Chế độ xem lời giải">
            <button
              type="button"
              className={"view-mode-pill " + (viewMode === "quick" ? "active" : "")}
              onClick={() => setViewMode("quick")}
            >
              <Zap size={14} /> Kết luận nhanh
            </button>
            <button
              type="button"
              className={"view-mode-pill " + (viewMode === "full" ? "active" : "")}
              onClick={() => setViewMode("full")}
            >
              <BookOpen size={14} /> Lời giải đầy đủ theo barem
            </button>
          </div>
        )}
        {t.state === "done" && t.provenance?.quick_summary && !scopeOnly && (viewMode === "quick" || Boolean(t.provenance.quick_summary.verdict)) && (
          <section className={"quick-summary-card " + (viewMode === "quick" ? "focused" : "")} aria-label="Kết luận nhanh">
            <div className="quick-summary-head">
              <strong>Kết luận nhanh</strong>
              {viewMode === "quick" && (
                <button type="button" className="quiet small" onClick={() => setViewMode("full")}>
                  Mở lời giải đầy đủ theo barem
                </button>
              )}
            </div>
            {t.provenance.quick_summary.verdict && (
              <p className="quick-summary-verdict">
                {t.provenance.quick_summary.verdict.includes("TỪ CHỐI TRẢ LỜI")
                  ? "Chưa đủ căn cứ pháp lý hoặc nằm ngoài phạm vi môn Pháp luật Đại cương."
                  : t.provenance.quick_summary.verdict}
              </p>
            )}
            {viewMode === "quick" && t.provenance.quick_summary.key_points.length > 0 && (
              <ul className="quick-summary-points">
                {t.provenance.quick_summary.key_points.map((pt, idx) => (
                  <li key={idx}>{pt}</li>
                ))}
              </ul>
            )}
            {t.provenance.quick_summary.legal_basis.length > 0 && (
              <div className="quick-summary-basis">
                <span>Căn cứ:</span>
                {t.provenance.quick_summary.legal_basis.map((cid) => {
                  const tbHit = [...(t.provenance?.textbook_hits ?? []), ...evidence.sources].find((h) => h.doc_id === cid);
                  return (
                    <button
                      key={cid}
                      type="button"
                      className="citation-chip"
                      onClick={() =>
                        open(
                          tbHit && tbHit.doc_type !== "article"
                            ? { studyNote: tbHit, asOf }
                            : { articleId: cid, asOf },
                        )
                      }
                    >
                      {cid}
                    </button>
                  );
                })}
              </div>
            )}
          </section>
        )}
        {t.state === "done" && t.provenance?.claim_links && t.provenance.claim_links.length > 0 && !scopeOnly && (
          <AnswerSection title="Luận điểm & Căn cứ (bấm để xem điều luật/giáo trình)" badge={t.provenance.claim_links.length}>
            <ul className="claim-links-list">
              {t.provenance.claim_links.slice(0, 12).map((cl, idx) => {
                const tbHit = cl.source_type === "textbook"
                  ? [...(t.provenance?.textbook_hits ?? []), ...evidence.sources].find((h) => h.doc_id === cl.source_id)
                  : undefined;
                return (
                  <li key={idx}>
                    <button
                      type="button"
                      className="claim-link-btn"
                      onClick={() =>
                        open(
                          cl.source_type === "textbook" && tbHit
                            ? { studyNote: tbHit, quote: cl.quote, asOf }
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
                      <span className={"claim-badge " + (cl.source_type === "textbook" ? "tb" : "law")}>
                        <Scale size={12} />
                        {cl.source_type === "textbook" ? "Giáo trình" : "Điều luật"} · {cl.source_id}
                      </span>
                      <span className="claim-text">{cl.claim}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </AnswerSection>
        )}
        {showDetails && structured && viewMode === "full" && (
          <>
            <AnswerSection title="Chương trình hiểu đề">
              <Understanding data={interpretation} mode={mode} displayField={displayField} />
            </AnswerSection>
            <AnswerSection title="Căn cứ sử dụng" badge={evidence.sources.length || undefined}>
              <EvidenceSummary coverage={coverage} asOf={legalUpdateNotice ? undefined : asOf} />
              {citations}
            </AnswerSection>
          </>
        )}
        {viewMode === "full" && (showDetails && structured ? (
          <AnswerSection title={references ? "Phản hồi" : origin?.startsWith("Mô hình") ? "Lời giải của AI" : "Lời giải"} expanded>
            {answerBody}
          </AnswerSection>
        ) : answerBody)}
        {showDetails && (
          <>
            {!references && (law || math || statement || reasons.length > 0) && (
              <div className="scope-line">
                {law && (
                  <span>
                    {articleOnly
                      ? "Nguồn đã đối chiếu ở cấp điều luật. Kiểm tra riêng từng khoản và điểm."
                      : "Nguồn đã đối chiếu ở cấp trích dẫn"}
                  </span>
                )}
                {statement && <span>Đã kiểm tra nhận định theo quy tắc</span>}
                {math && (
                  <span>
                    {mode === "CRIMINAL_AGE"
                      ? "Đã kiểm tra điều kiện tuổi"
                      : "Phép tính đã kiểm chứng"}
                  </span>
                )}
                <span>Kết luận cần xem xét</span>
                {!structured && !legalUpdateNotice && asOf && (
                  <span>Ngày đối chiếu {asOf.slice(0, 10)}</span>
                )}
              </div>
            )}
            <ProvenanceInspector turn={t} />
            {!structured && citations}
          </>
        )}
      </div>
      {t.state !== "waiting" && t.answer && (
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
                  <GitCompareArrows size={14} /> Thử đổi dữ kiện (What-if)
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
