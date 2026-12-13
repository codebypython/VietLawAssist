import { useLayoutEffect, useRef } from "react";
import { ArrowUpRight, BookOpenText } from "lucide-react";
import { localDate } from "@/api/account";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { examples, focusEditor } from "./reasoning/constants";
import { AnswerDisplay } from "./reasoning/AnswerDisplay";
import { QueryComposer } from "./reasoning/QueryComposer";
import type { OpenSource } from "./reasoning/CitationPanel";
import { PracticeDownload } from "@/components/PracticeDownload";
import Court from "@/components/Court";

export default function ReasoningWorkspace({ open }: { open: OpenSource }) {
  const { active, patch } = useWorkspaceSessions();
  const box = useRef<HTMLDivElement>(null);
  const empty = active.turns.length === 0;
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const turn = el.querySelector<HTMLElement>(".turn:last-child");
    el.scrollTop = turn ? Math.max(0, turn.offsetTop - 22) : 0;
  }, [active.id, active.turns.length]);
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
            <div className="section-head">
              <h2>Đề mẫu theo dạng bài</h2>
              <PracticeDownload />
            </div>
            <div className="examples">
              {examples.map(({ title, hint, theme, icon: Icon, mode, query }) => (
                <button
                  className="example"
                  key={title}
                  onClick={() => {
                    patch({
                      draft: active.draft.trim() ? active.draft + "\n" + query : query,
                      mode,
                      action: "auto",
                    });
                    focusEditor();
                  }}
                >
                  <span className={"tile " + theme}>
                    <Icon />
                  </span>
                  <ArrowUpRight className="arrow" size={16} />
                  <strong>{title}</strong>
                  <span className="sub">{hint}</span>
                </button>
              ))}
            </div>
            <div className="disclaimer">
              Nội dung hỗ trợ học tập. Hãy đối chiếu căn cứ trước khi sử dụng.
            </div>
          </div>
        ) : (
          <div className="conversation">
            {active.expiresAt && <p className="sub">Lưu riêng đến {localDate(active.expiresAt)}</p>}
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
