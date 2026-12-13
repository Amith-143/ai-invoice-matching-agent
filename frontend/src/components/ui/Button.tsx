import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Loader2 } from "lucide-react";

export type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";
export type ButtonSize = "sm" | "md";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  children: ReactNode;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-slate-900 text-white border border-slate-900 hover:bg-slate-800 active:bg-slate-950 disabled:bg-slate-300 disabled:border-slate-300 disabled:text-slate-600",
  secondary:
    "bg-surface text-ink border border-border hover:bg-surface-muted active:bg-slate-100 disabled:bg-surface-muted disabled:text-slate-400",
  danger:
    "bg-crimson text-white border border-crimson hover:bg-red-800 active:bg-red-900 disabled:bg-red-200 disabled:border-red-200 disabled:text-red-700",
  ghost:
    "bg-transparent text-ink-muted border border-transparent hover:bg-slate-100 hover:text-ink active:bg-slate-200 disabled:text-slate-400",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-8 px-2.5 text-xs gap-1.5",
  md: "h-9 px-3.5 text-sm gap-2",
};

export function Button({
  variant = "secondary",
  size = "md",
  loading = false,
  disabled = false,
  type = "button",
  className = "",
  children,
  ...props
}: ButtonProps) {
  const isDisabled = disabled || loading;

  return (
    <button
      type={type}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      className={`inline-flex items-center justify-center rounded-md font-medium transition-colors duration-150 select-none cursor-pointer disabled:cursor-not-allowed ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...props}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin shrink-0" aria-hidden="true" />}
      {children}
    </button>
  );
}
