import { useState } from "react";
import { ArrowRight, GitCompareArrows, LoaderCircle, X } from "lucide-react";
import { apiClient } from "../../api/client";
import type { InterpretedFact, QuickSummary, WhatIfResponse } from "../../api/types";
import type { OpenSource } from "./CitationPanel";
import { friendlySourceLabel } from "./citation-label";
import LegalMarkdownRenderer from "../../components/LegalMarkdownRenderer";

export default function WhatIfPanel({
  sessionId,
  baseQuery,
  mode,
  asOf,
  baseSummary,
  facts,
  open,
  onClose,
}: {
  sessionId?: string;
  baseQuery: string;
  mode?: string;
  asOf?: string;
  baseSummary?: QuickSummary;
  facts?: InterpretedFact[];
  open: OpenSource;
  onClose: () => void;
}) {
  const [modifiedQuery, setModifiedQuery] = useState(baseQuery);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<WhatIfResponse | null>(null);
  const [showFullAfter, setShowFullAfter] = useState(false);
  const unchanged = modifiedQuery.trim() === baseQuery.trim();

  async function runCompare() {
    const trimmed = modifiedQuery.trim();
    if (!trimmed || unchanged || loading) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.runWhatIf({
        session_id: sessionId ?? null,
        base_query: baseQuery,
        modified_query: trimmed,
        mode: mode || "AUTO",
        as_of: asOf,
        base_summary: baseSummary,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể đối chiếu dữ kiện mới lúc này.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="whatif-panel" aria-label="Thử thay đổi dữ kiện">
      <div className="whatif-head">
        <div className="whatif-title">
          <GitCompareArrows size={16} />
          <strong>Thử thay đổi dữ kiện</strong>
        </div>
        <button type="button" className="quiet small" onClick={onClose} aria-label="Đóng khung thử thay đổi dữ kiện">
          <X size={14} /> Đóng
        </button>
      </div>

      {facts && facts.length > 0 && (
        <div className="whatif-facts" aria-label="Dữ kiện đã nhận diện">
          <span>Dữ kiện hiện tại:</span>
          {facts.slice(0, 8).map((f, i) => (
            <span key={i} className="whatif-fact-chip">
              {f.label}: <strong>{String(f.value ?? "")}</strong>
            </span>
          ))}
        </div>
      )}

      <label className="whatif-label">
        <span>Chỉnh sửa dữ kiện trong đề bài bên dưới để xem kết luận thay đổi thế nào:</span>
        <textarea
          className="whatif-input"
          rows={3}
          value={modifiedQuery}
          onChange={(e) => setModifiedQuery(e.target.value)}
        />
      </label>

      <div className="whatif-actions">
        <button
          type="button"
          className="primary small"
          onClick={runCompare}
          disabled={loading || !modifiedQuery.trim() || unchanged}
        >
          {loading ? <LoaderCircle size={14} className="spin" /> : <GitCompareArrows size={14} />}
          {loading ? "Đang đối chiếu..." : "So sánh kết luận"}
        </button>
        <button
          type="button"
          className="quiet small"
          onClick={() => {
            setModifiedQuery(baseQuery);
            setResult(null);
            setError(null);
          }}
        >
          Khôi phục đề gốc
        </button>
      </div>
      {unchanged && !result && (
        <p className="sub mt-1 text-xs">Hãy chỉnh sửa ít nhất một dữ kiện trong đề bài trước khi so sánh.</p>
      )}

      {error && <p className="whatif-error" role="alert">{error}</p>}

      {result && (
        <div className="whatif-diff">
          <div className="whatif-diff-status">
            <span className={"whatif-badge " + (result.changed ? "changed" : "same")}>
              {result.changed ? "Kết luận thay đổi" : "Kết luận giữ nguyên"}
            </span>
          </div>
          <div className="whatif-compare-grid">
            <div className="whatif-col">
              <small>Trước khi đổi</small>
              <p>{result.before_summary.verdict || "—"}</p>
            </div>
            <div className="whatif-arrow" aria-hidden="true">
              <ArrowRight size={16} />
            </div>
            <div className="whatif-col after">
              <small>Sau khi đổi</small>
              <p>{result.after_summary.verdict || "—"}</p>
            </div>
          </div>

          {result.diff_lines.length > 0 && (
            <ul className="whatif-diff-lines">
              {result.diff_lines.map((line, idx) => (
                <li key={idx}>{line}</li>
              ))}
            </ul>
          )}

          {result.changed_citations.length > 0 && (
            <div className="whatif-cits">
              <span>Căn cứ thay đổi:</span>
              {result.changed_citations.map((cid) => (
                <button
                  key={cid}
                  type="button"
                  className="citation-chip"
                  onClick={() => open({ articleId: cid, asOf })}
                >
                  {friendlySourceLabel(cid, [])}
                </button>
              ))}
            </div>
          )}

          {result.after_answer && (
            <div className="whatif-full-toggle">
              <button type="button" className="quiet small" onClick={() => setShowFullAfter((v) => !v)}>
                {showFullAfter ? "Ẩn lời giải mới" : "Xem chi tiết lời giải mới"}
              </button>
              {showFullAfter && (
                <div className="whatif-after-body">
                  <LegalMarkdownRenderer content={result.after_answer} />
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
