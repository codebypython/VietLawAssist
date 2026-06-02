import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 rounded-lg font-sans text-xs font-medium border transition-all duration-150 active:scale-[0.98] disabled:active:scale-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-frost-accent disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer",
  {
    variants: {
      variant: {
        default:
          "border-frost-border bg-frost-surface text-frost-secondary hover:border-frost-accent/50 hover:text-frost-primary hover:bg-frost-elevated hover:shadow-frost-sm",
        primary:
          "fm-btn-shine border-frost-accent bg-frost-accent text-frost-surface hover:opacity-95 hover:shadow-frost-sm dark:bg-frost-accent/20 dark:text-frost-accent dark:border-frost-accent/60 dark:hover:bg-frost-accent/30",
        subtle:
          "border-transparent bg-frost-elevated text-frost-secondary hover:text-frost-primary hover:border-frost-border",
        ghost:
          "border-transparent bg-transparent text-frost-muted hover:text-frost-primary hover:bg-frost-elevated",
        danger:
          "border-frost-danger/40 bg-frost-danger/10 text-frost-danger hover:bg-frost-danger/20",
      },
      size: {
        sm: "px-2.5 py-1 text-[11.5px]",
        md: "px-3.5 py-1.5 text-xs",
        lg: "px-4 py-2 text-sm",
        icon: "h-8 w-8 p-0",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "md",
    },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, type = "button", ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
);
Button.displayName = "Button";
