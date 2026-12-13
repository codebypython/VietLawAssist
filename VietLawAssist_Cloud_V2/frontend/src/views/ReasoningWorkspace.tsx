import { useLayoutEffect, useRef } from "react";
import { BookOpenText } from "lucide-react";
import { idleExpiryDays } from "@/context/retention";
import { localDate } from "@/api/account";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { focusEditor } from "./reasoning/constants";
import { AnswerDisplay } from "./reasoning/AnswerDisplay";
import { QueryComposer } from "./reasoning/QueryComposer";
import type { OpenSource } from "./reasoning/CitationPanel";
import { ExamplePicker, type ExampleSet } from "./reasoning/ExamplePicker";
import Court from "@/components/Court";

export default function ReasoningWorkspace({
  open,
  exampleSet,
}: {
  open: OpenSource;
  exampleSet: ExampleSet;
}) {
  const { active, patch, profile } = useWorkspaceSessions();
  const idleDays = idleExpiryDays(profile);
  const box = useRef<HTMLDivElement>(null);
  const empty = active.turns.length === 0;
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const turn = el.querySelector<HTMLElement>(".turn:last-child");
    const heading = turn?.querySelector<HTMLElement>(".reply-head");
    // Position once per turn. Do not steal the reader's place on completion.
    const context = Math.min(112, Math.round(el.clientHeight / 4));
    el.scrollTop = turn
      ? Math.max(0, turn.offsetTop - 22, (heading?.offsetTop ?? 0) - context)
      : 0;
  }, [active.id, active.turns[active.turns.length - 1]?.id]);
  return (
    <div className="workspace">
      <div className="reading" ref={box}>
        {empty ? (
          <div className="welcome">
            <section className="hero">
              <Court />
              <div className="intro">
                <div className="eyebrow">
                  <BookOpenText size={16} />
                  Pháp luật đại cương
                </div>
                <h1>Bạn muốn giải đề gì?</h1>
                <p>Nhập câu hỏi hoặc chọn một đề mẫu để bắt đầu.</p>
              </div>
            </section>
            <QueryComposer />
            <ExamplePicker
              selection={exampleSet}
              heading="Đề mẫu theo dạng bài"
              choose={(query, mode) => {
                patch({
                  draft: active.draft.trim() ? active.draft + "\n" + query : query,
                  mode,
                  action: "auto",
                });
                focusEditor();
              }}
            />
            <div className="disclaimer">
              Nội dung hỗ trợ học tập. Hãy đối chiếu căn cứ trước khi sử dụng.
            </div>
          </div>
        ) : (
          <div className="conversation">
            {active.expiresAt && (
              <p className="sub">
                Dự kiến xóa {localDate(active.expiresAt)}
                {idleDays !== null && (
                  <> · Hãy tải bài cần giữ vì lịch sử có thể mất sau {idleDays} ngày không truy cập.</>
                )}
              </p>
            )}
            {active.turns.map((t, i) => (
              <AnswerDisplay
                key={t.id}
                turn={t}
                latest={i === active.turns.length - 1}
                open={open}
              />
            ))}
          </div>
        )}
      </div>
      {!empty && (
        <div className="dock">
          <QueryComposer />
        </div>
      )}
    </div>
  );
}
