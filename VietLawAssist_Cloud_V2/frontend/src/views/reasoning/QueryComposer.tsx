import { ArrowUp, ChevronDown, Sparkles, Square } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import type { CaseAction } from "@/api/types";
import { modes } from "./constants";

export function QueryComposer() {
  const { active, features, cannotSend, patch, submit, stop, connection, retryConnection, portal, pendingSession, select } =
    useWorkspaceSessions();
  const ref = useRef<HTMLTextAreaElement>(null);
  const last = active.turns[active.turns.length - 1];
  const busy = last?.state === "waiting";
  const inheritance = active.mode === "CIVIL_INHERIT" || last?.telemetry?.mode === "CIVIL_INHERIT";
  useLayoutEffect(() => {
    // Older browsers still need an explicit height for multiline input.
    if (CSS.supports("field-sizing: content")) return;
    const input = ref.current!;
    input.style.height = "auto";
    input.style.height = input.scrollHeight + "px";
  }, [active.draft, active.id]);
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy) void submit();
      }}
    >
      {connection === "loading" && (
        <p role="status" className="sub">
          Đang kết nối, bạn có thể soạn đề trước.
        </p>
      )}
      {connection === "failed" && (
        <p role="alert">
          Chưa tải được cấu hình. Bản nháp vẫn ở đây.{" "}
          <button type="button" className="quiet" onClick={retryConnection}>
            Kết nối lại
          </button>
        </p>
      )}
      {connection === "expired" && (
        <p role="alert">
          Phiên đăng nhập đã hết hạn. Hãy sao chép bản nháp trước khi{" "}
          <a className="underline" href="/login">
            đăng nhập lại
          </a>
          .
        </p>
      )}
      {pendingSession && pendingSession.id !== active.id ? (
        <p className="sub" role="status">
          Bạn có thể soạn đề và gửi khi bài trước hoàn tất.{" "}
          <button type="button" className="quiet" onClick={() => select(pendingSession.id)}>
            Về bài đang giải
          </button>
        </p>
      ) : portal && active.draft.trim() && (
        <p className="sub">Nháp chỉ giữ trong tab này. Gửi đề trước khi tải lại hoặc đăng xuất.</p>
      )}
      <textarea
        aria-label="Đề bài hoặc câu hỏi"
        ref={ref}
        rows={last ? 2 : 3}
        id="workspace-composer-input"
        placeholder={
          last
            ? "Hỏi tiếp hoặc bổ sung dữ kiện cho bài này…"
            : "Nhập đề bài hoặc câu hỏi pháp luật của bạn…"
        }
        value={active.draft}
        onChange={(e) => patch({ draft: e.target.value })}
        onKeyDown={(e) => {
          if (
            e.key === "Enter" &&
            !e.shiftKey &&
            !e.nativeEvent.isComposing &&
            !window.matchMedia("(pointer:coarse)").matches
          ) {
            e.preventDefault();
            if (!busy && !e.repeat) void submit();
          }
        }}
      />
      <div className="composer-tools">
        <label className="picker">
          <Sparkles size={16} />
          <select
            aria-label="Dạng bài"
            value={active.mode}
            onChange={(e) => patch({ mode: e.target.value, action: "auto" })}
          >
            {Object.entries(modes).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </label>
        {inheritance && last && features.inheritance_follow_up !== false && (
          <label className="picker">
            <select
              aria-label="Xử lý đề thừa kế"
              value={active.action}
              onChange={(e) => patch({ action: e.target.value as CaseAction })}
            >
              <option value="auto">Tự nhận diện</option>
              <option value="continue">Bổ sung đề</option>
              <option value="new">Đề độc lập</option>
            </select>
            <ChevronDown size={15} />
          </label>
        )}
        {!inheritance && <span className="keys">Shift + Enter xuống dòng</span>}
        {busy ? (
          <button type="button" key="stop" className="soft stop" onClick={stop}>
            <Square size={14} />
            Ngắt nhận
          </button>
        ) : (
          <button
            type="submit"
            key="send"
            className="primary send"
            disabled={cannotSend || !active.draft.trim()}
          >
            <span>{last ? "Gửi" : "Gửi đề"}</span>
            <ArrowUp size={17} strokeWidth={2.3} />
          </button>
        )}
      </div>
      {inheritance && last && features.inheritance_follow_up === false && (
        <p className="sub">Máy chủ chưa bật ghép dữ kiện. Hãy gửi lại đề đầy đủ.</p>
      )}
      {inheritance &&
        last &&
        features.inheritance_follow_up === undefined &&
        active.action === "continue" && (
          <p className="sub">
            Ghép dữ kiện cần máy chủ hỗ trợ. Nếu chưa bật, hãy gửi lại đề đầy đủ.
          </p>
        )}
    </form>
  );
}
