import React, { useEffect, useRef } from "react";
import { initPointerFx } from "@/lib/pointerFx";

export interface CursorAuraProps {
  enabled?: boolean;
}

export default function CursorAura({ enabled = true }: CursorAuraProps) {
  const layerRef = useRef<HTMLDivElement | null>(null);
  const ringRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!enabled) return;
    return initPointerFx(ringRef.current, layerRef.current);
  }, [enabled]);

  if (!enabled) return null;

  return (
    <div ref={layerRef} aria-hidden="true" className="fm-cursor-layer">
      <div
        ref={ringRef}
        className="fm-cursor-ring"
        data-cursor-state="default"
        data-visible="false"
        data-pressed="false"
      />
    </div>
  );
}
