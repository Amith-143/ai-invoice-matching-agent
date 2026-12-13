import { forwardRef, useId, type InputHTMLAttributes } from "react";
import { AlertCircle } from "lucide-react";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  error?: string;
  helperText?: string;
  monospace?: boolean;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { error, helperText, monospace = false, className = "", id, "aria-describedby": ariaDescribedBy, ...props },
  ref,
) {
  const autoId = useId();
  const helperId = `${id ?? autoId}-hint`;
  const errorId = `${id ?? autoId}-err`;
  const describedBy = [ariaDescribedBy, error ? errorId : helperText ? helperId : undefined]
    .filter(Boolean)
    .join(" ") || undefined;

  return (
    <div className="w-full">
      <input
        ref={ref}
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={`w-full h-9 rounded-md border bg-surface px-3 text-sm text-ink placeholder:text-slate-500 transition-colors duration-150 disabled:bg-surface-muted disabled:text-slate-500 disabled:cursor-not-allowed ${
          error
            ? "border-crimson focus-visible:outline-crimson"
            : "border-border hover:border-slate-400"
        } ${monospace ? "font-mono tabular-nums" : ""} ${className}`}
        {...props}
      />
      {error ? (
        <p id={errorId} role="alert" className="mt-1 flex items-center gap-1 text-xs text-crimson">
          <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </p>
      ) : helperText ? (
        <p id={helperId} className="mt-1 text-xs text-ink-muted">
          {helperText}
        </p>
      ) : null}
    </div>
  );
});
