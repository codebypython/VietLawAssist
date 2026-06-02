import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium border transition-colors tabular-nums",
  {
    variants: {
      variant: {
        default: "border-frost-border bg-frost-rail text-frost-secondary",
        accent: "border-frost-accent/30 bg-frost-accent/10 text-frost-accent",
        muted: "border-frost-border bg-frost-elevated text-frost-muted",
        success: "border-frost-success/30 bg-frost-success/10 text-frost-success",
        warning: "border-frost-warning/30 bg-frost-warning/10 text-frost-warning",
        danger: "border-frost-danger/30 bg-frost-danger/10 text-frost-danger",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant, className }))} {...props} />;
}
