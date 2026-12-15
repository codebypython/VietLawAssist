import { examHeading } from "./exam-response.ts";

type Watch = (body: HTMLElement, update: () => void) => () => void;

function watchMarkdown(body: HTMLElement, update: () => void) {
  const observer = new MutationObserver(update);
  observer.observe(body, { childList: true, subtree: true });
  return () => observer.disconnect();
}

/** Wait for a section in the same turn while its activated button still has focus. */
export function jumpToExamPart(
  body: HTMLElement, trigger: HTMLButtonElement, label: string, watch: Watch = watchMarkdown,
) {
  const section = body.closest("details");
  if (section) section.open = true;
  const title = examHeading(label);

  function jumpWhenReady() {
    const heading = Array.from(body.querySelectorAll<HTMLHeadingElement>("h3")).find(
      (node) => examHeading(node.textContent ?? "") === title,
    );
    if (!heading && body.querySelector("[data-document-pending]")) return false;

    const destination = heading ?? body;
    destination.tabIndex = -1;
    destination.focus({ preventScroll: true });
    destination.scrollIntoView({ block: "start" });
    return true;
  }

  if (jumpWhenReady()) return;
  const document = trigger.ownerDocument;
  // A tap need not focus buttons on every browser. The pending request still
  // belongs to this control and expires as soon as focus moves from it.
  trigger.focus({ preventScroll: true });
  let stopWatching: (() => void) | undefined;
  let active = true;

  function cancel() {
    if (!active) return;
    active = false;
    stopWatching?.();
    document.removeEventListener("focusin", onFocus);
  }

  function onFocus(event: FocusEvent) {
    if (event.target !== trigger) cancel();
  }

  document.addEventListener("focusin", onFocus);
  stopWatching = watch(body, () => {
    if (!active) return;
    if (!body.isConnected || !trigger.isConnected || document.activeElement !== trigger || jumpWhenReady()) cancel();
  });
  return cancel;
}
