import { useState } from "react";
import { Check, Copy, LoaderCircle, RefreshCw, ThumbsDown, ThumbsUp } from "lucide-react";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import ProvenanceInspector from "@/components/ProvenanceInspector";
import { Recovery } from "./Recovery";
import { describeError } from "@/api/client";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import type { Turn } from "@/context/history";
import { CitationPanel, type OpenSource } from "./CitationPanel";
import { focusEditor, modes } from "./constants";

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
  const [notice, set] = useState("");
  const [note, edit] = useState<string | null>(null);
  const [busy, wait] = useState(false);
  async function vote(r: 1 | -1) {
    wait(true);
    try {
      await rate(t, r, note?.trim());
      edit(null);
      set("");
    } catch (e) {
      set(describeError(e));
    } finally {
      wait(false);
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(t.answer!);
      set("Đã sao chép");
    } catch {
      set("Không thể sao chép. Hãy chọn văn bản và dùng Ctrl+C.");
    }
  }
  return (
    <div className="actions">
      <button className="quiet" onClick={copy}>
        <Copy />
        Sao chép
      </button>
      {t.rating ? (
        <span className="good">
          <Check /> Đã phản hồi
        </span>
      ) : (
        features.feedback === true && t.telemetry?.turn_id != null &&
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
              aria-label="Báo lỗi lời giải"
              title="Báo lỗi lời giải"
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
            className="field"
            aria-label="Ghi chú phản hồi"
            placeholder="Điểm cần xem lại (không bắt buộc)"
            value={note}
            onChange={(e) => edit(e.target.value)}
          />
          <button className="primary" disabled={busy}>
            Gửi phản hồi
          </button>
          <button type="button" className="quiet" onClick={() => edit(null)}>
            Đóng
          </button>
        </form>
      )}
    </div>
  );
}
export function AnswerDisplay({
  turn: t,
  open,
  latest,
}: {
  turn: Turn;
  open: OpenSource;
  latest: boolean;
}) {
  const { submit, create, patch, active, features, cannotSend, blockTurn } = useWorkspaceSessions();
  const outcome = t.telemetry?.outcome ?? "";
  const missing = [
    ...new Set([
      ...(t.telemetry?.extraction_missing_fields ?? []),
      ...(t.provenance?.extraction_missing_fields ?? []),
    ]),
  ];
  const caution =
    outcomes[outcome] ||
    (t.provenance?.abstain?.should_abstain
      ? "Chưa đủ căn cứ"
      : missing.length
        ? "Cần kiểm tra dữ kiện"
        : null);
  const mode = t.telemetry?.mode || t.provenance?.mode || t.mode;
  return (
    <article className="turn">
      {t.query && <div className="question">{t.query}</div>}
      <div className="reply-head">
        <span className="mini-logo">V</span> VietLaw{" "}
        <span className="sub">{modes[mode] || mode}</span>
      </div>
      {t.state === "waiting" && (
        <div className="waiting" role="status">
          <LoaderCircle className="animate-spin" />
          {t.notice}…
        </div>
      )}
      {t.state === "failed" && (
        <div className="callout" role="alert">
          <p>{t.notice}</p>
          {latest && features.session_status === true && active.serverId && (
            <Recovery
              block={(value) => blockTurn(t.id, value)}
              id={active.serverId}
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
                <button className="soft" disabled={cannotSend} onClick={() => submit(t)}>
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
      )}
      {caution && (
        <div className="callout" role="status">
          <strong>{caution}</strong>
          {!!missing.length && <p>{missing.join(" · ")}</p>}
          {outcome === "clarification" && latest && (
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
          )}
        </div>
      )}
      {t.state === "done" && (
        <span role="status" className="sr-only">
          Đã nhận lời giải.
        </span>
      )}
      {t.answer && (
        <div className="answer-body">
          <LegalMarkdownRenderer content={t.answer} />
        </div>
      )}
      {t.state !== "waiting" && t.answer && (
        <>
          <CitationPanel clauses={t.telemetry?.guardrail?.citations} p={t.provenance} open={open} />
          <ProvenanceInspector turn={t} />
          <Actions turn={t} />
        </>
      )}
    </article>
  );
}
