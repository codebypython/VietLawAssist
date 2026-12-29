import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

export interface DelayedTooltipProps {
  content: string;
  delayMs?: number;
  children: ReactNode;
  className?: string;
}

export function DelayedTooltip({
  content,
  delayMs = 950,
  children,
  className = "",
}: DelayedTooltipProps) {
  const anchorRef = useRef<HTMLSpanElement>(null);
  const timerRef = useRef<number | null>(null);
  const [visible, setVisible] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number }>({ top: 0, left: 0 });

  function clearTimer() {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }

  function hide() {
    clearTimer();
    setVisible(false);
  }

  function showWithDelay() {
    if (!content.trim()) return;
    clearTimer();
    timerRef.current = window.setTimeout(() => {
      const rect = anchorRef.current?.getBoundingClientRect();
      if (!rect) return;
      const maxLeft = Math.max(12, window.innerWidth - 280);
      const clampedLeft = Math.min(Math.max(12, rect.left), maxLeft);
      const top = rect.bottom + 8 + 44 > window.innerHeight ? Math.max(12, rect.top - 40) : rect.bottom + 8;
      setPos({ top, left: clampedLeft });
      setVisible(true);
    }, delayMs);
  }

  useEffect(() => {
    if (!visible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") hide();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [visible]);

  useEffect(() => () => clearTimer(), []);

  return (
    <span
      ref={anchorRef}
      className={className || "inline-flex min-w-0 max-w-full"}
      onMouseEnter={showWithDelay}
      onMouseLeave={hide}
      onFocus={showWithDelay}
      onBlur={hide}
      onMouseDown={hide}
    >
      {children}
      {visible &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            role="tooltip"
            style={{
              position: "fixed",
              top: pos.top,
              left: pos.left,
              zIndex: 90,
              maxWidth: 268,
            }}
            className="pointer-events-none rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-white shadow-lg"
          >
            {content}
          </div>,
          document.body,
        )}
    </span>
  );
}
