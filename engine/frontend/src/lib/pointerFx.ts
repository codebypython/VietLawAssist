type CursorState = "default" | "interactive" | "text" | "resize";

const MAX_TRACKED_ELEMENTS = 40;
const GLOW_PROXIMITY_PX = 60;
const RIPPLE_TTL_MS = 380;

const RESIZE_SELECTOR =
  'input[type="range"], [data-cursor="resize"], [data-cursor="col-resize"], [role="separator"]';
const TEXT_SELECTOR =
  'textarea, input:not([type="checkbox"]):not([type="radio"]):not([type="range"]):not([type="button"]):not([type="submit"]):not([type="reset"]), [contenteditable="true"]';
const INTERACTIVE_SELECTOR =
  'button:not(:disabled), a[href], [role="button"], [role="option"], [role="tab"], select:not(:disabled), label[for], input[type="checkbox"], input[type="radio"], summary, [data-cursor="interactive"]';

function resolveCursorState(target: EventTarget | null): CursorState {
  if (!(target instanceof Element)) return "default";
  if (target.closest(RESIZE_SELECTOR)) return "resize";
  if (target.closest(TEXT_SELECTOR)) return "text";
  if (target.closest(INTERACTIVE_SELECTOR)) return "interactive";
  return "default";
}

export function initPointerFx(
  ringEl: HTMLElement | null,
  layerEl: HTMLElement | null
): () => void {
  if (typeof window === "undefined" || !ringEl) {
    return () => {};
  }

  const prefersReduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
  const coarseOrNoHover = window.matchMedia?.("(hover: none), (pointer: coarse)")?.matches;
  if (prefersReduced || coarseOrNoHover) {
    return () => {};
  }

  let latestX = 0;
  let latestY = 0;
  let hasPointer = false;
  let pressed = false;
  let hoveredTarget: EventTarget | null = null;
  let rafId = 0;
  const activeTimers = new Set<number>();

  const flushFrame = () => {
    rafId = 0;
    const trackedNodes = document.querySelectorAll<HTMLElement>(
      ".fm-fx-field, .fm-glow-card, .fm-ring-border"
    );
    const limit = Math.min(trackedNodes.length, MAX_TRACKED_ELEMENTS);

    // Phase 1: Batch all layout reads before any style writes
    const rects: Array<{
      el: HTMLElement;
      left: number;
      top: number;
      right: number;
      bottom: number;
      isField: boolean;
      isGlow: boolean;
    }> = [];

    for (let i = 0; i < limit; i += 1) {
      const el = trackedNodes[i];
      const rect = el.getBoundingClientRect();
      rects.push({
        el,
        left: rect.left,
        top: rect.top,
        right: rect.right,
        bottom: rect.bottom,
        isField: el.classList.contains("fm-fx-field"),
        isGlow: el.classList.contains("fm-glow-card"),
      });
    }

    const cursorState = resolveCursorState(hoveredTarget);

    // Phase 2: Batch all DOM style/attribute writes
    ringEl.style.transform = `translate3d(${latestX}px, ${latestY}px, 0)`;
    ringEl.setAttribute("data-visible", hasPointer ? "true" : "false");
    ringEl.setAttribute("data-cursor-state", cursorState);
    ringEl.setAttribute("data-pressed", pressed ? "true" : "false");

    for (let i = 0; i < rects.length; i += 1) {
      const item = rects[i];
      const inside =
        hasPointer &&
        latestX >= item.left &&
        latestX <= item.right &&
        latestY >= item.top &&
        latestY <= item.bottom;
      const near =
        hasPointer &&
        latestX >= item.left - GLOW_PROXIMITY_PX &&
        latestX <= item.right + GLOW_PROXIMITY_PX &&
        latestY >= item.top - GLOW_PROXIMITY_PX &&
        latestY <= item.bottom + GLOW_PROXIMITY_PX;

      if (near) {
        item.el.style.setProperty("--mx", `${Math.round(latestX - item.left)}px`);
        item.el.style.setProperty("--my", `${Math.round(latestY - item.top)}px`);
      }

      if (item.isField) {
        item.el.style.setProperty("--spot-opacity", inside ? "1" : "0");
      }
      if (item.isGlow) {
        item.el.style.setProperty("--glow-opacity", near ? "1" : "0");
      }
    }
  };

  const scheduleFlush = () => {
    if (!rafId) {
      rafId = window.requestAnimationFrame(flushFrame);
    }
  };

  const onPointerMove = (e: MouseEvent) => {
    latestX = e.clientX;
    latestY = e.clientY;
    hoveredTarget = e.target;
    hasPointer = true;
    scheduleFlush();
  };

  const onMouseOver = (e: MouseEvent) => {
    hoveredTarget = e.target;
    if (hasPointer) {
      scheduleFlush();
    }
  };

  const onPointerDown = (e: PointerEvent) => {
    latestX = e.clientX;
    latestY = e.clientY;
    hoveredTarget = e.target;
    hasPointer = true;
    pressed = true;
    ringEl.setAttribute("data-pressed", "true");
    scheduleFlush();

    if (layerEl) {
      const ripple = document.createElement("span");
      ripple.className = "fm-cursor-ripple";
      ripple.style.setProperty("--rx", `${Math.round(e.clientX)}px`);
      ripple.style.setProperty("--ry", `${Math.round(e.clientY)}px`);
      layerEl.appendChild(ripple);
      const tid = window.setTimeout(() => {
        activeTimers.delete(tid);
        ripple.remove();
      }, RIPPLE_TTL_MS);
      activeTimers.add(tid);
    }
  };

  const onPointerUp = () => {
    pressed = false;
    ringEl.setAttribute("data-pressed", "false");
    scheduleFlush();
  };

  const resetVisibility = () => {
    hasPointer = false;
    pressed = false;
    hoveredTarget = null;
    ringEl.setAttribute("data-visible", "false");
    ringEl.setAttribute("data-pressed", "false");
    const trackedNodes = document.querySelectorAll<HTMLElement>(".fm-fx-field, .fm-glow-card");
    const limit = Math.min(trackedNodes.length, MAX_TRACKED_ELEMENTS);
    for (let i = 0; i < limit; i += 1) {
      trackedNodes[i].style.setProperty("--spot-opacity", "0");
      trackedNodes[i].style.setProperty("--glow-opacity", "0");
    }
  };

  window.addEventListener("pointermove", onPointerMove, { passive: true });
  window.addEventListener("mousemove", onPointerMove, { passive: true });
  window.addEventListener("mouseover", onMouseOver, { passive: true });
  window.addEventListener("pointerdown", onPointerDown, { passive: true });
  window.addEventListener("pointerup", onPointerUp, { passive: true });
  document.documentElement.addEventListener("mouseleave", resetVisibility);
  window.addEventListener("blur", resetVisibility);

  return () => {
    if (rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
    activeTimers.forEach((tid) => window.clearTimeout(tid));
    activeTimers.clear();
    if (layerEl) {
      layerEl.querySelectorAll(".fm-cursor-ripple").forEach((node) => node.remove());
    }
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("mousemove", onPointerMove);
    window.removeEventListener("mouseover", onMouseOver);
    window.removeEventListener("pointerdown", onPointerDown);
    window.removeEventListener("pointerup", onPointerUp);
    document.documentElement.removeEventListener("mouseleave", resetVisibility);
    window.removeEventListener("blur", resetVisibility);
  };
}
