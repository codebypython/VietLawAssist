import * as React from "react";
import { AlertTriangle, Inbox, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface StatePanelProps {
  variant: "empty" | "error";
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
  className?: string;
}

export function StatePanel({
  variant,
  title,
  description,
  actionLabel,
  onAction,
  className,
}: StatePanelProps) {
  const isError = variant === "error";
  return (
    <div
      role={isError ? "alert" : "status"}
      aria-live="polite"
      className={cn(
        "frost-panel p-6 flex flex-col items-start gap-3",
        isError && "border-frost-danger/35",
        className
      )}
    >
      <div className="flex items-center gap-2 text-frost-primary">
        {isError ? (
          <AlertTriangle className="h-4 w-4 stroke-[1.5] text-frost-danger shrink-0" aria-hidden="true" />
        ) : (
          <Inbox className="h-4 w-4 stroke-[1.5] text-frost-muted shrink-0" aria-hidden="true" />
        )}
        <span className="text-sm font-semibold tracking-tight">{title}</span>
      </div>
      <p className="text-xs text-frost-secondary leading-relaxed break-words">{description}</p>
      {actionLabel && onAction && (
        <Button variant={isError ? "primary" : "default"} size="sm" onClick={onAction}>
          {isError && <RefreshCw className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />}
          <span>{actionLabel}</span>
        </Button>
      )}
    </div>
  );
}
