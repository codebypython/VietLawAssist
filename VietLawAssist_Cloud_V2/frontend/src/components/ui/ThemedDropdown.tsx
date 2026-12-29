import { useEffect, useId, useRef, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";

export interface ThemedDropdownProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  triggerLabel: string;
  triggerIcon?: ReactNode;
  triggerAriaLabel: string;
  triggerTitle?: string;
  align?: "left" | "right";
  openUp?: boolean;
  minWidth?: number;
  maxWidth?: number;
  triggerMaxWidth?: number | string;
  children: ReactNode;
}

export function ThemedDropdown({
  open,
  onOpenChange,
  triggerLabel,
  triggerIcon,
  triggerAriaLabel,
  triggerTitle,
  align = "left",
  openUp = true,
  minWidth = 240,
  maxWidth = 340,
  triggerMaxWidth,
  children,
}: ThemedDropdownProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        onOpenChange(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onOpenChange(false);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onOpenChange]);

  return (
    <div ref={rootRef} className={`vl-dropdown${open ? " is-open" : ""}`}>
      <button
        type="button"
        className="vl-dropdown-trigger"
        style={triggerMaxWidth ? { maxWidth: triggerMaxWidth } : undefined}
        aria-label={triggerAriaLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        title={triggerTitle}
        onClick={() => onOpenChange(!open)}
      >
        {triggerIcon && <span className="vl-dropdown-icon">{triggerIcon}</span>}
        <span className="vl-dropdown-label">{triggerLabel}</span>
        <ChevronDown size={14} className="vl-dropdown-chevron" aria-hidden="true" />
      </button>

      {open && (
        <div
          id={panelId}
          role="menu"
          className={`vl-dropdown-panel ${openUp ? "vl-dropdown-panel--up" : "vl-dropdown-panel--down"} ${
            align === "right" ? "vl-dropdown-panel--right" : "vl-dropdown-panel--left"
          }`}
          style={{ minWidth, maxWidth }}
        >
          {children}
        </div>
      )}
    </div>
  );
}
