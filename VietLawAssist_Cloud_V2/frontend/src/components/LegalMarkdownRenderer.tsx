import { memo, useEffect, useSyncExternalStore } from "react";
import "katex/dist/katex.min.css";
import "./legal-markdown.css";

export interface LegalMarkdownRendererProps {
  content: string;
  onCitationClick?: (href: string) => boolean;
}

// CSS travels with the application. A failed Vite CSS preload otherwise stays
// marked as loaded, even if the following JS import succeeds on retry.
type Body = typeof import("./LegalMarkdownBody").default;
type State = "idle" | "loading" | "failed" | Body;
let state: State = "idle";
const listeners = new Set<() => void>();
function subscribe(onChange: () => void) {
  listeners.add(onChange);
  return () => { listeners.delete(onChange); };
}
function current() {
  return state;
}
function setState(next: State) {
  state = next;
  listeners.forEach((notify) => notify());
}

// One request sequence serves every visible answer, including a reopened history.
// Unlike a rejected React.lazy promise, a failed attempt can be retried in place.
export function prepareMarkdown() {
  if (state === "loading" || typeof state === "function") return;
  setState("loading");
  void loadBody();
}

async function loadBody() {
  for (const delay of [0, 350, 1200]) {
    if (delay) await new Promise((resolve) => setTimeout(resolve,delay));
    try {
      const module = await import("./LegalMarkdownBody");
      setState(module.default);
      return;
    } catch {
      if (navigator.onLine === false) break;
    }
  }
  setState("failed");
}

export default memo(function LegalMarkdownRenderer(props: LegalMarkdownRendererProps) {
  const Body = useSyncExternalStore(subscribe,current);
  const populated=Boolean(props.content);
  useEffect(() => {
    if (!populated) return;
    if (Body === "idle") prepareMarkdown();
    if (Body === "failed") {
      window.addEventListener("online", prepareMarkdown);
      return () => window.removeEventListener("online",prepareMarkdown);
    }
  }, [Body, populated]);
  if (!populated) return null;
  if (typeof Body === "function") return <Body {...props} />;
  if (Body === "failed") {
    return (
      <div className="callout" data-document-pending>
        <p role="status">Đã nhận nội dung nhưng chưa tải được phần trình bày. Bạn không cần gửi lại câu hỏi.</p>
        <button type="button" className="soft" onClick={prepareMarkdown}>
          Tải lại phần trình bày
        </button>
      </div>
    );
  }
  return <p role="status" data-document-pending>Đang định dạng lời giải…</p>;
});
